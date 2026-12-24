#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif
#include "sys.h"
#include <arpa/inet.h>
#include <curl/curl.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <pthread.h>
#ifdef __APPLE__
#include <pthread/qos.h>
#endif
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define SLOT_COUNT 16
#define MAX_BUFFERED ((size_t)64 * 1024 * 1024)
typedef CURLcode (*FnGlobalInit)(long); typedef CURL *(*FnEasyInit)(void);
typedef void (*FnEasyCleanup)(CURL *); typedef CURLcode (*FnEasySetopt)(CURL *, CURLoption, ...); typedef void (*FnEasyReset)(CURL *);
typedef CURLcode (*FnEasyGetinfo)(CURL *, CURLINFO, ...); typedef const char *(*FnEasyStrerror)(CURLcode);
typedef struct curl_slist *(*FnSlistAppend)(struct curl_slist *, const char *);
typedef void (*FnSlistFreeAll)(struct curl_slist *); typedef CURLM *(*FnMultiInit)(void);
typedef CURLMcode (*FnMultiAdd)(CURLM *, CURL *); typedef CURLMcode (*FnMultiRemove)(CURLM *, CURL *);
typedef CURLMcode (*FnMultiPerform)(CURLM *, int *);
typedef CURLMcode (*FnMultiPoll)(CURLM *, struct curl_waitfd *, unsigned int, int, int *);
typedef CURLMcode (*FnMultiWakeup)(CURLM *); typedef CURLMsg *(*FnMultiInfoRead)(CURLM *, int *);
enum { SLOT_FREE = 0, SLOT_QUEUED, SLOT_ACTIVE, SLOT_DONE };
typedef struct Slot {
    int state, added, is_get, pending_status, saw_location;
    int redirected, host_check, no_addr_check, last_local, blocked_local;
    int32_t status;
    atomic_int cancel;
    char err[256];
    size_t err_len, rpos, wpos, bcap, url_len, hdr_len, body_len;
    uint8_t *buf, *body;
    char *url, *hdr;
    CURL *easy;
    struct curl_slist *slist;
} Slot;

static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_cond = PTHREAD_COND_INITIALIZER;
static Slot g_slots[SLOT_COUNT];
static int g_thread_started;
static uint64_t g_wake_seq;
static atomic_int g_wake_rfd = -1, g_wake_wfd = -1;
static CURLM *g_multi;
static int g_prereq_ok, g_opensocket_ok;
static char g_load_error[256];
static char *g_warm_pending, *g_warm_url;
static CURL *g_warm_easy;
static FnGlobalInit p_global_init; static FnEasyInit p_easy_init; static FnEasyCleanup p_easy_cleanup;
static FnEasySetopt p_easy_setopt; static FnEasyGetinfo p_easy_getinfo; static FnEasyStrerror p_easy_strerror;
static FnEasyReset p_easy_reset;
static CURL *g_idle_easy;
static FnSlistAppend p_slist_append; static FnSlistFreeAll p_slist_free_all;
static FnMultiInit p_multi_init; static FnMultiAdd p_multi_add; static FnMultiRemove p_multi_remove;
static FnMultiPerform p_multi_perform; static FnMultiPoll p_multi_poll; static FnMultiWakeup p_multi_wakeup;
static FnMultiInfoRead p_multi_info_read;
#if defined(__APPLE__)
typedef CURLsslset (*FnGlobalSslset)(curl_sslbackend, const char *, const curl_ssl_backend ***);
static FnGlobalSslset p_global_sslset;
#endif

#define OPT(e, o, v) p_easy_setopt((e), CURLOPT_##o, (v))
static void wake_pipe(void) {
    int fd = atomic_load(&g_wake_wfd);
    if (fd < 0) return;
    char b = 1; ssize_t w;
    do { w = write(fd, &b, 1); } while (w < 0 && errno == EINTR);
}
static void wake_locked(void) {
    g_wake_seq++;
    if (g_multi) { if (p_multi_wakeup) p_multi_wakeup(g_multi); } else pthread_cond_broadcast(&g_cond);
}
static void wake_thread(void) { pthread_mutex_lock(&g_mu); wake_locked(); pthread_mutex_unlock(&g_mu); }
static void set_err(Slot *s, const char *msg) {
    size_t n = strlen(msg);
    if (n >= sizeof(s->err)) n = sizeof(s->err) - 1;
    memcpy(s->err, msg, n); s->err[n] = '\0'; s->err_len = n;
}
static CURL *take_easy(void) {
    CURL *e = g_idle_easy;
    if (e) { g_idle_easy = NULL; p_easy_reset(e); return e; }
    return p_easy_init();
}
static void free_request_locked(Slot *s, int park) {
    if (s->easy) {
        if (s->added && g_multi) p_multi_remove(g_multi, s->easy);
        if (park && !g_idle_easy && p_easy_reset) { p_easy_reset(s->easy); g_idle_easy = s->easy; }
        else p_easy_cleanup(s->easy);
        s->easy = NULL;
    }
    s->added = 0;
    if (s->slist) p_slist_free_all(s->slist);
    s->slist = NULL;
    free(s->url); free(s->hdr); free(s->body);
    s->url = NULL; s->hdr = NULL; s->body = NULL;
    s->url_len = s->hdr_len = s->body_len = 0;
}
static void release_slot_locked(Slot *s) {
    free_request_locked(s, 0); free(s->buf); s->buf = NULL;
    s->rpos = s->wpos = s->bcap = s->status = 0;
    s->err[0] = '\0'; s->err_len = 0;
    s->is_get = s->pending_status = s->saw_location = 0;
    s->redirected = s->host_check = s->no_addr_check = s->last_local = s->blocked_local = 0;
    atomic_store(&s->cancel, 0); s->state = SLOT_FREE;
}
static int prefix_ci(const char *s, const char *p) {
    for (; *p; s++, p++) {
        unsigned char a = (unsigned char)*s;
        if (a >= 'A' && a <= 'Z') a = (unsigned char)(a - 'A' + 'a');
        if (a != (unsigned char)*p) return 0;
    }
    return 1;
}
static int valid_url(const char *u) { return u && (prefix_ci(u, "http://") || prefix_ci(u, "https://")); }
static int ipv4_local(const uint8_t *p) {
    return p[0] == 0 || p[0] == 127 || p[0] == 10 ||
        (p[0] == 172 && p[1] >= 16 && p[1] <= 31) ||
        (p[0] == 192 && p[1] == 168) ||
        (p[0] == 169 && p[1] == 254) ||
        (p[0] == 100 && p[1] >= 64 && p[1] <= 127);
}
static int ipv6_local(const uint8_t *p) {
    int zero10 = 1;
    for (int i = 0; i < 10; i++) if (p[i]) zero10 = 0;
    if (zero10 && p[10] == 0xff && p[11] == 0xff) return ipv4_local(p + 12);
    if (zero10 && p[10] == 0 && p[11] == 0) return ipv4_local(p + 12);
    if ((p[0] & 0xfe) == 0xfc) return 1;
    if (p[0] == 0xfe && (p[1] & 0xc0) == 0x80) return 1;
    if (p[0] == 0xfe && (p[1] & 0xc0) == 0xc0) return 1;
    return 0;
}
static int sockaddr_local(const struct sockaddr *sa, socklen_t len) {
    if (sa->sa_family == AF_INET && len >= (socklen_t)sizeof(struct sockaddr_in)) {
        const struct sockaddr_in *sin = (const struct sockaddr_in *)sa;
        return ipv4_local((const uint8_t *)&sin->sin_addr);
    }
    if (sa->sa_family == AF_INET6 && len >= (socklen_t)sizeof(struct sockaddr_in6)) {
        const struct sockaddr_in6 *sin6 = (const struct sockaddr_in6 *)sa;
        return ipv6_local((const uint8_t *)&sin6->sin6_addr);
    }
    return 1;
}
static int ip_text_local(const char *ip) {
    if (!ip || !*ip) return 1;
    char buf[64];
    size_t n = 0;
    while (ip[n] && ip[n] != '%' && n + 1 < sizeof(buf)) { buf[n] = ip[n]; n++; }
    if (ip[n] && ip[n] != '%') return 1;
    buf[n] = '\0';
    uint8_t tmp[16];
    if (inet_pton(AF_INET, buf, tmp) == 1) return ipv4_local(tmp);
    if (inet_pton(AF_INET6, buf, tmp) == 1) return ipv6_local(tmp);
    return 1;
}
static size_t authority_host(const char *p, const char *end, char *out, size_t cap) {
    if (!p || !end || p >= end) return 0;
    const char *hs = p;
    for (const char *q = p; q < end; q++) if (*q == '@') hs = q + 1;
    if (hs >= end) return 0;
    const char *he = end;
    if (*hs == '[') {
        const char *rb = hs + 1;
        while (rb < end && *rb != ']') rb++;
        if (rb < end) he = rb + 1;
    } else {
        for (const char *q = hs; q < end; q++) if (*q == ':') { he = q; break; }
    }
    size_t n = (size_t)(he - hs);
    if (n == 0 || n >= cap) return 0;
    for (size_t i = 0; i < n; i++) {
        unsigned char c = (unsigned char)hs[i];
        if (c >= 'A' && c <= 'Z') c = (unsigned char)(c - 'A' + 'a');
        out[i] = (char)c;
    }
    out[n] = '\0';
    return n;
}
static size_t url_host_of(const char *u, char *out, size_t cap) {
    if (!u) return 0;
    const char *p;
    if (prefix_ci(u, "http://")) p = u + 7;
    else if (prefix_ci(u, "https://")) p = u + 8;
    else return 0;
    const char *end = p;
    while (*end && *end != '/' && *end != '?' && *end != '#') end++;
    return authority_host(p, end, out, cap);
}
static int location_host_differs(const char *v, size_t vl, const char *orig_url) {
    char oh[256], nh[256];
    if (!url_host_of(orig_url, oh, sizeof(oh))) return 1;
    if (vl == 0) return 0;
    const char *end = v + vl, *auth = NULL;
    if (vl >= 7 && prefix_ci(v, "http://")) auth = v + 7;
    else if (vl >= 8 && prefix_ci(v, "https://")) auth = v + 8;
    else if (vl >= 2 && v[0] == '/' && v[1] == '/') auth = v + 2;
    else {
        const char *q = v;
        while (q < end && *q != '/' && *q != '?' && *q != '#' && *q != ':') q++;
        if (q < end && *q == ':') return 1;
        return 0;
    }
    const char *ae = auth;
    while (ae < end && *ae != '/' && *ae != '?' && *ae != '#') ae++;
    if (!authority_host(auth, ae, nh, sizeof(nh))) return 1;
    return strcmp(oh, nh) != 0;
}
static int redirect_status(int code) {
    return code == 301 || code == 302 || code == 303 || code == 307 || code == 308;
}
static int fail_redirect(Slot *s, const char *msg) {
    pthread_mutex_lock(&g_mu);
    if (s->state == SLOT_ACTIVE && !atomic_load(&s->cancel)) set_err(s, msg);
    pthread_mutex_unlock(&g_mu);
    return 0;
}
static curl_socket_t opensocket_cb(void *ud, curlsocktype purpose, struct curl_sockaddr *address) {
    (void)purpose;
    Slot *s = (Slot *)ud;
    int local = sockaddr_local(&address->addr, (socklen_t)address->addrlen);
    if (s) s->last_local = local;
    if (s && s->redirected && local) {
        s->blocked_local = 1;
        return CURL_SOCKET_BAD;
    }
    if (s) s->blocked_local = 0;
    curl_socket_t fd = socket(address->family, address->socktype, address->protocol);
    if (fd == CURL_SOCKET_BAD) return CURL_SOCKET_BAD;
    int fl = fcntl(fd, F_GETFD, 0);
    if (fl >= 0) fcntl(fd, F_SETFD, fl | FD_CLOEXEC);
    return fd;
}
#if LIBCURL_VERSION_NUM >= 0x075000
static int prereq_cb(void *ud, char *primary_ip, char *local_ip, int primary_port, int local_port) {
    (void)local_ip; (void)primary_port; (void)local_port;
    Slot *s = (Slot *)ud;
    if (!s || !s->redirected) return CURL_PREREQFUNC_OK;
    if (!ip_text_local(primary_ip)) return CURL_PREREQFUNC_OK;
    s->blocked_local = 1;
    return CURL_PREREQFUNC_ABORT;
}
#endif
static int progress_cb(void *ud, curl_off_t a, curl_off_t b, curl_off_t c, curl_off_t d) {
    (void)a; (void)b; (void)c; (void)d;
    return atomic_load(&((Slot *)ud)->cancel) ? 1 : 0;
}
static size_t discard_cb(char *ptr, size_t size, size_t nmemb, void *ud) {
    (void)ptr; (void)ud;
    return size && nmemb > ((size_t)-1) / size ? 0 : size * nmemb;
}
static size_t write_cb(char *ptr, size_t size, size_t nmemb, void *ud) {
    Slot *s = (Slot *)ud;
    if (size && nmemb > ((size_t)-1) / size) return 0;
    size_t n = size * nmemb;
    if (!n) return 0;
    pthread_mutex_lock(&g_mu);
    if (s->state != SLOT_ACTIVE || atomic_load(&s->cancel)) { pthread_mutex_unlock(&g_mu); return 0; }
    size_t avail = s->wpos - s->rpos;
    if (avail > MAX_BUFFERED || n > MAX_BUFFERED - avail) {
        set_err(s, "response exceeds 64 MB"); pthread_mutex_unlock(&g_mu); return 0;
    }
    if (s->bcap - s->wpos < n) {
        size_t need = avail + n;
        if (s->rpos > 0 && s->bcap >= need) {
            memmove(s->buf, s->buf + s->rpos, avail); s->rpos = 0; s->wpos = avail;
        } else {
            size_t ncap = s->bcap ? s->bcap : 4096;
            while (ncap < need) ncap = ncap > MAX_BUFFERED / 2 ? MAX_BUFFERED : ncap * 2;
            if (ncap > MAX_BUFFERED) ncap = MAX_BUFFERED;
            uint8_t *nb = (uint8_t *)realloc(s->buf, ncap);
            if (!nb) { set_err(s, "out of memory"); pthread_mutex_unlock(&g_mu); return 0; }
            if (s->rpos > 0 && avail) memmove(nb, nb + s->rpos, avail);
            s->buf = nb; s->bcap = ncap; s->rpos = 0; s->wpos = avail;
        }
    }
    memcpy(s->buf + s->wpos, ptr, n); s->wpos += n;
    pthread_mutex_unlock(&g_mu); wake_pipe();
    return n;
}
static int parse_status_line(const char *b, size_t len) {
    size_t i = 5; int code = 0, digits = 0;
    while (i < len && b[i] != ' ') i++;
    while (i < len && b[i] == ' ') i++;
    while (i < len && b[i] >= '0' && b[i] <= '9' && digits < 3) code = code * 10 + (b[i++] - '0'), digits++;
    return digits ? code : 0;
}
static size_t header_cb(char *buf, size_t size, size_t nitems, void *ud) {
    Slot *s = (Slot *)ud;
    if (size && nitems > ((size_t)-1) / size) return 0;
    size_t len = size * nitems;
    if (len >= 5 && !memcmp(buf, "HTTP/", 5)) {
        s->pending_status = parse_status_line(buf, len);
        s->saw_location = 0;
        return len;
    }
    if ((len == 2 && buf[0] == '\r' && buf[1] == '\n') || (len == 1 && buf[0] == '\n')) {
        int code = s->pending_status, wake = 0;
        int redirect = redirect_status(code);
        s->pending_status = 0;
        if (code > 0 && !(code >= 100 && code < 200) && !(s->is_get && redirect && s->saw_location)) {
            pthread_mutex_lock(&g_mu);
            if (s->state == SLOT_ACTIVE && !atomic_load(&s->cancel)) { s->status = code; wake = 1; }
            pthread_mutex_unlock(&g_mu);
        } else if (s->is_get && redirect && s->saw_location) {
            s->redirected = 1;
        }
        s->saw_location = 0;
        if (wake) wake_pipe();
        return len;
    }
    if (len >= 9 && prefix_ci(buf, "location:")) {
        s->saw_location = 1;
        if (s->is_get && redirect_status(s->pending_status) && (s->host_check || s->no_addr_check)) {
            if (s->no_addr_check) return (size_t)fail_redirect(s, "redirect refused: cannot verify target address");
            const char *v = buf + 9;
            size_t vl = len - 9;
            while (vl && (*v == ' ' || *v == '\t')) { v++; vl--; }
            while (vl && (v[vl - 1] == '\r' || v[vl - 1] == '\n' || v[vl - 1] == ' ' || v[vl - 1] == '\t')) vl--;
            if (location_host_differs(v, vl, s->url)) return (size_t)fail_redirect(s, "redirect to another host refused");
            if (s->last_local) return (size_t)fail_redirect(s, "redirect to local address refused");
        }
    }
    return len;
}
static int append_header(Slot *s, const char *line) {
    s->slist = p_slist_append(s->slist, line);
    return s->slist != NULL;
}
static int fail_transfer(Slot *s, const char *msg) {
    free_request_locked(s, 0); s->status = -1; set_err(s, msg); s->state = SLOT_DONE; return 0;
}
static void set_common(CURL *e) {
    OPT(e, NOSIGNAL, 1L); OPT(e, TCP_NODELAY, 1L); OPT(e, TCP_KEEPALIVE, 1L); OPT(e, CONNECTTIMEOUT, 15L);
    OPT(e, BUFFERSIZE, 8192L);
    OPT(e, HTTP_VERSION, (long)CURL_HTTP_VERSION_2TLS);
    OPT(e, PROTOCOLS, (long)(CURLPROTO_HTTP | CURLPROTO_HTTPS));
    OPT(e, REDIR_PROTOCOLS, (long)(CURLPROTO_HTTP | CURLPROTO_HTTPS));
}
static int start_transfer_locked(Slot *s) {
    s->is_get = s->body_len == 0;
    s->redirected = s->host_check = s->no_addr_check = s->last_local = s->blocked_local = 0;
    if (!s->url_len || !valid_url(s->url) || strlen(s->url) != s->url_len)
        return fail_transfer(s, "only http and https URLs are supported");
    CURL *e = take_easy();
    if (!e) return fail_transfer(s, "curl_easy_init failed");
    s->easy = e;
    if (s->hdr && s->hdr_len) {
        char *p = s->hdr; size_t rem = s->hdr_len;
        while (rem) {
            char *nl = (char *)memchr(p, '\n', rem);
            size_t ll = nl ? (size_t)(nl - p) : rem, consumed = nl ? ll + 1 : rem;
            if (ll && p[ll - 1] == '\r') ll--;
            p[ll] = '\0';
            if (ll && !append_header(s, p)) return fail_transfer(s, "out of memory");
            p += consumed; rem -= consumed;
        }
    }
    if (!append_header(s, "Expect:")) return fail_transfer(s, "out of memory");
    OPT(e, URL, s->url); OPT(e, HTTPHEADER, s->slist); OPT(e, WRITEFUNCTION, write_cb);
    OPT(e, WRITEDATA, s); OPT(e, HEADERFUNCTION, header_cb); OPT(e, HEADERDATA, s);
    OPT(e, XFERINFOFUNCTION, progress_cb); OPT(e, XFERINFODATA, s); OPT(e, NOPROGRESS, 0L);
    OPT(e, TIMEOUT, 0L); OPT(e, LOW_SPEED_LIMIT, 1L); OPT(e, LOW_SPEED_TIME, 300L);
    OPT(e, UPLOAD_BUFFERSIZE, 16384L);
    set_common(e);
    if (s->is_get) {
        OPT(e, HTTPGET, 1L); OPT(e, FOLLOWLOCATION, 1L); OPT(e, MAXREDIRS, 5L); OPT(e, ACCEPT_ENCODING, "gzip");
        s->host_check = !g_prereq_ok;
        s->no_addr_check = !g_prereq_ok && !g_opensocket_ok;
#if LIBCURL_VERSION_NUM >= 0x075000
        if (g_prereq_ok) {
            if (OPT(e, PREREQFUNCTION, prereq_cb) != CURLE_OK || OPT(e, PREREQDATA, s) != CURLE_OK) {
                s->host_check = 1;
                s->no_addr_check = !g_opensocket_ok;
            }
        }
#endif
        if (g_opensocket_ok) {
            if (OPT(e, OPENSOCKETFUNCTION, opensocket_cb) != CURLE_OK || OPT(e, OPENSOCKETDATA, s) != CURLE_OK) {
                g_opensocket_ok = 0;
                if (s->host_check) s->no_addr_check = 1;
            }
        }
    } else {
        OPT(e, POST, 1L); OPT(e, POSTFIELDS, (char *)s->body);
        OPT(e, POSTFIELDSIZE_LARGE, (curl_off_t)s->body_len); OPT(e, FOLLOWLOCATION, 0L);
    }
    if (p_multi_add(g_multi, e) != CURLM_OK) return fail_transfer(s, "curl_multi_add_handle failed");
    s->added = 1; s->state = SLOT_ACTIVE;
    return 1;
}
static void scan_slots(void) {
    int wake = 0;
    pthread_mutex_lock(&g_mu);
    for (int i = 0; i < SLOT_COUNT; i++) {
        Slot *s = &g_slots[i];
        if (s->state == SLOT_FREE) continue;
        if (atomic_load(&s->cancel)) release_slot_locked(s);
        else if (s->state == SLOT_QUEUED && !start_transfer_locked(s)) wake = 1;
    }
    pthread_mutex_unlock(&g_mu);
    if (wake) wake_pipe();
}
static void maybe_start_warm(void) {
    if (g_warm_easy) return;
    pthread_mutex_lock(&g_mu);
    char *url = g_warm_pending;
    g_warm_pending = NULL;
    pthread_mutex_unlock(&g_mu);
    if (!url) return;
    CURL *e = valid_url(url) ? p_easy_init() : NULL;
    if (!e) { free(url); return; }
    OPT(e, URL, url); OPT(e, NOBODY, 1L); OPT(e, WRITEFUNCTION, discard_cb);
    OPT(e, HEADERFUNCTION, discard_cb); OPT(e, NOPROGRESS, 1L); OPT(e, TIMEOUT_MS, 15000L);
    set_common(e);
    if (p_multi_add(g_multi, e) != CURLM_OK) { p_easy_cleanup(e); free(url); return; }
    g_warm_easy = e; g_warm_url = url;
}
static void drain_info(void) {
    for (;;) {
        int left = 0; CURLMsg *msg = p_multi_info_read(g_multi, &left);
        if (!msg) break;
        if (msg->msg != CURLMSG_DONE) continue;
        CURL *easy = msg->easy_handle;
        CURLcode rc = msg->data.result;
        if (easy == g_warm_easy) {
            p_multi_remove(g_multi, easy); p_easy_cleanup(easy);
            free(g_warm_url); g_warm_url = NULL; g_warm_easy = NULL;
            continue;
        }
        int wake = 0;
        pthread_mutex_lock(&g_mu);
        for (int i = 0; i < SLOT_COUNT; i++) {
            Slot *s = &g_slots[i];
            if (s->state != SLOT_ACTIVE || s->easy != easy) continue;
            if (atomic_load(&s->cancel)) { release_slot_locked(s); break; }
            long code = 0;
            p_easy_getinfo(easy, CURLINFO_RESPONSE_CODE, &code);
            free_request_locked(s, rc == CURLE_OK);
            if ((int)rc != CURLE_OK) {
                s->status = -1;
                if (!s->err_len) {
                    if (s->blocked_local) set_err(s, "redirect to local address refused");
                    else { const char *m = p_easy_strerror(rc); set_err(s, m ? m : "transport error"); }
                }
            } else if (s->status == 0 && code > 0) s->status = (int32_t)code;
            s->state = SLOT_DONE; wake = 1;
            break;
        }
        pthread_mutex_unlock(&g_mu);
        if (wake) wake_pipe();
    }
}
static int load_curl(void) {
#if defined(__APPLE__)
    static const char *const paths[] = { "/usr/lib/libcurl.4.dylib", "libcurl.4.dylib" };
#else
    static const char *const paths[] = { "libcurl.so.4", "libcurl-gnutls.so.4", "libcurl.so" };
#endif
    void *lib = NULL;
    const char *last = "unknown error";
    for (size_t i = 0; i < sizeof(paths) / sizeof(paths[0]) && !lib; i++) {
        lib = dlopen(paths[i], RTLD_LAZY | RTLD_LOCAL);
        if (!lib) { const char *e = dlerror(); if (e) last = e; }
    }
    if (!lib) { snprintf(g_load_error, sizeof(g_load_error), "libcurl could not be loaded: %s", last); return 0; }
    int ok = 1;
#define LOAD(field, name) do { void *sym_ = dlsym(lib, "curl_" name); memcpy(&p_##field, &sym_, sizeof(sym_)); if (!sym_) ok = 0; } while (0)
    LOAD(global_init, "global_init"); LOAD(easy_init, "easy_init"); LOAD(easy_cleanup, "easy_cleanup");
    LOAD(easy_setopt, "easy_setopt"); LOAD(easy_getinfo, "easy_getinfo"); LOAD(easy_strerror, "easy_strerror");
    LOAD(easy_reset, "easy_reset");
    LOAD(slist_append, "slist_append"); LOAD(slist_free_all, "slist_free_all"); LOAD(multi_init, "multi_init");
    LOAD(multi_add, "multi_add_handle"); LOAD(multi_remove, "multi_remove_handle"); LOAD(multi_perform, "multi_perform");
    LOAD(multi_poll, "multi_poll"); LOAD(multi_info_read, "multi_info_read");
#undef LOAD
    { void *sym_ = dlsym(lib, "curl_multi_wakeup"); memcpy(&p_multi_wakeup, &sym_, sizeof(sym_)); }
#if defined(__APPLE__)
    { void *sym_ = dlsym(lib, "curl_global_sslset"); memcpy(&p_global_sslset, &sym_, sizeof(sym_)); }
#endif
    if (!ok) { snprintf(g_load_error, sizeof(g_load_error), "libcurl could not be loaded: missing symbols"); return 0; }
#if defined(__APPLE__)
    if (p_global_sslset) p_global_sslset(CURLSSLBACKEND_SECURETRANSPORT, NULL, NULL);
#endif
    if (p_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) {
        snprintf(g_load_error, sizeof(g_load_error), "libcurl could not be initialized"); return 0; }
    CURL *probe = p_easy_init();
    if (probe) {
#if LIBCURL_VERSION_NUM >= 0x075000
        g_prereq_ok = p_easy_setopt(probe, CURLOPT_PREREQFUNCTION, prereq_cb) == CURLE_OK;
#endif
        g_opensocket_ok = p_easy_setopt(probe, CURLOPT_OPENSOCKETFUNCTION, opensocket_cb) == CURLE_OK;
        p_easy_cleanup(probe);
    }
    CURLM *m = p_multi_init();
    if (!m) { snprintf(g_load_error, sizeof(g_load_error), "libcurl could not create a multi handle"); return 0; }
    pthread_mutex_lock(&g_mu); g_multi = m; pthread_mutex_unlock(&g_mu);
    return 1;
}
static void fail_loop(void) {
    pthread_mutex_lock(&g_mu);
    for (;;) {
        free(g_warm_pending); g_warm_pending = NULL;
        uint64_t seen = g_wake_seq;
        int wake = 0;
        for (int i = 0; i < SLOT_COUNT; i++) {
            Slot *s = &g_slots[i];
            if (s->state == SLOT_FREE) continue;
            if (atomic_load(&s->cancel)) { release_slot_locked(s); continue; }
            if (s->state != SLOT_DONE) {
                free_request_locked(s, 0); s->status = -1; set_err(s, g_load_error); s->state = SLOT_DONE; wake = 1;
            }
        }
        pthread_mutex_unlock(&g_mu);
        if (wake) wake_pipe();
        pthread_mutex_lock(&g_mu);
        while (g_wake_seq == seen) pthread_cond_wait(&g_cond, &g_mu);
    }
}
static void *net_thread(void *arg) {
    (void)arg;
    /* Faults stay open: blocked ones would hang the thread, and the packed program unpacks its code on them. */
    sigset_t all; sigfillset(&all); sigdelset(&all, SIGSEGV); sigdelset(&all, SIGBUS); pthread_sigmask(SIG_SETMASK, &all, NULL);
    if (!load_curl()) fail_loop();
    for (;;) {
        scan_slots(); maybe_start_warm();
        int running = 0; CURLMcode mc;
        do { mc = p_multi_perform(g_multi, &running); } while (mc == CURLM_CALL_MULTI_PERFORM);
        drain_info(); scan_slots(); maybe_start_warm();
        if (mc != CURLM_OK) { struct timespec ts = { .tv_nsec = 10000000L }; nanosleep(&ts, NULL); }
        int numfds = 0; p_multi_poll(g_multi, NULL, 0, 1000, &numfds);
    }
}
static int ensure_thread(void) {
    pthread_mutex_lock(&g_mu);
    if (g_thread_started) { pthread_mutex_unlock(&g_mu); return 1; }
    int fds[2];
    if (pipe(fds) != 0) { pthread_mutex_unlock(&g_mu); return 0; }
    for (int i = 0; i < 2; i++) {
        int fl = fcntl(fds[i], F_GETFL, 0); if (fl >= 0) fcntl(fds[i], F_SETFL, fl | O_NONBLOCK);
        int fdfl = fcntl(fds[i], F_GETFD, 0); if (fdfl >= 0) fcntl(fds[i], F_SETFD, fdfl | FD_CLOEXEC);
    }
    atomic_store(&g_wake_rfd, fds[0]); atomic_store(&g_wake_wfd, fds[1]);
    pthread_t tid;
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr, 128 * 1024);
#ifdef __APPLE__
    pthread_attr_set_qos_class_np(&attr, QOS_CLASS_USER_INTERACTIVE, 0);
#endif
    int trc = pthread_create(&tid, &attr, net_thread, NULL);
    pthread_attr_destroy(&attr);
    if (trc != 0) {
        close(fds[0]); close(fds[1]);
        atomic_store(&g_wake_rfd, -1); atomic_store(&g_wake_wfd, -1);
        pthread_mutex_unlock(&g_mu); return 0;
    }
    pthread_detach(tid); g_thread_started = 1;
    pthread_mutex_unlock(&g_mu);
    return 1;
}

void sys_net_warm(const uint8_t *u, size_t n) {
    if (!u || n == 0 || n == (size_t)-1) return;
    char *url = (char *)malloc(n + 1);
    if (!url) return;
    memcpy(url, u, n); url[n] = '\0';
    if (!ensure_thread()) { free(url); return; }
    pthread_mutex_lock(&g_mu);
    free(g_warm_pending); g_warm_pending = url; wake_locked();
    pthread_mutex_unlock(&g_mu);
}
int32_t sys_net_open(const uint8_t *u, size_t un, const uint8_t *h, size_t hn, const uint8_t *b, size_t bn) {
    if ((un && !u) || (hn && !h) || (bn && !b) || un == (size_t)-1 || hn == (size_t)-1) return -1;
    char *url = (char *)malloc(un + 1), *hdr = hn ? (char *)malloc(hn + 1) : NULL;
    uint8_t *body = bn ? (uint8_t *)malloc(bn) : NULL;
    if (!url || (hn && !hdr) || (bn && !body)) { free(url); free(hdr); free(body); return -1; }
    if (!ensure_thread()) { free(url); free(hdr); free(body); return -1; }
    if (un) memcpy(url, u, un); url[un] = '\0';
    if (hn) { memcpy(hdr, h, hn); hdr[hn] = '\0'; }
    if (bn) memcpy(body, b, bn);
    pthread_mutex_lock(&g_mu);
    for (int i = 0; i < SLOT_COUNT; i++) {
        Slot *s = &g_slots[i];
        if (s->state != SLOT_FREE) continue;
        s->url = url; s->url_len = un; s->hdr = hdr; s->hdr_len = hn;
        s->body = body; s->body_len = bn; s->state = SLOT_QUEUED;
        pthread_mutex_unlock(&g_mu);
        wake_thread();
        return i;
    }
    pthread_mutex_unlock(&g_mu);
    free(url); free(hdr); free(body);
    return -1;
}
int64_t sys_net_read(int32_t h, uint8_t *buf, size_t cap) {
    if (h < 0 || h >= SLOT_COUNT || (cap && !buf)) return -1;
    Slot *s = &g_slots[h];
    pthread_mutex_lock(&g_mu);
    if (s->state == SLOT_FREE) { pthread_mutex_unlock(&g_mu); return -1; }
    size_t avail = s->wpos - s->rpos;
    if (avail > 0 && cap > 0) {
        size_t n = cap < avail ? cap : avail;
        memcpy(buf, s->buf + s->rpos, n);
        s->rpos += n;
        if (s->rpos == s->wpos) s->rpos = s->wpos = 0;
        pthread_mutex_unlock(&g_mu);
        return (int64_t)n;
    }
    int done = s->state == SLOT_DONE;
    pthread_mutex_unlock(&g_mu);
    return done ? -1 : 0;
}
int32_t sys_net_status(int32_t h) {
    if (h < 0 || h >= SLOT_COUNT) return -1;
    Slot *s = &g_slots[h];
    pthread_mutex_lock(&g_mu);
    int32_t st = s->state == SLOT_FREE ? -1 : s->status;
    pthread_mutex_unlock(&g_mu);
    return st;
}
int64_t sys_net_error(int32_t h, uint8_t *buf, size_t cap) {
    if (h < 0 || h >= SLOT_COUNT) return 0;
    Slot *s = &g_slots[h];
    pthread_mutex_lock(&g_mu);
    if (s->state == SLOT_FREE) { pthread_mutex_unlock(&g_mu); return 0; }
    size_t n = s->err_len < cap ? s->err_len : cap;
    if (n && buf) memcpy(buf, s->err, n);
    pthread_mutex_unlock(&g_mu);
    return (int64_t)n;
}
void sys_net_close(int32_t h) {
    if (h < 0 || h >= SLOT_COUNT) return;
    Slot *s = &g_slots[h];
    pthread_mutex_lock(&g_mu);
    if (s->state == SLOT_FREE) { pthread_mutex_unlock(&g_mu); return; }
    atomic_store(&s->cancel, 1);
    pthread_mutex_unlock(&g_mu);
    wake_thread();
}
int32_t sys_net_wake_fd(void) { return atomic_load(&g_wake_rfd); }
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
}
