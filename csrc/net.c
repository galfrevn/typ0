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
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <dns_sd.h>
#include <netinet/tcp.h>
#include <sys/event.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <zlib.h>
#else
#include <sys/epoll.h>
#endif

// A request is a connection whose bytes the main thread reads as HTTP/1. On macOS that is a socket of our own (the direct path);
// everywhere else, and for what the direct path leaves aside, a libcurl thread writes the response into a pipe.
#define CONN_COUNT 16
enum { C_FREE, C_DIAL, C_TLS, C_SEND, C_HEAD, C_BODY, C_DONE, C_IDLE };
typedef struct Conn {
    int state, owned, fd, dry, ended, chunked, last, digits;
    int32_t status;
    int64_t size, left;  // body bytes until the next chunk or the end, -1 until the connection closes
    size_t ipos, ilen;
    const char *err;
#ifdef __APPLE__
    int tls, keep, families, naddr, next, race[4];
    uint64_t at;
    size_t opos, olen, url_len, hdr_len, body_len;
    char *url, *hdr, *out;
    void *ssl;
    DNSServiceRef dns;
    struct Gzip { z_stream s; uint8_t raw[4096]; } *gz;
    struct sockaddr_storage addr[4];
    char host[256];
#endif
    uint8_t in[16384];
} Conn;
static Conn g_conns[CONN_COUNT];
static int g_events = -1;  // the kqueue or epoll that sys_wait polls

static int prefix_ci(const char *s, const char *p) {
    for (; *p; s++, p++) {
        unsigned char a = (unsigned char)*s;
        if (a >= 'A' && a <= 'Z') a = (unsigned char)(a - 'A' + 'a');
        if (a != (unsigned char)*p) return 0;
    }
    return 1;
}
static int valid_url(const char *u) { return prefix_ci(u, "http://") || prefix_ci(u, "https://"); }
static char *copy_of(const void *p, size_t n) {
    char *s = n < (size_t)-1 ? malloc(n + 1) : NULL;
    if (s) { if (n) memcpy(s, p, n); s[n] = '\0'; }
    return s;
}
static void keep_private(int fd, int nonblocking) {
    fcntl(fd, F_SETFD, FD_CLOEXEC);
    if (nonblocking) fcntl(fd, F_SETFL, O_NONBLOCK);
}
static int events_on(void) {
#ifdef __APPLE__
    if (g_events < 0) g_events = kqueue();
#else
    if (g_events < 0) g_events = epoll_create1(EPOLL_CLOEXEC);
#endif
    return g_events >= 0;
}
#ifdef __APPLE__
static int watch(uintptr_t id, int filter, int flags, int64_t data, Conn *c) {
    struct kevent ev;
    EV_SET(&ev, id, filter, EV_ADD | flags, 0, data, c);
    return kevent(g_events, &ev, 1, NULL, 0, NULL);
}
static void watch_read(Conn *c) { watch((uintptr_t)c->fd, EVFILT_READ, EV_CLEAR, 0, c); }
#else
static void watch_read(Conn *c) {
    struct epoll_event ev = {EPOLLIN | EPOLLET, {.ptr = c}};
    epoll_ctl(g_events, EPOLL_CTL_ADD, c->fd, &ev);
}
#endif

// ---- libcurl: every thread runs one request at a time and keeps its handle, so its connection stays open for the next one
typedef CURLcode (*FnGlobalInit)(long); typedef CURL *(*FnEasyInit)(void); typedef void (*FnEasyCleanup)(CURL *);
typedef CURLcode (*FnEasySetopt)(CURL *, CURLoption, ...); typedef void (*FnEasyReset)(CURL *);
typedef CURLcode (*FnEasyPerform)(CURL *); typedef CURLcode (*FnEasyGetinfo)(CURL *, CURLINFO, ...);
typedef const char *(*FnEasyStrerror)(CURLcode);
typedef struct curl_slist *(*FnSlistAppend)(struct curl_slist *, const char *); typedef void (*FnSlistFreeAll)(struct curl_slist *);
static FnGlobalInit p_global_init; static FnEasyInit p_easy_init; static FnEasyCleanup p_easy_cleanup;
static FnEasySetopt p_easy_setopt; static FnEasyReset p_easy_reset; static FnEasyPerform p_easy_perform;
static FnEasyGetinfo p_easy_getinfo; static FnEasyStrerror p_easy_strerror;
static FnSlistAppend p_slist_append; static FnSlistFreeAll p_slist_free_all;
typedef struct Job {
    struct Job *next;
    int fd;  // where the response goes, -1 to only open a connection
    int shown, redirected, blocked;
    size_t body_len;
    char *url, *hdr, *body;
    CURL *easy;
} Job;
static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER, g_load_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_cond = PTHREAD_COND_INITIALIZER;
static Job *g_jobs;
static int g_job_count, g_idle_threads;

static const char *load_curl(void) {
#if defined(__APPLE__)
    static const char *const paths[] = {"/usr/lib/libcurl.4.dylib", "libcurl.4.dylib"};
#else
    static const char *const paths[] = {"libcurl.so.4", "libcurl-gnutls.so.4", "libcurl.so"};
#endif
    static char error[256];
    static int state;
    if (state) return state > 0 ? NULL : error;
    state = -1;
    void *lib = NULL;
    for (size_t i = 0; i < sizeof(paths) / sizeof(paths[0]) && !lib; i++) lib = dlopen(paths[i], RTLD_LAZY | RTLD_LOCAL);
    if (!lib) { const char *e = dlerror(); snprintf(error, sizeof(error), "libcurl could not be loaded: %s", e ? e : ""); return error; }
    int ok = 1;
#define LOAD(field) do { void *sym_ = dlsym(lib, "curl_" #field); memcpy(&p_##field, &sym_, sizeof(sym_)); if (!sym_) ok = 0; } while (0)
    LOAD(global_init); LOAD(easy_init); LOAD(easy_cleanup); LOAD(easy_setopt); LOAD(easy_reset); LOAD(easy_perform);
    LOAD(easy_getinfo); LOAD(easy_strerror); LOAD(slist_append); LOAD(slist_free_all);
#undef LOAD
    snprintf(error, sizeof(error), "libcurl could not be initialized");
#if defined(__APPLE__)
    // Secure Transport asks the system which certificates to trust.
    CURLsslset (*sslset)(curl_sslbackend, const char *, const curl_ssl_backend ***) = dlsym(lib, "curl_global_sslset");
    if (sslset) sslset(CURLSSLBACKEND_SECURETRANSPORT, NULL, NULL);
#endif
    if (!ok || p_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) return error;
    state = 1;
    return NULL;
}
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
// A GET has a handle of its own that keeps no connection, so every redirect passes here: none may lead to a local address.
static curl_socket_t opensocket_cb(void *ud, curlsocktype purpose, struct curl_sockaddr *address) {
    (void)purpose;
    Job *j = ud;
    j->blocked = j->redirected && sockaddr_local(&address->addr, (socklen_t)address->addrlen);
    if (j->blocked) return CURL_SOCKET_BAD;
    curl_socket_t fd = socket(address->family, address->socktype, address->protocol);
    if (fd != CURL_SOCKET_BAD) keep_private(fd, 0);
    return fd;
}
static size_t header_cb(char *line, size_t size, size_t n, void *ud) {
    if (size * n >= 9 && prefix_ci(line, "location:")) ((Job *)ud)->redirected = 1;
    return size * n;
}
static int write_all(int fd, const char *p, size_t n) {
    while (n) {
        ssize_t w = write(fd, p, n);
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) return 0;
        p += w; n -= (size_t)w;
    }
    return 1;
}
// The response travels in chunks: a missing last chunk tells the reader that the transfer broke.
static int show_head(Job *j) {
    long code = 0;
    char head[64];
    if (j->shown++) return 1;
    p_easy_getinfo(j->easy, CURLINFO_RESPONSE_CODE, &code);
    return write_all(j->fd, head, (size_t)snprintf(head, sizeof(head), "HTTP/1.0 %ld\r\nTransfer-Encoding: chunked\r\n\r\n", code));
}
static size_t write_cb(char *p, size_t size, size_t n, void *ud) {
    Job *j = ud;
    char mark[24];
    n *= size;
    if (!n || j->fd < 0) return n;
    int len = snprintf(mark, sizeof(mark), "%zx\r\n", n);
    return show_head(j) && write_all(j->fd, mark, (size_t)len) && write_all(j->fd, p, n) && write_all(j->fd, "\r\n", 2) ? n : 0;
}
// Stops the transfer when the main thread has closed its end of the pipe.
static int progress_cb(void *ud, curl_off_t a, curl_off_t b, curl_off_t c, curl_off_t d) {
    (void)a; (void)b; (void)c; (void)d;
    struct pollfd p = {((Job *)ud)->fd, POLLOUT, 0};
    return poll(&p, 1, 0) > 0 && (p.revents & (POLLERR | POLLHUP)) != 0;
}
#define OPT(o, v) p_easy_setopt(e, CURLOPT_##o, (v))
static void run_job(Job *j, CURL **kept) {
    pthread_mutex_lock(&g_load_mu);
    const char *why = load_curl();
    pthread_mutex_unlock(&g_load_mu);
    int get = j->fd >= 0 && !j->body_len;
    CURL *e = why ? NULL : !get && *kept ? *kept : p_easy_init();
    struct curl_slist *list = NULL;
    if (!why && !e) why = "libcurl could not be initialized";
    if (e) {
        CURLcode rc = CURLE_OK;
        if (!get) { *kept = e; p_easy_reset(e); }
        j->easy = e;
        for (char *p = j->hdr, *end; (end = strchr(p, '\n')); p = end + 1) {
            *end = '\0';
            if (end > p) list = p_slist_append(list, p);
        }
        list = p_slist_append(list, "Expect:");
        OPT(URL, j->url); OPT(HTTPHEADER, list); OPT(WRITEFUNCTION, write_cb); OPT(WRITEDATA, j);
        OPT(NOSIGNAL, 1L); OPT(TCP_NODELAY, 1L); OPT(TCP_KEEPALIVE, 1L); OPT(CONNECTTIMEOUT, 15L);
        OPT(BUFFERSIZE, 8192L); OPT(UPLOAD_BUFFERSIZE, 16384L); OPT(LOW_SPEED_LIMIT, 1L); OPT(LOW_SPEED_TIME, 300L);
        OPT(HTTP_VERSION, (long)CURL_HTTP_VERSION_2TLS);
        OPT(PROTOCOLS, (long)(CURLPROTO_HTTP | CURLPROTO_HTTPS)); OPT(REDIR_PROTOCOLS, (long)(CURLPROTO_HTTP | CURLPROTO_HTTPS));
        if (get) {
            OPT(FOLLOWLOCATION, 1L); OPT(MAXREDIRS, 5L); OPT(ACCEPT_ENCODING, "gzip"); OPT(HEADERFUNCTION, header_cb); OPT(HEADERDATA, j);
            rc = OPT(FORBID_REUSE, 1L);
            if (!rc) rc = OPT(OPENSOCKETDATA, j);
            if (!rc) rc = OPT(OPENSOCKETFUNCTION, opensocket_cb);
        } else if (j->fd >= 0) {
            OPT(POST, 1L); OPT(POSTFIELDS, j->body); OPT(POSTFIELDSIZE_LARGE, (curl_off_t)j->body_len);
        } else { OPT(NOBODY, 1L); OPT(TIMEOUT, 15L); }
        if (j->fd >= 0) { OPT(NOPROGRESS, 0L); OPT(XFERINFOFUNCTION, progress_cb); OPT(XFERINFODATA, j); }
        if (!rc) rc = p_easy_perform(e);
        if (rc) why = j->blocked ? "redirect to local address refused" : p_easy_strerror(rc);
    }
    if (j->fd >= 0) {
        char line[320];
        if (!why && show_head(j)) write_all(j->fd, "0\r\n\r\n", 5);
        if (why && !j->shown) write_all(j->fd, line, (size_t)snprintf(line, sizeof(line), "HTTP/1.0 000 %s\r\n\r\n", why));
        close(j->fd);
    }
    if (list) p_slist_free_all(list);
    if (get && e) p_easy_cleanup(e);
    free(j->url); free(j->hdr); free(j->body); free(j);
}
static void *lib_thread(void *arg) {
    CURL *kept = NULL;
    sigset_t all;
    sigfillset(&all);
    // Faults stay open: blocked ones would hang the thread, and the packed program unpacks its code on them.
    sigdelset(&all, SIGSEGV); sigdelset(&all, SIGBUS);
    pthread_sigmask(SIG_SETMASK, &all, NULL);
    for (;;) {
        pthread_mutex_lock(&g_mu);
        g_idle_threads++;
        while (!g_jobs) pthread_cond_wait(&g_cond, &g_mu);
        g_idle_threads--; g_job_count--;
        Job *j = g_jobs;
        g_jobs = j->next;
        pthread_mutex_unlock(&g_mu);
        run_job(j, &kept);
    }
    return arg;
}
// Takes copies of everything. `fd` gets the response, -1 to only open a connection.
static int lib_start(int fd, const void *u, size_t un, const void *h, size_t hn, const void *b, size_t bn) {
    Job *j = calloc(1, sizeof(*j));
    if (!j) return 0;
    j->fd = fd; j->url = copy_of(u, un); j->hdr = copy_of(h, hn); j->body = copy_of(b, bn); j->body_len = bn;
    if (j->url && j->hdr && j->body && valid_url(j->url)) {
        pthread_mutex_lock(&g_mu);
        j->next = g_jobs; g_jobs = j;
        int ok = 1;
        if (++g_job_count > g_idle_threads) {
            pthread_t tid;
            pthread_attr_t attr;
            pthread_attr_init(&attr);
            pthread_attr_setstacksize(&attr, 128 * 1024);
            pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
            ok = pthread_create(&tid, &attr, lib_thread, NULL) == 0;
            pthread_attr_destroy(&attr);
            if (!ok) { g_jobs = j->next; g_job_count--; }
        } else pthread_cond_signal(&g_cond);
        pthread_mutex_unlock(&g_mu);
        if (ok) return 1;
    }
    free(j->url); free(j->hdr); free(j->body); free(j);
    return 0;
}

// ---- the direct path: HTTP/1.1 on the main thread over a socket, mDNSResponder and the system LibreSSL. CoreFoundation, which
// libcurl and getaddrinfo load, costs 8 MB. Proxies, redirects and hosts this path cannot reach or verify are for libcurl.
#ifdef __APPLE__
#define ROOTS "/System/Library/Keychains/SystemRootCertificates.keychain"
#define DIAL_MS 250
#define CONNECT_MS 15000
#define SILENCE_MS 300000
#define KEEP_MS 118000
static int g_direct = -1;
static int (*p_inflate)(z_stream *, int);
static int (*p_inflate_end)(z_stream *);
static void hang_up(Conn *c);
static void drop(Conn *c);
static void fail(Conn *c, const char *msg);

static const char SSL_NAMES[] = "SSL_CTX_new\0TLS_client_method\0SSL_CTX_ctrl\0SSL_CTX_set_verify\0SSL_CTX_set_cert_verify_callback\0"
    "SSL_new\0SSL_free\0SSL_ctrl\0SSL_set1_host\0SSL_set_fd\0SSL_connect\0SSL_read\0SSL_write\0SSL_get_error\0ERR_clear_error\0"
    "d2i_X509\0X509_free\0X509_get_subject_name\0X509_get_issuer_name\0X509_NAME_cmp\0X509_STORE_add_cert\0"
    "X509_STORE_CTX_get0_store\0X509_STORE_CTX_get0_untrusted\0X509_verify_cert\0sk_num\0sk_value";
enum { CTX_NEW, METHOD, CTX_CTRL, SET_VERIFY, SET_CALLBACK, NEW, FREE, CTRL, SET_HOST, SET_FD, CONNECT, READ, WRITE, GET_ERROR, CLEAR_ERROR,
    D2I, X_FREE, SUBJECT, ISSUER, NAME_CMP, ADD_CERT, GET_STORE, GET_CHAIN, VERIFY, SK_NUM, SK_VALUE, SSL_COUNT };
static void *g_ssl[SSL_COUNT];
#define PTR(name, ...) ((void *(*)(__VA_ARGS__))g_ssl[name])
#define INT(name, ...) ((int (*)(__VA_ARGS__))g_ssl[name])

// Trusts the system roots that signed a certificate of the server's chain; LibreSSL checks signatures, dates and host name.
static int verify_chain(void *ctx, void *arg) {
    (void)arg;
    struct stat st;
    int fd = open(ROOTS, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    const uint8_t *p = fstat(fd, &st) ? MAP_FAILED : mmap(NULL, (size_t)st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (p == MAP_FAILED) return 0;
    void *store = PTR(GET_STORE, void *)(ctx), *chain = PTR(GET_CHAIN, void *)(ctx);
    size_t n = (size_t)st.st_size;
    for (size_t i = 0; i + 8 < n; i++) {  // the file holds each certificate as plain DER
        size_t len = ((size_t)p[i + 2] << 8 | p[i + 3]) + 4;
        if (p[i] != 0x30 || p[i + 1] != 0x82 || p[i + 4] != 0x30 || p[i + 5] != 0x82 || len > n - i) continue;
        const uint8_t *q = p + i;
        void *x = PTR(D2I, void *, const uint8_t **, long)(NULL, &q, (long)len);
        if (!x) continue;
        for (int k = INT(SK_NUM, void *)(chain); k-- > 0;) {
            void *issuer = PTR(ISSUER, void *)(PTR(SK_VALUE, void *, int)(chain, k));
            if (!INT(NAME_CMP, void *, void *)(PTR(SUBJECT, void *)(x), issuer)) { INT(ADD_CERT, void *, void *)(store, x); break; }
        }
        PTR(X_FREE, void *)(x);
        i += len - 1;
    }
    munmap((void *)p, n);
    int ok = INT(VERIFY, void *)(ctx);
    PTR(CLEAR_ERROR, void)();
    return ok;
}
static void *tls_context(void) {
    static void *ctx;
    if (ctx) return ctx;
    void *lib = dlopen("/usr/lib/libssl.48.dylib", RTLD_LAZY | RTLD_LOCAL);
    if (!lib) return NULL;
    const char *name = SSL_NAMES;
    for (int i = 0; i < SSL_COUNT; i++, name += strlen(name) + 1) if (!(g_ssl[i] = dlsym(lib, name))) return NULL;
    void *c = PTR(CTX_NEW, void *)(PTR(METHOD, void)());
    if (!c) return NULL;
    INT(CTX_CTRL, void *, int, long, void *)(c, 123, 0x303, NULL);  // TLS 1.2 or newer
    INT(CTX_CTRL, void *, int, long, void *)(c, 33, 3, NULL);  // partial writes, from a buffer that may move
    PTR(SET_VERIFY, void *, int, void *)(c, 1, NULL);
    PTR(SET_CALLBACK, void *, int (*)(void *, void *), void *)(c, verify_chain, NULL);
    return ctx = c;
}
static int unzip_start(Conn *c) {
    void *lib = dlopen("/usr/lib/libz.1.dylib", RTLD_LAZY | RTLD_LOCAL);
    int (*init)(z_stream *, int, const char *, int) = lib ? dlsym(lib, "inflateInit2_") : NULL;
    if (!init) return 0;
    p_inflate = dlsym(lib, "inflate"); p_inflate_end = dlsym(lib, "inflateEnd");
    struct Gzip *gz = calloc(1, sizeof(*gz));
    if (!gz || init(&gz->s, 47, ZLIB_VERSION, sizeof(gz->s))) { free(gz); return 0; }
    c->gz = gz;
    return 1;
}
static int lib_conn(Conn *c, const void *u, size_t un, const void *h, size_t hn, const void *b, size_t bn);
static void to_lib(Conn *c) {
    hang_up(c);
    char *body = c->out ? c->out + c->olen - c->body_len : NULL;
    if (!c->owned) { lib_start(-1, c->url, c->url_len, NULL, 0, NULL, 0); drop(c); }
    else if (!lib_conn(c, c->url, c->url_len, c->hdr, c->hdr_len, body, body ? c->body_len : 0)) fail(c, "could not open connection");
}
static void give_up(Conn *c) { g_direct = 0; to_lib(c); }
#endif

// ---- reading a response
static void hang_up(Conn *c) {
#ifdef __APPLE__
    if (c->ssl) PTR(FREE, void *)(c->ssl);
    if (c->dns) DNSServiceRefDeallocate(c->dns);
    for (int i = 0; i < c->next; i++) if (c->race[i] >= 0) close(c->race[i]);
    c->ssl = NULL; c->dns = NULL; c->next = c->naddr = c->keep = 0;
#endif
    if (c->fd >= 0) close(c->fd);
    c->fd = -1;
}
static void forget_request(Conn *c) {
#ifdef __APPLE__
    if (c->gz) p_inflate_end(&c->gz->s);
    free(c->gz); free(c->url); free(c->hdr); free(c->out);
    c->gz = NULL; c->url = c->hdr = c->out = NULL;
#endif
    c->owned = 0; c->status = 0; c->err = "";
    c->ipos = c->ilen = 0; c->chunked = c->last = c->digits = 0; c->size = 0; c->left = -1;
}
static void drop(Conn *c) {
    if (c->state == C_FREE) return;
    hang_up(c); forget_request(c); c->state = C_FREE;
}
static void fail(Conn *c, const char *msg) { hang_up(c); c->err = msg; c->status = -1; c->state = C_DONE; }
// Bytes moved, 0 would block, -1 closed or failed
static ssize_t io(Conn *c, int out, void *p, size_t n) {
    ssize_t r;
#ifdef __APPLE__
    if (c->ssl) {
        r = INT(out ? WRITE : READ, void *, void *, int)(c->ssl, p, n > 1 << 30 ? 1 << 30 : (int)n);
        if (r > 0) return r;
        int e = INT(GET_ERROR, void *, int)(c->ssl, (int)r);
        PTR(CLEAR_ERROR, void)();
        return e == 2 || e == 3 ? 0 : -1;
    }
#endif
    do { r = out ? write(c->fd, p, n) : read(c->fd, p, n); } while (r < 0 && errno == EINTR);
    return r > 0 ? r : r < 0 && errno == EAGAIN ? 0 : -1;
}
static ssize_t fill(Conn *c) {
    if (c->dry) return 0;
    size_t room = sizeof(c->in) - 1 - c->ilen;
    ssize_t n = io(c, 0, c->in + c->ilen, room);
    if (n > 0) c->ilen += (size_t)n;
#ifdef __APPLE__
    if (n > 0) c->at = sys_now_ms();
    if (c->ssl) return n;
#endif
    if (n >= 0 && (size_t)n < room && !c->ended) c->dry = 1;  // empty now; the kernel tells when it is not
    return n;
}
static int parse_status_line(const char *b, size_t len) {
    size_t i = 5; int code = 0, digits = 0;
    while (i < len && b[i] != ' ') i++;
    while (i < len && b[i] == ' ') i++;
    while (i < len && b[i] >= '0' && b[i] <= '9' && digits < 3) code = code * 10 + (b[i++] - '0'), digits++;
    return digits ? code : 0;
}
// The value of a header field when it starts with `want`
static char *field(char *head, const char *name, const char *want) {
    char *v = strcasestr(head, name);
    if (!v) return NULL;
    v += strlen(name);
    v += strspn(v, " \t");
    return prefix_ci(v, want) ? v : NULL;
}
static void read_head(Conn *c) {
    while (c->state == C_HEAD) {
        char *head = (char *)c->in, *end;
        c->in[c->ilen] = '\0';
        if (!(end = strstr(head, "\r\n\r\n"))) {
            ssize_t n = c->ilen < sizeof(c->in) - 1 ? fill(c) : -1;
#ifdef __APPLE__
            if (c->ilen == sizeof(c->in) - 1 && c->url && !c->body_len) { to_lib(c); return; }  // more headers than fit here
#endif
            if (n < 0) fail(c, "connection closed before the response");
            if (n <= 0) return;
            continue;
        }
        c->ipos = (size_t)(end + 4 - head);
        int code = prefix_ci(head, "http/1.") ? parse_status_line(head, strlen(head)) : 0;
        if (!code) { *end = '\0'; fail(c, prefix_ci(head, "http/1.0 000 ") ? head + 13 : "not an HTTP response"); return; }
        if (code < 200) {
            c->ilen -= c->ipos;
            memmove(c->in, c->in + c->ipos, c->ilen);
            continue;
        }
        end[2] = '\0';
        if (field(head, "\r\ntransfer-encoding:", "chunked")) { c->chunked = 1; c->left = 0; }
#ifdef __APPLE__
        char *v = field(head, "\r\ncontent-length:", "");
        if (v && !c->chunked) c->left = strtoll(v, NULL, 10);
        if (code == 204 || code == 304) c->left = c->chunked = 0;
        if (c->left < 0 || head[7] == '0' || field(head, "\r\nconnection:", "close")) c->keep = 0;
        if (code < 400 && code >= 300 && c->url && !c->body_len && field(head, "\r\nlocation:", "")) { to_lib(c); return; }
        if (field(head, "\r\ncontent-encoding:", "gzip") && !unzip_start(c)) { fail(c, "cannot read a compressed response"); return; }
#endif
        c->status = code; c->state = C_BODY;
    }
}
// The body without its framing: >0 bytes, 0 nothing yet, -1 finished
static int64_t read_body(Conn *c, uint8_t *buf, size_t cap) {
    size_t got = 0;
    while (c->state == C_BODY && got < cap) {
        if (!c->left && !c->chunked) { c->state = C_DONE; break; }
        if (c->ipos == c->ilen) {
            if (got) break;
            c->ipos = c->ilen = 0;
            ssize_t n = fill(c);
            if (!n) return 0;
            if (n < 0 && c->left < 0) c->state = C_DONE;
            else if (n < 0) fail(c, "connection closed before the response finished");
            continue;
        }
        if (c->chunked && !c->left) {  // a size line, the blank line after the data, or trailers
            uint8_t ch = c->in[c->ipos++], hex = ch <= '9' ? ch - '0' : (ch | 32) - 'a' + 10;
            if (ch == '\n') {
                if (c->last && !c->digits) c->state = C_DONE;
                else if (!c->last && c->digits) { c->left = c->size; c->last = !c->size; }
                c->digits = 0; c->size = 0;
            } else if (ch != '\r') {
                if (hex > 15 && !c->last && !c->digits) fail(c, "bad chunk in the response");
                else if (hex > 15 || c->digits > 12) c->digits = 99;  // an extension after the size
                else if (c->digits < 99) { c->size = c->size << 4 | hex; c->digits++; }
            }
            continue;
        }
        size_t n = c->ilen - c->ipos;
        if (n > cap - got) n = cap - got;
        if (c->left > 0 && (int64_t)n > c->left) n = (size_t)c->left;
        memcpy(buf + got, c->in + c->ipos, n);
        c->ipos += n; got += n;
        if (c->left > 0) c->left -= (int64_t)n;
    }
    return got ? (int64_t)got : c->state == C_BODY ? 0 : -1;
}

#ifdef __APPLE__
static void arm(Conn *c, int ms) { watch((uintptr_t)(c - g_conns), EVFILT_TIMER, EV_ONESHOT, ms, c); }
static void drive(Conn *c) {
    if (c->state == C_TLS) {
        int r = INT(CONNECT, void *)(c->ssl);
        if (r != 1) {
            int e = INT(GET_ERROR, void *, int)(c->ssl, r);
            if (e != 2 && e != 3) give_up(c);
            return;
        }
        c->state = C_SEND;
    }
    if (c->state != C_SEND) return;
    c->at = sys_now_ms();
    if (!c->owned) { forget_request(c); c->state = C_IDLE; return; }
    while (c->opos < c->olen) {
        ssize_t n = io(c, 1, c->out + c->opos, c->olen - c->opos);
        if (n <= 0) {
            ssize_t got = fill(c);
            if (!n && !got) { watch((uintptr_t)c->fd, EVFILT_WRITE, EV_ONESHOT, 0, c); return; }
            c->keep = 0;  // an answer before the end of the request, or no answer to expect
            break;
        }
        c->opos += (size_t)n;
    }
    free(c->out); c->out = NULL; c->state = C_HEAD;
}
static void host_name(Conn *c, char *out) { size_t n = strcspn(c->host, ":"); memcpy(out, c->host, n); out[n] = '\0'; }
// Starts connecting to the next address. Earlier attempts go on: the first to answer wins.
static void dial(Conn *c) {
    while (c->next < c->naddr) {
        struct sockaddr *a = (struct sockaddr *)&c->addr[c->next];
        int fd = socket(a->sa_family, SOCK_STREAM, 0), on = 1;
        c->race[c->next++] = fd;
        if (fd < 0) continue;
        keep_private(fd, 1);
        setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof(on));
        setsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &on, sizeof(on));
        setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &on, sizeof(on));
        if (connect(fd, a, a->sa_len) == 0 || errno == EINPROGRESS) { watch((uintptr_t)fd, EVFILT_WRITE, EV_ONESHOT, 0, c); return; }
        close(fd); c->race[c->next - 1] = -1;
    }
    for (int i = 0; i < c->next; i++) if (c->race[i] >= 0) return;
    if (!c->dns || c->families == 3) give_up(c);
}
static void dialed(Conn *c, int fd) {
    int err = 0, i = 0;
    socklen_t n = sizeof(err);
    while (i < c->next && c->race[i] != fd) i++;
    if (i == c->next) return;
    c->race[i] = -1;
    if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &err, &n) || err) { close(fd); dial(c); return; }
    hang_up(c);
    c->fd = fd; c->keep = 1; c->dry = c->ended = 0; c->state = C_SEND;
    if (c->tls) {
        char name[256];
        void *ctx = tls_context();
        c->ssl = ctx ? PTR(NEW, void *)(ctx) : NULL;
        if (!c->ssl) { give_up(c); return; }
        host_name(c, name);
        INT(CTRL, void *, int, long, void *)(c->ssl, 55, 0, name);  // server name indication
        INT(SET_HOST, void *, const char *)(c->ssl, name);
        INT(SET_FD, void *, int)(c->ssl, fd);
        c->state = C_TLS;
    }
    watch_read(c);
    drive(c);
}
static void add_address(Conn *c, const struct sockaddr *a) {
    if (c->naddr == 4) return;
    const char *port = strrchr(c->host, ':');
    struct sockaddr_in *to = (struct sockaddr_in *)&c->addr[c->naddr++];
    memcpy(to, a, a->sa_len);
    to->sin_port = htons((uint16_t)(port ? strtoll(port + 1, NULL, 10) : c->tls ? 443 : 80));  // at the same place in IPv6
}
static void on_address(DNSServiceRef ref, DNSServiceFlags flags, uint32_t itf, DNSServiceErrorType err, const char *host,
                       const struct sockaddr *a, uint32_t ttl, void *ud) {
    (void)ref; (void)flags; (void)itf; (void)host; (void)ttl;
    Conn *c = ud;
    if (a) c->families |= a->sa_family == AF_INET ? 1 : 2;
    if (a && !err) add_address(c, a);
}
static void look_up(Conn *c) {
    char name[256];
    struct sockaddr_in a = {.sin_len = sizeof(a), .sin_family = AF_INET};
    host_name(c, name);
    c->at = sys_now_ms();
    arm(c, DIAL_MS);
    if (inet_pton(AF_INET, name, &a.sin_addr) == 1) { add_address(c, (struct sockaddr *)&a); dial(c); return; }
    if (DNSServiceGetAddrInfo(&c->dns, kDNSServiceFlagsReturnIntermediates, 0, 0, name, on_address, c)) { c->dns = NULL; give_up(c); return; }
    int fd = DNSServiceRefSockFD(c->dns);
    keep_private(fd, 0);
    watch((uintptr_t)fd, EVFILT_READ, 0, 0, c);
}
static void tick(Conn *c) {
    if (c->state == C_FREE || c->state >= C_DONE || (c->state >= C_HEAD && !c->url)) return;
    uint64_t quiet = sys_now_ms() - c->at;
    if (c->state <= C_TLS && quiet >= CONNECT_MS) { give_up(c); return; }
    if (quiet >= SILENCE_MS) { fail(c, "no data for five minutes"); return; }
    arm(c, c->state == C_DIAL ? DIAL_MS : CONNECT_MS);
    if (c->state == C_DIAL && c->next) dial(c);
}
// A free connection to the URL's host, or a new one. NULL when the request is for libcurl.
static Conn *connection(const char *url, size_t len) {
    if (g_direct < 0) {
        static const char *const proxies[] = {"http_proxy", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"};
        g_direct = 1;
        for (int i = 0; i < 5; i++) if (getenv(proxies[i])) g_direct = 0;
    }
    int tls = prefix_ci(url, "https://");
    const char *from = url + (tls ? 8 : 7);
    if (!g_direct || !valid_url(url)) return NULL;
    size_t n = strcspn(from, "/?#");
    char host[256];
    if (!n || n >= sizeof(host) || *from == '[' || memchr(from, '@', n)) return NULL;
    while (len) if (url[--len] <= ' ' || url[len] == 0x7f) return NULL;
    for (size_t i = 0; i < n; i++) host[i] = (char)(from[i] >= 'A' && from[i] <= 'Z' ? from[i] + 32 : from[i]);
    host[n] = '\0';
    Conn *spare = NULL;
    for (Conn *c = g_conns; c < g_conns + CONN_COUNT; c++) {
        if (c->state == C_IDLE) {
            c->dry = 0;
            if (sys_now_ms() - c->at > KEEP_MS || fill(c)) drop(c);
        }
        if (c->state != C_FREE && !c->owned && c->tls == tls && !strcmp(c->host, host)) return c;
        if (c->state == C_FREE ? !spare || spare->state != C_FREE : c->state == C_IDLE && !spare) spare = c;
    }
    if (!spare) return NULL;
    drop(spare);
    forget_request(spare);
    spare->fd = -1; spare->tls = tls; spare->state = C_DIAL; spare->families = 0;
    memcpy(spare->host, host, n + 1);
    return spare;
}
static int send_direct(Conn *c, char *url, size_t un, char *hdr, size_t hn, const uint8_t *b, size_t bn) {
    size_t cap = un + 2 * hn + sizeof(c->host) + 128;
    char *head = malloc(cap);
    if (!head) return 0;
    int fresh = c->state == C_DIAL && !c->url;
    const char *path = url + (c->tls ? 8 : 7) + strlen(c->host);
    size_t n = (size_t)snprintf(head, cap, "%s %s%.*s HTTP/1.1\r\nHost: %s\r\n", bn ? "POST" : "GET", *path == '/' ? "" : "/", (int)strcspn(path, "#"), path, c->host);
    for (size_t i = 0; i < hn; i++) { if (hdr[i] == '\n') head[n++] = '\r'; head[n++] = hdr[i]; }
    n += (size_t)snprintf(head + n, cap - n, bn ? "Content-Length: %zu\r\n\r\n" : "Accept-Encoding: gzip\r\n\r\n", bn);
    forget_request(c);
    c->url = url; c->url_len = un; c->hdr = hdr; c->hdr_len = hn; c->body_len = bn; c->owned = 1;
    // On an open connection the body goes out from the caller's buffer; only what the socket does not take is copied.
    struct { const uint8_t *p; size_t n; } part[2] = {{(uint8_t *)head, n}, {b, bn}};
    if (c->state == C_IDLE) {
        c->state = C_SEND;
        arm(c, CONNECT_MS);
        for (int k = 0; k < 2; k++) while (part[k].n) {
            ssize_t w = io(c, 1, (void *)part[k].p, part[k].n);
            if (w <= 0) goto rest;
            part[k].p += w; part[k].n -= (size_t)w;
        }
    }
rest:
    c->opos = 0; c->olen = part[0].n + part[1].n;
    c->out = malloc(c->olen + 1);
    if (c->out) {
        memcpy(c->out, part[0].p, part[0].n);
        if (part[1].n) memcpy(c->out + part[0].n, part[1].p, part[1].n);
        if (fresh) look_up(c); else drive(c);
    } else fail(c, "out of memory");
    free(head);
    return 1;
}
static int64_t unzip(Conn *c, uint8_t *buf, size_t cap) {
    z_stream *z = &c->gz->s;
    z->next_out = buf; z->avail_out = (uInt)cap;
    for (;;) {
        int64_t n = 1;
        if (!z->avail_in && (n = read_body(c, c->gz->raw, sizeof(c->gz->raw))) > 0) { z->next_in = c->gz->raw; z->avail_in = (uInt)n; }
        int r = p_inflate(z, Z_NO_FLUSH);
        if (r == Z_STREAM_END) z->avail_in = 0;
        else if (r != Z_OK && r != Z_BUF_ERROR) { fail(c, "bad gzip data in the response"); return -1; }
        if (z->avail_out < cap) return (int64_t)(cap - z->avail_out);
        if (n <= 0) return n;
    }
}
#endif

// ---- the C surface
static int lib_conn(Conn *c, const void *u, size_t un, const void *h, size_t hn, const void *b, size_t bn) {
    int p[2];
    if (pipe(p)) return 0;
    keep_private(p[0], 1); keep_private(p[1], 0);
    if (!lib_start(p[1], u, un, h, hn, b, bn)) { close(p[0]); close(p[1]); return 0; }
    drop(c); forget_request(c);
    c->owned = 1; c->fd = p[0]; c->dry = c->ended = 0; c->state = C_HEAD;
    watch_read(c);
    return 1;
}
void sys_net_warm(const uint8_t *u, size_t n) {
#ifdef __APPLE__
    char *url = events_on() ? copy_of(u, n) : NULL;
    Conn *c = url ? connection(url, n) : NULL;
    if (c && c->state == C_DIAL && !c->url) { c->url = url; c->url_len = n; look_up(c); return; }
    free(url);
    if (c) return;
#endif
    lib_start(-1, u, n, NULL, 0, NULL, 0);
}
int32_t sys_net_open(const uint8_t *u, size_t un, const uint8_t *h, size_t hn, const uint8_t *b, size_t bn) {
    if (!events_on()) return -1;
    Conn *c = g_conns;
#ifdef __APPLE__
    char *url = copy_of(u, un), *hdr = copy_of(h, hn);
    Conn *d = url && hdr ? connection(url, un) : NULL;
    if (d && send_direct(d, url, un, hdr, hn, b, bn)) return (int32_t)(d - g_conns);
    free(url); free(hdr);
#endif
    while (c->state != C_FREE) if (++c == g_conns + CONN_COUNT) return -1;
    return lib_conn(c, u, un, h, hn, b, bn) ? (int32_t)(c - g_conns) : -1;
}
static Conn *conn_of(int32_t h) { return h >= 0 && h < CONN_COUNT && g_conns[h].owned ? &g_conns[h] : NULL; }
int64_t sys_net_read(int32_t h, uint8_t *buf, size_t cap) {
    Conn *c = conn_of(h);
    if (!c) return -1;
    read_head(c);
    if (c->state < C_BODY || !cap) return 0;
#ifdef __APPLE__
    if (c->gz) return unzip(c, buf, cap);
#endif
    return read_body(c, buf, cap);
}
int32_t sys_net_status(int32_t h) {
    Conn *c = conn_of(h);
    if (!c) return -1;
    read_head(c);
    return c->status;
}
int64_t sys_net_error(int32_t h, uint8_t *buf, size_t cap) {
    Conn *c = conn_of(h);
    size_t n = c ? strlen(c->err) : 0;
    if (n > cap) n = cap;
    if (n) memcpy(buf, c->err, n);
    return (int64_t)n;
}
void sys_net_close(int32_t h) {
    Conn *c = conn_of(h);
    if (!c) return;
#ifdef __APPLE__
    if (c->state == C_DONE && c->keep) { forget_request(c); c->state = C_IDLE; return; }
#endif
    drop(c);
}
int32_t sys_net_wake_fd(void) { return g_events; }
#ifdef __APPLE__
static struct kevent g_ready[16];
static int g_ready_count;
int32_t sys_net_poll(struct pollfd *p, int32_t ms) {
    static int joined[3];
    struct timespec t = {ms / 1000, ms % 1000 * 1000000L};
    if (g_events < 0) return -2;
    for (int i = 0; i < 3; i += 2) {
        if (p[i].fd >= 0 && !joined[i]) joined[i] = watch((uintptr_t)p[i].fd, EVFILT_READ, EV_CLEAR, 0, NULL) < 0 ? -1 : 1;
        if (joined[i] < 0) return -2;
    }
    g_ready_count = kevent(g_events, NULL, 0, g_ready, 16, ms < 0 ? NULL : &t);
    for (int i = 0; i < g_ready_count; i++) {
        struct pollfd *f = g_ready[i].udata ? &p[1] : (int)g_ready[i].ident == p[0].fd ? &p[0] : &p[2];
        f->revents = g_ready[i].flags & EV_EOF ? POLLIN | POLLHUP : POLLIN;
    }
    return g_ready_count;
}
void sys_net_wake_drain(void) {
    struct timespec now = {0};
    if (g_ready_count <= 0) g_ready_count = kevent(g_events, NULL, 0, g_ready, 16, &now);
    for (int i = 0; i < g_ready_count; i++) {
        struct kevent *e = &g_ready[i];
        Conn *c = e->udata;
        int fd = (int)e->ident;
        if (!c) continue;
        if (e->filter == EVFILT_TIMER) tick(c);
        else if (c->dns && fd == DNSServiceRefSockFD(c->dns)) {
            if (DNSServiceProcessResult(c->dns)) give_up(c);
            else if (c->state == C_DIAL && (c->naddr > c->next ? !c->next : c->families == 3)) dial(c);
        }
        else if (c->state == C_DIAL) dialed(c, fd);
        else if (fd == c->fd) {
            c->dry = 0; c->ended = (e->flags & EV_EOF) != 0;
            if (c->state != C_IDLE) drive(c); else if (fill(c)) drop(c);
        }
    }
    g_ready_count = 0;
}
#else
int32_t sys_net_poll(struct pollfd *p, int32_t ms) { (void)p; (void)ms; return -2; }
void sys_net_wake_drain(void) {
    struct epoll_event ev[16];
    int n = epoll_wait(g_events, ev, 16, 0);
    while (n-- > 0) {
        Conn *c = ev[n].data.ptr;
        c->dry = 0; c->ended = (ev[n].events & EPOLLHUP) != 0;
    }
}
#endif
