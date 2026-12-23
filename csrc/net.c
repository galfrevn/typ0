#include "sys.h"

#include <curl/curl.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define SLOT_COUNT 16
#define MAX_BUFFERED ((size_t)64 * 1024 * 1024)

typedef CURLcode (*FnGlobalInit)(long);
typedef CURL *(*FnEasyInit)(void);
typedef void (*FnEasyCleanup)(CURL *);
typedef CURLcode (*FnEasySetopt)(CURL *, CURLoption, ...);
typedef CURLcode (*FnEasyGetinfo)(CURL *, CURLINFO, ...);
typedef const char *(*FnEasyStrerror)(CURLcode);
typedef struct curl_slist *(*FnSlistAppend)(struct curl_slist *, const char *);
typedef void (*FnSlistFreeAll)(struct curl_slist *);
typedef CURLM *(*FnMultiInit)(void);
typedef CURLMcode (*FnMultiAdd)(CURLM *, CURL *);
typedef CURLMcode (*FnMultiRemove)(CURLM *, CURL *);
typedef CURLMcode (*FnMultiPerform)(CURLM *, int *);
typedef CURLMcode (*FnMultiPoll)(CURLM *, struct curl_waitfd *, unsigned int, int, int *);
typedef CURLMcode (*FnMultiWakeup)(CURLM *);
typedef CURLMsg *(*FnMultiInfoRead)(CURLM *, int *);

enum { SLOT_FREE = 0, SLOT_QUEUED, SLOT_ACTIVE, SLOT_DONE };

typedef struct Slot {
    pthread_mutex_t mu;
    int state;
    atomic_int cancel;
    int finished;
    int32_t status;
    char err[256];
    size_t err_len;

    uint8_t *buf;
    size_t rpos;
    size_t wpos;
    size_t bcap;

    char *url;
    size_t url_len;
    char *hdr;
    size_t hdr_len;
    uint8_t *body;
    size_t body_len;

    CURL *easy;
    struct curl_slist *slist;
    int added;

    int is_get;
    int pending_status;
    int saw_location;
    int too_large;
    int oom;
} Slot;

static Slot g_slots[SLOT_COUNT] = {
    { .mu = PTHREAD_MUTEX_INITIALIZER }, { .mu = PTHREAD_MUTEX_INITIALIZER },
    { .mu = PTHREAD_MUTEX_INITIALIZER }, { .mu = PTHREAD_MUTEX_INITIALIZER },
    { .mu = PTHREAD_MUTEX_INITIALIZER }, { .mu = PTHREAD_MUTEX_INITIALIZER },
    { .mu = PTHREAD_MUTEX_INITIALIZER }, { .mu = PTHREAD_MUTEX_INITIALIZER },
    { .mu = PTHREAD_MUTEX_INITIALIZER }, { .mu = PTHREAD_MUTEX_INITIALIZER },
    { .mu = PTHREAD_MUTEX_INITIALIZER }, { .mu = PTHREAD_MUTEX_INITIALIZER },
    { .mu = PTHREAD_MUTEX_INITIALIZER }, { .mu = PTHREAD_MUTEX_INITIALIZER },
    { .mu = PTHREAD_MUTEX_INITIALIZER }, { .mu = PTHREAD_MUTEX_INITIALIZER },
};

static pthread_mutex_t g_meta = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_cond = PTHREAD_COND_INITIALIZER;
static int g_thread_started;
static uint64_t g_wake_seq;
static atomic_int g_wake_rfd = -1;
static atomic_int g_wake_wfd = -1;
static atomic_int g_wake_pending;
static CURLM *g_multi;
static char g_load_error[256];

static char *g_warm_pending;
static CURL *g_warm_easy;
static char *g_warm_url;

static FnGlobalInit p_global_init;
static FnEasyInit p_easy_init;
static FnEasyCleanup p_easy_cleanup;
static FnEasySetopt p_easy_setopt;
static FnEasyGetinfo p_easy_getinfo;
static FnEasyStrerror p_easy_strerror;
static FnSlistAppend p_slist_append;
static FnSlistFreeAll p_slist_free_all;
static FnMultiInit p_multi_init;
static FnMultiAdd p_multi_add;
static FnMultiRemove p_multi_remove;
static FnMultiPerform p_multi_perform;
static FnMultiPoll p_multi_poll;
static FnMultiWakeup p_multi_wakeup;
static FnMultiInfoRead p_multi_info_read;

static void wake_pipe(void) {
    int expected = 0;
    if (!atomic_compare_exchange_strong(&g_wake_pending, &expected, 1)) return;
    int fd = atomic_load(&g_wake_wfd);
    if (fd < 0) {
        atomic_store(&g_wake_pending, 0);
        return;
    }
    char b = 1;
    ssize_t w;
    do {
        w = write(fd, &b, 1);
    } while (w < 0 && errno == EINTR);
    if (w < 0 && errno != EAGAIN && errno != EWOULDBLOCK) atomic_store(&g_wake_pending, 0);
}

static void wake_locked(void) {
    g_wake_seq++;
    if (g_multi) {
        if (p_multi_wakeup) p_multi_wakeup(g_multi);
    } else {
        pthread_cond_broadcast(&g_cond);
    }
}

static void wake_thread(void) {
    pthread_mutex_lock(&g_meta);
    wake_locked();
    pthread_mutex_unlock(&g_meta);
}

static void set_error_locked(Slot *s, const char *msg) {
    size_t n = msg ? strlen(msg) : 0;
    if (n >= sizeof(s->err)) n = sizeof(s->err) - 1;
    if (n) memcpy(s->err, msg, n);
    s->err[n] = '\0';
    s->err_len = n;
}

static void release_slot_locked(Slot *s) {
    if (s->easy) {
        if (s->added && g_multi && p_multi_remove) p_multi_remove(g_multi, s->easy);
        if (p_easy_cleanup) p_easy_cleanup(s->easy);
        s->easy = NULL;
    }
    s->added = 0;
    if (s->slist && p_slist_free_all) p_slist_free_all(s->slist);
    s->slist = NULL;
    free(s->url);
    free(s->hdr);
    free(s->body);
    free(s->buf);
    s->url = NULL;
    s->hdr = NULL;
    s->body = NULL;
    s->buf = NULL;
    s->url_len = 0;
    s->hdr_len = 0;
    s->body_len = 0;
    s->rpos = 0;
    s->wpos = 0;
    s->bcap = 0;
    s->finished = 0;
    s->status = 0;
    s->err_len = 0;
    s->err[0] = '\0';
    s->is_get = 0;
    s->pending_status = 0;
    s->saw_location = 0;
    s->too_large = 0;
    s->oom = 0;
    atomic_store(&s->cancel, 0);
    s->state = SLOT_FREE;
}

static int ascii_ieq(const char *a, const char *b, size_t n) {
    for (size_t i = 0; i < n; i++) {
        unsigned char x = (unsigned char)a[i];
        unsigned char y = (unsigned char)b[i];
        if (x >= 'A' && x <= 'Z') x = (unsigned char)(x - 'A' + 'a');
        if (y >= 'A' && y <= 'Z') y = (unsigned char)(y - 'A' + 'a');
        if (x != y) return 0;
    }
    return 1;
}

static int valid_url(const char *u) {
    if (!u) return 0;
    if (strlen(u) >= 7 && ascii_ieq(u, "http://", 7)) return 1;
    if (strlen(u) >= 8 && ascii_ieq(u, "https://", 8)) return 1;
    return 0;
}

static size_t ignore_write_cb(char *ptr, size_t size, size_t nmemb, void *ud) {
    (void)ptr;
    (void)ud;
    if (size != 0 && nmemb > ((size_t)-1) / size) return 0;
    return size * nmemb;
}

static size_t ignore_header_cb(char *ptr, size_t size, size_t nmemb, void *ud) {
    (void)ptr;
    (void)ud;
    if (size != 0 && nmemb > ((size_t)-1) / size) return 0;
    return size * nmemb;
}

static int progress_cb(void *ud, curl_off_t dltotal, curl_off_t dlnow, curl_off_t ultotal, curl_off_t ulnow) {
    (void)dltotal;
    (void)dlnow;
    (void)ultotal;
    (void)ulnow;
    Slot *s = (Slot *)ud;
    return atomic_load(&s->cancel) ? 1 : 0;
}

static size_t write_cb(char *ptr, size_t size, size_t nmemb, void *ud) {
    Slot *s = (Slot *)ud;
    if (size != 0 && nmemb > ((size_t)-1) / size) return 0;
    size_t n = size * nmemb;
    if (n == 0) return 0;
    int wake = 0;
    pthread_mutex_lock(&s->mu);
    if (s->state != SLOT_ACTIVE || atomic_load(&s->cancel)) {
        pthread_mutex_unlock(&s->mu);
        return 0;
    }
    size_t avail = s->wpos - s->rpos;
    if (avail > MAX_BUFFERED || n > MAX_BUFFERED - avail) {
        s->too_large = 1;
        pthread_mutex_unlock(&s->mu);
        return 0;
    }
    if (s->bcap - s->wpos < n) {
        size_t rem = avail;
        size_t need = rem + n;
        if (s->rpos > 0 && s->bcap >= need) {
            memmove(s->buf, s->buf + s->rpos, rem);
            s->rpos = 0;
            s->wpos = rem;
        } else {
            size_t ncap = s->bcap ? s->bcap : 4096;
            while (ncap < need) ncap = ncap > MAX_BUFFERED / 2 ? MAX_BUFFERED : ncap * 2;
            if (ncap > MAX_BUFFERED) ncap = MAX_BUFFERED;
            uint8_t *nb = (uint8_t *)realloc(s->buf, ncap);
            if (!nb) {
                s->oom = 1;
                pthread_mutex_unlock(&s->mu);
                return 0;
            }
            if (s->rpos > 0 && rem) memmove(nb, nb + s->rpos, rem);
            s->buf = nb;
            s->bcap = ncap;
            s->rpos = 0;
            s->wpos = rem;
        }
    }
    memcpy(s->buf + s->wpos, ptr, n);
    s->wpos += n;
    wake = 1;
    pthread_mutex_unlock(&s->mu);
    if (wake) wake_pipe();
    return n;
}

static int parse_status_line(const char *buf, size_t len) {
    size_t i = 5;
    while (i < len && buf[i] != ' ') i++;
    while (i < len && buf[i] == ' ') i++;
    int code = 0;
    int digits = 0;
    while (i < len && buf[i] >= '0' && buf[i] <= '9' && digits < 3) {
        code = code * 10 + (buf[i] - '0');
        i++;
        digits++;
    }
    return digits ? code : 0;
}

static size_t header_cb(char *buf, size_t size, size_t nitems, void *ud) {
    Slot *s = (Slot *)ud;
    if (size != 0 && nitems > ((size_t)-1) / size) return 0;
    size_t len = size * nitems;
    if (len >= 5 && memcmp(buf, "HTTP/", 5) == 0) {
        s->pending_status = parse_status_line(buf, len);
        s->saw_location = 0;
        return len;
    }
    int blank = (len == 2 && buf[0] == '\r' && buf[1] == '\n') || (len == 1 && buf[0] == '\n');
    if (blank) {
        int code = s->pending_status;
        s->pending_status = 0;
        int is_1xx = code >= 100 && code < 200;
        int is_redirect = code == 301 || code == 302 || code == 303 || code == 307 || code == 308;
        int final = code > 0 && !is_1xx && !(s->is_get && is_redirect && s->saw_location);
        s->saw_location = 0;
        if (final) {
            int wake = 0;
            pthread_mutex_lock(&s->mu);
            if (s->state == SLOT_ACTIVE && !atomic_load(&s->cancel)) {
                s->status = code;
                wake = 1;
            }
            pthread_mutex_unlock(&s->mu);
            if (wake) wake_pipe();
        }
        return len;
    }
    if (len >= 9 && ascii_ieq(buf, "location:", 9)) s->saw_location = 1;
    return len;
}

static int append_header(Slot *s, const char *line) {
    struct curl_slist *next = p_slist_append(s->slist, line);
    if (!next) return 0;
    s->slist = next;
    return 1;
}

static int start_transfer_locked(Slot *s) {
    s->is_get = s->body_len == 0;
    if (s->url_len == 0 || !valid_url(s->url) || strlen(s->url) != s->url_len) {
        s->finished = 1;
        s->status = -1;
        set_error_locked(s, "only http and https URLs are supported");
        s->state = SLOT_DONE;
        return 0;
    }
    CURL *easy = p_easy_init();
    if (!easy) {
        s->finished = 1;
        s->status = -1;
        set_error_locked(s, "curl_easy_init failed");
        s->state = SLOT_DONE;
        return 0;
    }
    s->easy = easy;
    if (s->hdr && s->hdr_len) {
        char *p = s->hdr;
        size_t rem = s->hdr_len;
        while (rem > 0) {
            char *nl = (char *)memchr(p, '\n', rem);
            size_t line_len = nl ? (size_t)(nl - p) : rem;
            size_t consumed = nl ? line_len + 1 : rem;
            size_t ll = line_len;
            if (ll > 0 && p[ll - 1] == '\r') ll--;
            p[ll] = '\0';
            if (ll > 0) {
                if (!append_header(s, p)) {
                    release_slot_locked(s);
                    s->finished = 1;
                    s->status = -1;
                    set_error_locked(s, "out of memory");
                    s->state = SLOT_DONE;
                    return 0;
                }
            }
            p += consumed;
            rem -= consumed;
        }
    }
    if (!append_header(s, "Expect:")) {
        release_slot_locked(s);
        s->finished = 1;
        s->status = -1;
        set_error_locked(s, "out of memory");
        s->state = SLOT_DONE;
        return 0;
    }
    p_easy_setopt(easy, CURLOPT_URL, s->url);
    p_easy_setopt(easy, CURLOPT_HTTPHEADER, s->slist);
    p_easy_setopt(easy, CURLOPT_WRITEFUNCTION, write_cb);
    p_easy_setopt(easy, CURLOPT_WRITEDATA, s);
    p_easy_setopt(easy, CURLOPT_HEADERFUNCTION, header_cb);
    p_easy_setopt(easy, CURLOPT_HEADERDATA, s);
    p_easy_setopt(easy, CURLOPT_XFERINFOFUNCTION, progress_cb);
    p_easy_setopt(easy, CURLOPT_XFERINFODATA, s);
    p_easy_setopt(easy, CURLOPT_NOPROGRESS, 0L);
    p_easy_setopt(easy, CURLOPT_NOSIGNAL, 1L);
    p_easy_setopt(easy, CURLOPT_TCP_NODELAY, 1L);
    p_easy_setopt(easy, CURLOPT_TCP_KEEPALIVE, 1L);
    p_easy_setopt(easy, CURLOPT_CONNECTTIMEOUT, 15L);
    p_easy_setopt(easy, CURLOPT_TIMEOUT, 0L);
    p_easy_setopt(easy, CURLOPT_LOW_SPEED_LIMIT, 1L);
    p_easy_setopt(easy, CURLOPT_LOW_SPEED_TIME, 300L);
    p_easy_setopt(easy, CURLOPT_HTTP_VERSION, (long)CURL_HTTP_VERSION_2TLS);
    p_easy_setopt(easy, CURLOPT_PROTOCOLS, (long)(CURLPROTO_HTTP | CURLPROTO_HTTPS));
    p_easy_setopt(easy, CURLOPT_REDIR_PROTOCOLS, (long)(CURLPROTO_HTTP | CURLPROTO_HTTPS));
    if (s->is_get) {
        p_easy_setopt(easy, CURLOPT_HTTPGET, 1L);
        p_easy_setopt(easy, CURLOPT_FOLLOWLOCATION, 1L);
        p_easy_setopt(easy, CURLOPT_MAXREDIRS, 5L);
        p_easy_setopt(easy, CURLOPT_ACCEPT_ENCODING, "gzip");
    } else {
        p_easy_setopt(easy, CURLOPT_POST, 1L);
        p_easy_setopt(easy, CURLOPT_POSTFIELDS, (char *)s->body);
        p_easy_setopt(easy, CURLOPT_POSTFIELDSIZE_LARGE, (curl_off_t)s->body_len);
        p_easy_setopt(easy, CURLOPT_FOLLOWLOCATION, 0L);
    }
    if (p_multi_add(g_multi, easy) != CURLM_OK) {
        release_slot_locked(s);
        s->finished = 1;
        s->status = -1;
        set_error_locked(s, "curl_multi_add_handle failed");
        s->state = SLOT_DONE;
        return 0;
    }
    s->added = 1;
    s->state = SLOT_ACTIVE;
    return 1;
}

static void scan_slots(void) {
    for (int i = 0; i < SLOT_COUNT; i++) {
        Slot *s = &g_slots[i];
        int wake = 0;
        pthread_mutex_lock(&s->mu);
        if (s->state == SLOT_FREE) {
            pthread_mutex_unlock(&s->mu);
            continue;
        }
        if (atomic_load(&s->cancel)) {
            release_slot_locked(s);
            pthread_mutex_unlock(&s->mu);
            continue;
        }
        if (s->state == SLOT_QUEUED) {
            start_transfer_locked(s);
            if (s->state == SLOT_DONE) wake = 1;
        }
        pthread_mutex_unlock(&s->mu);
        if (wake) wake_pipe();
    }
}

static int warm_options(CURL *easy, const char *url) {
    p_easy_setopt(easy, CURLOPT_URL, url);
    p_easy_setopt(easy, CURLOPT_NOBODY, 1L);
    p_easy_setopt(easy, CURLOPT_WRITEFUNCTION, ignore_write_cb);
    p_easy_setopt(easy, CURLOPT_HEADERFUNCTION, ignore_header_cb);
    p_easy_setopt(easy, CURLOPT_NOPROGRESS, 1L);
    p_easy_setopt(easy, CURLOPT_NOSIGNAL, 1L);
    p_easy_setopt(easy, CURLOPT_TCP_NODELAY, 1L);
    p_easy_setopt(easy, CURLOPT_TCP_KEEPALIVE, 1L);
    p_easy_setopt(easy, CURLOPT_CONNECTTIMEOUT, 15L);
    p_easy_setopt(easy, CURLOPT_TIMEOUT_MS, 15000L);
    p_easy_setopt(easy, CURLOPT_HTTP_VERSION, (long)CURL_HTTP_VERSION_2TLS);
    p_easy_setopt(easy, CURLOPT_PROTOCOLS, (long)(CURLPROTO_HTTP | CURLPROTO_HTTPS));
    p_easy_setopt(easy, CURLOPT_REDIR_PROTOCOLS, (long)(CURLPROTO_HTTP | CURLPROTO_HTTPS));
    if (p_multi_add(g_multi, easy) != CURLM_OK) return 0;
    return 1;
}

static void maybe_start_warm(void) {
    if (g_warm_easy) return;
    char *url = NULL;
    pthread_mutex_lock(&g_meta);
    if (g_warm_pending) {
        url = g_warm_pending;
        g_warm_pending = NULL;
    }
    pthread_mutex_unlock(&g_meta);
    if (!url) return;
    if (!valid_url(url)) {
        free(url);
        return;
    }
    CURL *easy = p_easy_init();
    if (!easy) {
        free(url);
        return;
    }
    if (!warm_options(easy, url)) {
        p_easy_cleanup(easy);
        free(url);
        return;
    }
    g_warm_easy = easy;
    g_warm_url = url;
}

static void drain_info(void) {
    for (;;) {
        int left = 0;
        CURLMsg *msg = p_multi_info_read(g_multi, &left);
        if (!msg) break;
        if (msg->msg != CURLMSG_DONE) continue;
        CURL *easy = msg->easy_handle;
        CURLcode rc = msg->data.result;
        if (g_warm_easy && easy == g_warm_easy) {
            p_multi_remove(g_multi, easy);
            p_easy_cleanup(easy);
            free(g_warm_url);
            g_warm_url = NULL;
            g_warm_easy = NULL;
            continue;
        }
        for (int i = 0; i < SLOT_COUNT; i++) {
            Slot *s = &g_slots[i];
            pthread_mutex_lock(&s->mu);
            if (s->state != SLOT_ACTIVE || s->easy != easy) {
                pthread_mutex_unlock(&s->mu);
                continue;
            }
            if (atomic_load(&s->cancel)) {
                release_slot_locked(s);
                pthread_mutex_unlock(&s->mu);
                break;
            }
            long code = 0;
            p_easy_getinfo(easy, CURLINFO_RESPONSE_CODE, &code);
            if ((int)rc != CURLE_OK) {
                s->status = -1;
                if (s->too_large) set_error_locked(s, "response exceeds 64 MB");
                else if (s->oom) set_error_locked(s, "out of memory");
                else {
                    const char *m = p_easy_strerror(rc);
                    set_error_locked(s, m ? m : "transport error");
                }
            } else if (s->status == 0 && code > 0) {
                s->status = (int32_t)code;
            }
            p_multi_remove(g_multi, easy);
            p_easy_cleanup(easy);
            s->added = 0;
            if (s->slist) p_slist_free_all(s->slist);
            s->slist = NULL;
            free(s->url);
            free(s->hdr);
            free(s->body);
            s->url = NULL;
            s->hdr = NULL;
            s->body = NULL;
            s->url_len = 0;
            s->hdr_len = 0;
            s->body_len = 0;
            s->easy = NULL;
            s->finished = 1;
            s->state = SLOT_DONE;
            pthread_mutex_unlock(&s->mu);
            wake_pipe();
            break;
        }
    }
}

static int load_curl(void) {
    const char *paths[2];
    int npaths = 0;
#ifdef __APPLE__
    paths[npaths++] = "/usr/lib/libcurl.4.dylib";
#else
    paths[npaths++] = "libcurl.so.4";
    paths[npaths++] = "libcurl-gnutls.so.4";
#endif
    void *lib = NULL;
    const char *last = "unknown error";
    for (int i = 0; i < npaths; i++) {
        lib = dlopen(paths[i], RTLD_NOW | RTLD_LOCAL);
        if (lib) break;
        const char *e = dlerror();
        if (e) last = e;
    }
    if (!lib) {
        snprintf(g_load_error, sizeof(g_load_error), "libcurl could not be loaded: %s", last);
        return 0;
    }
    int ok = 1;
#define LOAD_SYM(field, name)                 \
    do {                                      \
        void *sym_ = dlsym(lib, name);        \
        memcpy(&field, &sym_, sizeof(field)); \
        if (!field) ok = 0;                   \
    } while (0)
    LOAD_SYM(p_global_init, "curl_global_init");
    LOAD_SYM(p_easy_init, "curl_easy_init");
    LOAD_SYM(p_easy_cleanup, "curl_easy_cleanup");
    LOAD_SYM(p_easy_setopt, "curl_easy_setopt");
    LOAD_SYM(p_easy_getinfo, "curl_easy_getinfo");
    LOAD_SYM(p_easy_strerror, "curl_easy_strerror");
    LOAD_SYM(p_slist_append, "curl_slist_append");
    LOAD_SYM(p_slist_free_all, "curl_slist_free_all");
    LOAD_SYM(p_multi_init, "curl_multi_init");
    LOAD_SYM(p_multi_add, "curl_multi_add_handle");
    LOAD_SYM(p_multi_remove, "curl_multi_remove_handle");
    LOAD_SYM(p_multi_perform, "curl_multi_perform");
    LOAD_SYM(p_multi_poll, "curl_multi_poll");
    LOAD_SYM(p_multi_wakeup, "curl_multi_wakeup");
    LOAD_SYM(p_multi_info_read, "curl_multi_info_read");
#undef LOAD_SYM
    if (!ok) {
        snprintf(g_load_error, sizeof(g_load_error), "libcurl could not be loaded: missing symbols");
        return 0;
    }
    if (p_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) {
        snprintf(g_load_error, sizeof(g_load_error), "libcurl could not be initialized");
        return 0;
    }
    CURLM *m = p_multi_init();
    if (!m) {
        snprintf(g_load_error, sizeof(g_load_error), "libcurl could not create a multi handle");
        return 0;
    }
    pthread_mutex_lock(&g_meta);
    g_multi = m;
    pthread_mutex_unlock(&g_meta);
    return 1;
}

static void fail_loop(void) {
    pthread_mutex_lock(&g_meta);
    free(g_warm_pending);
    g_warm_pending = NULL;
    pthread_mutex_unlock(&g_meta);
    for (;;) {
        uint64_t seen;
        pthread_mutex_lock(&g_meta);
        seen = g_wake_seq;
        pthread_mutex_unlock(&g_meta);
        int wake = 0;
        for (int i = 0; i < SLOT_COUNT; i++) {
            Slot *s = &g_slots[i];
            pthread_mutex_lock(&s->mu);
            if (s->state == SLOT_FREE) {
                pthread_mutex_unlock(&s->mu);
                continue;
            }
            if (atomic_load(&s->cancel)) {
                release_slot_locked(s);
                pthread_mutex_unlock(&s->mu);
                continue;
            }
            if (s->state == SLOT_QUEUED || s->state == SLOT_ACTIVE) {
                s->finished = 1;
                s->status = -1;
                set_error_locked(s, g_load_error);
                s->state = SLOT_DONE;
                wake = 1;
            }
            pthread_mutex_unlock(&s->mu);
        }
        if (wake) wake_pipe();
        pthread_mutex_lock(&g_meta);
        while (g_wake_seq == seen) pthread_cond_wait(&g_cond, &g_meta);
        pthread_mutex_unlock(&g_meta);
    }
}

static void *net_thread(void *arg) {
    (void)arg;
    sigset_t all;
    sigfillset(&all);
    pthread_sigmask(SIG_SETMASK, &all, NULL);
    if (!load_curl()) fail_loop();
    for (;;) {
        scan_slots();
        maybe_start_warm();
        int running = 0;
        CURLMcode mc;
        do {
            mc = p_multi_perform(g_multi, &running);
        } while (mc == CURLM_CALL_MULTI_PERFORM);
        drain_info();
        scan_slots();
        maybe_start_warm();
        if (mc != CURLM_OK) {
            struct timespec ts;
            ts.tv_sec = 0;
            ts.tv_nsec = 10000000L;
            nanosleep(&ts, NULL);
        }
        int numfds = 0;
        p_multi_poll(g_multi, NULL, 0, 1000, &numfds);
    }
    return NULL;
}

static int ensure_thread(void) {
    pthread_mutex_lock(&g_meta);
    if (g_thread_started) {
        pthread_mutex_unlock(&g_meta);
        return 1;
    }
    int fds[2];
    if (pipe(fds) != 0) {
        pthread_mutex_unlock(&g_meta);
        return 0;
    }
    for (int i = 0; i < 2; i++) {
        int fl = fcntl(fds[i], F_GETFL, 0);
        if (fl >= 0) fcntl(fds[i], F_SETFL, fl | O_NONBLOCK);
        int fdfl = fcntl(fds[i], F_GETFD, 0);
        if (fdfl >= 0) fcntl(fds[i], F_SETFD, fdfl | FD_CLOEXEC);
    }
    atomic_store(&g_wake_rfd, fds[0]);
    atomic_store(&g_wake_wfd, fds[1]);
    pthread_t tid;
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    int rc = pthread_create(&tid, &attr, net_thread, NULL);
    pthread_attr_destroy(&attr);
    if (rc != 0) {
        close(fds[0]);
        close(fds[1]);
        atomic_store(&g_wake_rfd, -1);
        atomic_store(&g_wake_wfd, -1);
        pthread_mutex_unlock(&g_meta);
        return 0;
    }
    g_thread_started = 1;
    pthread_mutex_unlock(&g_meta);
    return 1;
}

void sys_net_warm(const uint8_t *u, size_t n) {
    if (!u || n == 0) return;
    char *url = (char *)malloc(n + 1);
    if (!url) return;
    memcpy(url, u, n);
    url[n] = '\0';
    if (!ensure_thread()) {
        free(url);
        return;
    }
    pthread_mutex_lock(&g_meta);
    free(g_warm_pending);
    g_warm_pending = url;
    wake_locked();
    pthread_mutex_unlock(&g_meta);
}

int32_t sys_net_open(const uint8_t *u, size_t un, const uint8_t *h, size_t hn, const uint8_t *b, size_t bn) {
    if (!ensure_thread()) return -1;
    if ((un && !u) || (hn && !h) || (bn && !b)) return -1;
    if (un == (size_t)-1 || (hn && hn == (size_t)-1)) return -1;
    for (int i = 0; i < SLOT_COUNT; i++) {
        Slot *s = &g_slots[i];
        pthread_mutex_lock(&s->mu);
        if (s->state != SLOT_FREE) {
            pthread_mutex_unlock(&s->mu);
            continue;
        }
        char *url = (char *)malloc(un + 1);
        char *hdr = hn ? (char *)malloc(hn + 1) : NULL;
        uint8_t *body = bn ? (uint8_t *)malloc(bn) : NULL;
        if (!url || (hn && !hdr) || (bn && !body)) {
            free(url);
            free(hdr);
            free(body);
            pthread_mutex_unlock(&s->mu);
            return -1;
        }
        if (un) memcpy(url, u, un);
        url[un] = '\0';
        if (hn) {
            memcpy(hdr, h, hn);
            hdr[hn] = '\0';
        }
        if (bn) memcpy(body, b, bn);
        s->url = url;
        s->url_len = un;
        s->hdr = hdr;
        s->hdr_len = hn;
        s->body = body;
        s->body_len = bn;
        s->easy = NULL;
        s->slist = NULL;
        s->added = 0;
        s->buf = NULL;
        s->rpos = 0;
        s->wpos = 0;
        s->bcap = 0;
        s->finished = 0;
        s->status = 0;
        s->err_len = 0;
        s->err[0] = '\0';
        s->is_get = 0;
        s->pending_status = 0;
        s->saw_location = 0;
        s->too_large = 0;
        s->oom = 0;
        atomic_store(&s->cancel, 0);
        s->state = SLOT_QUEUED;
        pthread_mutex_unlock(&s->mu);
        wake_thread();
        return i;
    }
    return -1;
}

int64_t sys_net_read(int32_t h, uint8_t *buf, size_t cap) {
    if (h < 0 || h >= SLOT_COUNT) return -1;
    if (cap && !buf) return -1;
    Slot *s = &g_slots[h];
    pthread_mutex_lock(&s->mu);
    if (s->state == SLOT_FREE) {
        pthread_mutex_unlock(&s->mu);
        return -1;
    }
    size_t avail = s->wpos - s->rpos;
    if (avail > 0 && cap > 0) {
        size_t n = cap < avail ? cap : avail;
        memcpy(buf, s->buf + s->rpos, n);
        s->rpos += n;
        if (s->rpos == s->wpos) {
            s->rpos = 0;
            s->wpos = 0;
        }
        pthread_mutex_unlock(&s->mu);
        return (int64_t)n;
    }
    int done = s->finished;
    pthread_mutex_unlock(&s->mu);
    return done ? -1 : 0;
}

int32_t sys_net_status(int32_t h) {
    if (h < 0 || h >= SLOT_COUNT) return -1;
    Slot *s = &g_slots[h];
    pthread_mutex_lock(&s->mu);
    int32_t st = s->state == SLOT_FREE ? -1 : s->status;
    pthread_mutex_unlock(&s->mu);
    return st;
}

int64_t sys_net_error(int32_t h, uint8_t *buf, size_t cap) {
    if (h < 0 || h >= SLOT_COUNT) return 0;
    Slot *s = &g_slots[h];
    pthread_mutex_lock(&s->mu);
    if (s->state == SLOT_FREE) {
        pthread_mutex_unlock(&s->mu);
        return 0;
    }
    size_t n = s->err_len < cap ? s->err_len : cap;
    if (n && buf) memcpy(buf, s->err, n);
    pthread_mutex_unlock(&s->mu);
    return (int64_t)n;
}

void sys_net_close(int32_t h) {
    if (h < 0 || h >= SLOT_COUNT) return;
    Slot *s = &g_slots[h];
    pthread_mutex_lock(&s->mu);
    if (s->state == SLOT_FREE) {
        pthread_mutex_unlock(&s->mu);
        return;
    }
    atomic_store(&s->cancel, 1);
    pthread_mutex_unlock(&s->mu);
    wake_thread();
}

int32_t sys_net_wake_fd(void) {
    return atomic_load(&g_wake_rfd);
}

void sys_net_wake_drain(void) {
    int fd = atomic_load(&g_wake_rfd);
    if (fd < 0) return;
    char tmp[64];
    for (;;) {
        ssize_t r = read(fd, tmp, sizeof(tmp));
        if (r > 0) continue;
        if (r < 0 && errno == EINTR) continue;
        break;
    }
    atomic_store(&g_wake_pending, 0);
}
