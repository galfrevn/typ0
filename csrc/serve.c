#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif
#include "sys.h"

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

// A small HTTP/1.1 + SSE server for `typ0 serve`. One thread owns every
// socket; Blood pulls parsed requests and queues replies or broadcasts events.

#define MAX_CONNS 64
#define MAX_HEAD 32768
#define MAX_BODY (8u * 1024u * 1024u)
#define MAX_RESPONSE (32u * 1024u * 1024u)
#define MAX_SSE_PENDING (2u * 1024u * 1024u)

enum { CS_FREE, CS_READING, CS_READY, CS_WRITING, CS_SSE };

typedef struct Conn {
    int state, fd;
    uint8_t *in;
    size_t in_len, in_cap;
    size_t head_end, body_off, body_len;
    char method[16];
    char *path;
    size_t path_len;
    char host[256], origin[512], auth[512], ctype[128];
    uint8_t *out;
    size_t out_len, out_off, out_cap;
    int close_after, dead;
    uint64_t last_ms;
} Conn;

static Conn g_conns[MAX_CONNS];
static int g_listen = -1;
static int g_swake[2] = {-1, -1};
static int g_run;
static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER;

static void wake_blood(void) { sys_wake(SYS_EV_SERVE); }

static uint64_t now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

static void nonblock(int fd) {
    (void)fcntl(fd, F_SETFL, fcntl(fd, F_GETFL, 0) | O_NONBLOCK);
    (void)fcntl(fd, F_SETFD, FD_CLOEXEC);
}

static void wake_thread(void) {
    if (g_swake[1] >= 0) {
        char b = 1;
        ssize_t n = write(g_swake[1], &b, 1);
        (void)n;
    }
}

static int grow(uint8_t **buf, size_t *cap, size_t need) {
    if (need <= *cap) return 1;
    size_t next = *cap ? *cap : 4096;
    while (next < need) next *= 2;
    if (next > MAX_BODY + MAX_HEAD) next = MAX_BODY + MAX_HEAD;
    if (next < need) return 0;
    uint8_t *p = realloc(*buf, next);
    if (!p) return 0;
    *buf = p;
    *cap = next;
    return 1;
}

static int out_add(Conn *c, const void *data, size_t len) {
    if (len == 0) return 1;
    if (c->out_off == c->out_len) c->out_off = c->out_len = 0;
    size_t limit = c->state == CS_SSE ? MAX_SSE_PENDING : MAX_RESPONSE;
    if (c->out_len + len > limit) return 0;
    if (!grow(&c->out, &c->out_cap, c->out_len + len)) return 0;
    memcpy(c->out + c->out_len, data, len);
    c->out_len += len;
    return 1;
}

static int out_str(Conn *c, const char *s) { return out_add(c, s, strlen(s)); }

static const char *reason_of(int status) {
    switch (status) {
        case 200: return "OK";
        case 201: return "Created";
        case 202: return "Accepted";
        case 204: return "No Content";
        case 400: return "Bad Request";
        case 401: return "Unauthorized";
        case 403: return "Forbidden";
        case 404: return "Not Found";
        case 405: return "Method Not Allowed";
        case 409: return "Conflict";
        case 413: return "Payload Too Large";
        case 414: return "URI Too Long";
        case 431: return "Request Header Fields Too Large";
        case 500: return "Internal Server Error";
        default: return "Error";
    }
}

// Queues a complete response and closes the connection after it.
static void queue_response(Conn *c, int status, const char *ctype, const uint8_t *body, size_t len) {
    char head[1024];
    int n = snprintf(head, sizeof head,
        "HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %zu\r\n"
        "Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n"
        "Referrer-Policy: no-referrer\r\nX-Frame-Options: DENY\r\n"
        "Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; font-src https://robinbraemer.github.io; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'\r\n"
        "Connection: close\r\n\r\n", status, reason_of(status), ctype, len);
    if (n < 0 || (size_t)n >= sizeof head) {
        c->dead = 1;
        return;
    }
    c->out_len = c->out_off = 0;
    if (!out_add(c, head, (size_t)n) || (len && !out_add(c, body, len))) {
        c->dead = 1;
        return;
    }
    c->state = CS_WRITING;
    c->close_after = 1;
}

static void simple_error(Conn *c, int status, const char *msg) {
    char body[256];
    int n = snprintf(body, sizeof body, "{\"error\":\"%s\"}", msg);
    queue_response(c, status, "application/json; charset=utf-8", (const uint8_t *)body, n > 0 ? (size_t)n : 0);
}

static int name_eq(const char *a, size_t n, const char *b) {
    size_t m = strlen(b);
    if (n != m) return 0;
    for (size_t i = 0; i < n; i++) {
        unsigned char x = (unsigned char)a[i];
        if (x >= 'A' && x <= 'Z') x = (unsigned char)(x - 'A' + 'a');
        if (x != (unsigned char)b[i]) return 0;
    }
    return 1;
}

static void copy_field(char *dst, size_t cap, const char *src, size_t n) {
    while (n && (*src == ' ' || *src == '\t')) src++, n--;
    while (n && (src[n - 1] == ' ' || src[n - 1] == '\t' || src[n - 1] == '\r')) n--;
    if (n >= cap) n = cap - 1;
    memcpy(dst, src, n);
    dst[n] = 0;
}

static void parse_head(Conn *c) {
    c->method[0] = 0;
    c->host[0] = c->origin[0] = c->auth[0] = c->ctype[0] = 0;
    free(c->path);
    c->path = NULL;
    c->path_len = 0;
    c->body_off = c->head_end + 4;
    c->body_len = 0;
    const char *buf = (const char *)c->in;
    size_t end = c->head_end;
    // Request line.
    size_t line_end = 0;
    while (line_end < end && buf[line_end] != '\n') line_end++;
    const char *sp1 = memchr(buf, ' ', line_end);
    if (!sp1) { simple_error(c, 400, "bad request"); return; }
    size_t mlen = (size_t)(sp1 - buf);
    if (mlen >= sizeof c->method) { simple_error(c, 400, "bad request"); return; }
    memcpy(c->method, buf, mlen);
    c->method[mlen] = 0;
    const char *target = sp1 + 1;
    size_t rest = line_end > (size_t)(target - buf) ? line_end - (size_t)(target - buf) : 0;
    const char *sp2 = memchr(target, ' ', rest);
    size_t tlen = sp2 ? (size_t)(sp2 - target) : rest;
    if (tlen == 0 || tlen > 8192) { simple_error(c, 414, "path too long"); return; }
    c->path = malloc(tlen + 1);
    if (!c->path) { simple_error(c, 500, "out of memory"); return; }
    memcpy(c->path, target, tlen);
    c->path[tlen] = 0;
    c->path_len = tlen;
    // Headers.
    size_t at = line_end;
    while (at < end) {
        while (at < end && (buf[at] == '\r' || buf[at] == '\n')) at++;
        if (at >= end) break;
        size_t nl = at;
        while (nl < end && buf[nl] != '\n') nl++;
        size_t stop = nl;
        if (stop > at && buf[stop - 1] == '\r') stop--;
        const char *colon = memchr(buf + at, ':', stop - at);
        if (colon) {
            size_t klen = (size_t)(colon - (buf + at));
            const char *val = colon + 1;
            size_t vlen = stop > (size_t)(val - buf) ? stop - (size_t)(val - buf) : 0;
            if (name_eq(buf + at, klen, "host")) copy_field(c->host, sizeof c->host, val, vlen);
            else if (name_eq(buf + at, klen, "origin")) copy_field(c->origin, sizeof c->origin, val, vlen);
            else if (name_eq(buf + at, klen, "authorization")) copy_field(c->auth, sizeof c->auth, val, vlen);
            else if (name_eq(buf + at, klen, "content-type")) copy_field(c->ctype, sizeof c->ctype, val, vlen);
            else if (name_eq(buf + at, klen, "content-length")) {
                size_t n = 0;
                for (size_t i = 0; i < vlen; i++) {
                    char ch = val[i];
                    if (ch >= '0' && ch <= '9') {
                        n = n * 10 + (size_t)(ch - '0');
                        if (n > MAX_BODY) { simple_error(c, 413, "body too large"); return; }
                    } else if (ch != ' ' && ch != '\t' && ch != '\r') {
                        simple_error(c, 400, "bad content-length");
                        return;
                    }
                }
                c->body_len = n;
            }
        }
        at = nl + 1;
    }
    if (c->body_off + c->body_len > c->in_len) return;  // still reading
    c->state = CS_READY;
    wake_blood();
}

static void close_conn(Conn *c) {
    if (c->fd >= 0) close(c->fd);
    c->fd = -1;
    c->state = CS_FREE;
    c->dead = 0;
    free(c->in);
    c->in = NULL;
    c->in_len = c->in_cap = 0;
    free(c->path);
    c->path = NULL;
    c->path_len = 0;
    free(c->out);
    c->out = NULL;
    c->out_len = c->out_off = c->out_cap = 0;
}

static void read_conn(Conn *c) {
    if (!grow(&c->in, &c->in_cap, c->in_len + 4096)) { simple_error(c, 413, "request too large"); return; }
    for (;;) {
        if (c->in_len >= MAX_BODY + MAX_HEAD) { simple_error(c, 413, "body too large"); return; }
        size_t room = c->in_cap - c->in_len;
        if (room == 0) {
            if (!grow(&c->in, &c->in_cap, c->in_len + 4096)) { simple_error(c, 413, "request too large"); return; }
            room = c->in_cap - c->in_len;
        }
        ssize_t n = recv(c->fd, c->in + c->in_len, room, 0);
        if (n > 0) {
            c->in_len += (size_t)n;
            if (c->head_end == 0) {
                for (size_t i = 0; i + 3 < c->in_len; i++) {
                    if (c->in[i] == '\r' && c->in[i + 1] == '\n' && c->in[i + 2] == '\r' && c->in[i + 3] == '\n') {
                        c->head_end = i;
                        break;
                    }
                }
                if (c->head_end == 0 && c->in_len > MAX_HEAD) { simple_error(c, 431, "headers too large"); return; }
            }
            if (c->head_end > 0) {
                parse_head(c);
                if (c->state != CS_READING) return;
            }
            continue;
        }
        if (n == 0) { c->dead = 1; return; }
        if (errno == EINTR) continue;
        if (errno == EAGAIN || errno == EWOULDBLOCK) return;
        c->dead = 1;
        return;
    }
}

static void write_conn(Conn *c) {
    while (c->out_off < c->out_len) {
        ssize_t n = send(c->fd, c->out + c->out_off, c->out_len - c->out_off, 0);
        if (n > 0) {
            c->out_off += (size_t)n;
            c->last_ms = now_ms();
            continue;
        }
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) return;
        c->dead = 1;
        return;
    }
    if (c->state == CS_SSE) {
        c->out_off = c->out_len = 0;
        return;
    }
    if (c->close_after) c->dead = 1;
    else c->state = CS_READING;
}

static void accept_many(void) {
    for (;;) {
        int fd = accept(g_listen, NULL, NULL);
        if (fd < 0) {
            if (errno == EINTR) continue;
            return;
        }
        nonblock(fd);
        int slot = -1;
        for (int i = 0; i < MAX_CONNS; i++) {
            if (g_conns[i].state == CS_FREE) { slot = i; break; }
        }
        if (slot < 0) {
            const char *no = "HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
            ssize_t n = send(fd, no, strlen(no), 0);
            (void)n;
            close(fd);
            continue;
        }
        Conn *c = &g_conns[slot];
        memset(c, 0, sizeof *c);
        c->fd = fd;
        c->state = CS_READING;
        c->last_ms = now_ms();
    }
}

static void *serve_thread(void *arg) {
    (void)arg;
    for (;;) {
        if (!__atomic_load_n(&g_run, __ATOMIC_ACQUIRE)) break;
        struct pollfd pfd[MAX_CONNS + 2];
        int slot_of[MAX_CONNS + 2];
        nfds_t n = 0;
        pthread_mutex_lock(&g_mu);
        if (g_listen >= 0) {
            pfd[n].fd = g_listen;
            pfd[n].events = POLLIN;
            pfd[n].revents = 0;
            slot_of[n++] = -1;
        }
        if (g_swake[0] >= 0) {
            pfd[n].fd = g_swake[0];
            pfd[n].events = POLLIN;
            pfd[n].revents = 0;
            slot_of[n++] = -2;
        }
        for (int i = 0; i < MAX_CONNS; i++) {
            Conn *c = &g_conns[i];
            if (c->state == CS_FREE || c->fd < 0) continue;
            pfd[n].fd = c->fd;
            pfd[n].events = (short)(POLLIN | ((c->state == CS_WRITING || c->state == CS_SSE) ? POLLOUT : 0));
            pfd[n].revents = 0;
            slot_of[n++] = i;
        }
        pthread_mutex_unlock(&g_mu);

        int r = poll(pfd, n, 500);
        if (!__atomic_load_n(&g_run, __ATOMIC_ACQUIRE)) break;

        pthread_mutex_lock(&g_mu);
        if (r > 0) {
            for (nfds_t k = 0; k < n; k++) {
                if (!pfd[k].revents) continue;
                if (slot_of[k] == -2) {
                    char drain[64];
                    while (read(g_swake[0], drain, sizeof drain) > 0) {}
                } else if (slot_of[k] == -1) {
                    if (pfd[k].revents & POLLIN) accept_many();
                } else {
                    Conn *c = &g_conns[slot_of[k]];
                    if (c->state == CS_FREE || c->fd < 0) continue;
                    if ((pfd[k].revents & (POLLHUP | POLLERR)) && c->in_len == 0 && c->out_len == c->out_off) {
                        if (c->state == CS_SSE || c->state == CS_READING) { c->dead = 1; continue; }
                    }
                    if (pfd[k].revents & POLLIN) {
                        if (c->state == CS_READING) read_conn(c);
                        else if (c->state == CS_SSE) {
                            char tmp[256];
                            ssize_t got = recv(c->fd, tmp, sizeof tmp, 0);
                            if (got == 0) c->dead = 1;
                        }
                    }
                    if (!c->dead && (c->state == CS_WRITING || c->state == CS_SSE) && (pfd[k].revents & POLLOUT)) write_conn(c);
                }
            }
        }
        // Flush anything queued without POLLOUT (new replies, SSE broadcasts) and ping idle streams.
        uint64_t now = now_ms();
        for (int i = 0; i < MAX_CONNS; i++) {
            Conn *c = &g_conns[i];
            if (c->state == CS_FREE) continue;
            if (c->dead) { close_conn(c); continue; }
            if (c->state == CS_WRITING || c->state == CS_SSE) write_conn(c);
            if (c->dead) { close_conn(c); continue; }
            if (c->state == CS_SSE && c->out_off == c->out_len && now - c->last_ms > 15000) {
                if (!out_str(c, ": ping\n\n")) { close_conn(c); continue; }
                c->last_ms = now;
            }
        }
        pthread_mutex_unlock(&g_mu);
    }
    pthread_mutex_lock(&g_mu);
    for (int i = 0; i < MAX_CONNS; i++) if (g_conns[i].state != CS_FREE) close_conn(&g_conns[i]);
    if (g_listen >= 0) { close(g_listen); g_listen = -1; }
    pthread_mutex_unlock(&g_mu);
    return NULL;
}

int32_t sys_serve_start(int32_t port, const uint8_t *host, size_t host_len) {
    char where[64];
    if (host_len >= sizeof where) return -1;
    memcpy(where, host, host_len);
    where[host_len] = 0;
    if (where[0] == 0) strcpy(where, "127.0.0.1");

    if (g_swake[0] < 0) {
        if (pipe(g_swake) != 0) return -1;
        nonblock(g_swake[0]);
        nonblock(g_swake[1]);
    }
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return -1;
    int one = 1;
    (void)setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    nonblock(fd);
    struct sockaddr_in at;
    memset(&at, 0, sizeof at);
    at.sin_family = AF_INET;
    at.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, where, &at.sin_addr) != 1) {
        close(fd);
        return -1;
    }
    if (bind(fd, (struct sockaddr *)&at, sizeof at) != 0 || listen(fd, 16) != 0) {
        close(fd);
        return -1;
    }
    socklen_t size = sizeof at;
    if (getsockname(fd, (struct sockaddr *)&at, &size) != 0) {
        close(fd);
        return -1;
    }
    pthread_mutex_lock(&g_mu);
    g_listen = fd;
    __atomic_store_n(&g_run, 1, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&g_mu);
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    pthread_t th;
    int bad = pthread_create(&th, &attr, serve_thread, NULL);
    pthread_attr_destroy(&attr);
    if (bad != 0) {
        pthread_mutex_lock(&g_mu);
        close(g_listen);
        g_listen = -1;
        __atomic_store_n(&g_run, 0, __ATOMIC_RELEASE);
        pthread_mutex_unlock(&g_mu);
        return -1;
    }
    return (int32_t)ntohs(at.sin_port);
}

void sys_serve_stop(void) {
    __atomic_store_n(&g_run, 0, __ATOMIC_RELEASE);
    wake_thread();
    wake_blood();
}

static Conn *conn_of(int32_t id) {
    if (id <= 0 || id > MAX_CONNS) return NULL;
    Conn *c = &g_conns[id - 1];
    if (c->state == CS_FREE) return NULL;
    return c;
}

int32_t sys_serve_next(void) {
    pthread_mutex_lock(&g_mu);
    int32_t found = 0;
    for (int i = 0; i < MAX_CONNS; i++) {
        if (g_conns[i].state == CS_READY && !g_conns[i].dead) { found = i + 1; break; }
    }
    pthread_mutex_unlock(&g_mu);
    return found;
}

int64_t sys_serve_method(int32_t id, uint8_t *out, size_t cap) {
    pthread_mutex_lock(&g_mu);
    Conn *c = conn_of(id);
    int64_t n = -1;
    if (c && c->state == CS_READY) {
        size_t len = strlen(c->method);
        if (cap >= len) { memcpy(out, c->method, len); n = (int64_t)len; }
    }
    pthread_mutex_unlock(&g_mu);
    return n;
}

int64_t sys_serve_path(int32_t id, uint8_t *out, size_t cap) {
    pthread_mutex_lock(&g_mu);
    Conn *c = conn_of(id);
    int64_t n = -1;
    if (c && c->state == CS_READY && c->path) {
        if (cap >= c->path_len) { memcpy(out, c->path, c->path_len); n = (int64_t)c->path_len; }
    }
    pthread_mutex_unlock(&g_mu);
    return n;
}

int64_t sys_serve_header(int32_t id, const uint8_t *name, size_t name_len, uint8_t *out, size_t cap) {
    pthread_mutex_lock(&g_mu);
    Conn *c = conn_of(id);
    int64_t n = -1;
    if (c && c->state == CS_READY) {
        char key[32];
        if (name_len < sizeof key) {
            memcpy(key, name, name_len);
            key[name_len] = 0;
            const char *val = NULL;
            if (name_eq(key, name_len, "host")) val = c->host;
            else if (name_eq(key, name_len, "origin")) val = c->origin;
            else if (name_eq(key, name_len, "authorization")) val = c->auth;
            else if (name_eq(key, name_len, "content-type")) val = c->ctype;
            if (val) {
                size_t len = strlen(val);
                if (cap >= len) { memcpy(out, val, len); n = (int64_t)len; }
            }
        }
    }
    pthread_mutex_unlock(&g_mu);
    return n;
}

int64_t sys_serve_body_len(int32_t id) {
    pthread_mutex_lock(&g_mu);
    Conn *c = conn_of(id);
    int64_t n = -1;
    if (c && c->state == CS_READY) n = (int64_t)c->body_len;
    pthread_mutex_unlock(&g_mu);
    return n;
}

int64_t sys_serve_body(int32_t id, uint8_t *out, size_t cap) {
    pthread_mutex_lock(&g_mu);
    Conn *c = conn_of(id);
    int64_t n = -1;
    if (c && c->state == CS_READY && c->body_off + c->body_len <= c->in_len) {
        if (cap >= c->body_len) {
            if (c->body_len) memcpy(out, c->in + c->body_off, c->body_len);
            n = (int64_t)c->body_len;
        }
    }
    pthread_mutex_unlock(&g_mu);
    return n;
}

void sys_serve_reply(int32_t id, int32_t status, const uint8_t *ctype, size_t ctype_len, const uint8_t *body, size_t body_len) {
    char ctype_buf[128];
    if (ctype_len >= sizeof ctype_buf) ctype_len = sizeof ctype_buf - 1;
    memcpy(ctype_buf, ctype, ctype_len);
    ctype_buf[ctype_len] = 0;
    if (!ctype_len) strcpy(ctype_buf, "application/json; charset=utf-8");
    pthread_mutex_lock(&g_mu);
    Conn *c = conn_of(id);
    if (c && c->state == CS_READY && !c->dead) {
        queue_response(c, status, ctype_buf, body, body_len);
        wake_thread();
        wake_blood();
    }
    pthread_mutex_unlock(&g_mu);
}

int32_t sys_serve_sse(int32_t id) {
    pthread_mutex_lock(&g_mu);
    Conn *c = conn_of(id);
    if (!c || c->state != CS_READY || c->dead) {
        pthread_mutex_unlock(&g_mu);
        return -1;
    }
    c->out_len = c->out_off = 0;
    if (!out_str(c,
        "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\n"
        "Cache-Control: no-cache, no-transform\r\nConnection: keep-alive\r\n"
        "X-Accel-Buffering: no\r\nX-Frame-Options: DENY\r\n"
        "Referrer-Policy: no-referrer\r\nX-Content-Type-Options: nosniff\r\n"
        "Content-Security-Policy: default-src 'self'; connect-src 'self'; "
        "img-src 'self' data:; frame-ancestors 'none'\r\n\r\n")) {
        c->dead = 1;
        wake_thread();
        pthread_mutex_unlock(&g_mu);
        return -1;
    }
    c->state = CS_SSE;
    c->close_after = 0;
    c->last_ms = now_ms();
    wake_thread();
    pthread_mutex_unlock(&g_mu);
    return 1;
}

void sys_serve_send(const uint8_t *data, size_t len) {
    if (!len) return;
    pthread_mutex_lock(&g_mu);
    int any = 0;
    for (int i = 0; i < MAX_CONNS; i++) {
        Conn *c = &g_conns[i];
        if (c->state != CS_SSE || c->dead) continue;
        if (!out_add(c, data, len)) { c->dead = 1; continue; }
        any = 1;
    }
    if (any) wake_thread();
    pthread_mutex_unlock(&g_mu);
}
