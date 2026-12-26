// Parallel literal prefilter for content search. C only touches the kernel here.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#if defined(__APPLE__)
#ifndef _DARWIN_C_SOURCE
#define _DARWIN_C_SOURCE
#endif
#endif

#include "sys.h"

#if defined(_WIN32)
#include "winport.h"
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#else
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#endif

#ifndef O_CLOEXEC
#define O_CLOEXEC 0
#endif

#define SEARCH_FILE_MAX 10485760u
#define SEARCH_PROBE 8192u
#define SEARCH_BLOCK 32768u
#define SEARCH_THREADS 4u
#define SEARCH_STACK (64u * 1024u)
#define SEARCH_PATH_MAX 4096u

typedef struct {
    int root_fd;
    const uint8_t **rels;
    uint8_t *hits;
    const uint8_t *needle;
    size_t nlen;
    size_t rare_pos;
    uint8_t rare;
    int flags;
    size_t count;
    size_t tid;
    size_t nth;
    uint8_t *buf;
    int dir_fd;
    size_t dir_len;
    char dir[256];
#if defined(_WIN32)
    const char *root;  // the folder itself, as a path; there are no directory handles to keep open
#endif
} ScanArg;

static int search_match(const uint8_t *buf, size_t rlen, const ScanArg *a) {
    size_t n = a->nlen;
    if (rlen < n) return 0;
    if (n == 1u) return memchr(buf, a->needle[0], rlen) != NULL;
    const uint8_t *limit = buf + rlen - n;
    const uint8_t *cur = buf;
    while (cur <= limit) {
        const uint8_t *hit = memchr(cur + a->rare_pos, a->rare, (size_t)(limit - cur) + 1u);
        if (!hit) return 0;
        const uint8_t *s = hit - a->rare_pos;
        if (memcmp(s, a->needle, n) == 0) return 1;
        cur = s + 1;
    }
    return 0;
}

static int search_same(const uint8_t *s, const uint8_t *lower, size_t n) {
    for (size_t i = 0; i < n; i++)
        if ((s[i] >= 'A' && s[i] <= 'Z' ? s[i] | 32 : s[i]) != lower[i]) return 0;
    return 1;
}

// The rarest letter is looked for in both cases, and the nearer hit is tried first.
static int search_match_any_case(const uint8_t *buf, size_t rlen, const ScanArg *a) {
    if (rlen < a->nlen) return 0;
    const uint8_t *end = buf + rlen - a->nlen + a->rare_pos + 1;
    uint8_t cases[2] = {a->rare, a->rare >= 'a' && a->rare <= 'z' ? a->rare ^ 32 : a->rare};
    const uint8_t *hit[2];
    for (int k = 0; k < 2; k++) hit[k] = memchr(buf + a->rare_pos, cases[k], (size_t)(end - buf) - a->rare_pos);
    while (hit[0] || hit[1]) {
        int k = !hit[0] || (hit[1] && hit[1] < hit[0]);
        if (search_same(hit[k] - a->rare_pos, a->needle, a->nlen)) return 1;
        hit[k] = hit[k] + 1 < end ? memchr(hit[k] + 1, cases[k], (size_t)(end - hit[k]) - 1) : NULL;
    }
    return 0;
}

#if defined(_WIN32)
// 1 when some folder of `w` is a link, or the leaf is not the kind of thing wanted: a search follows no reparse point in any
// part of a path, as files.c does not. `want_file` says the leaf is a file to read; otherwise it is the folder to search.
static int search_path_link(wchar_t *w, int want_file) {
    size_t len = wcslen(w);
    int unc = len >= 2 && (w[0] == L'\\' || w[0] == L'/') && (w[1] == L'\\' || w[1] == L'/');
    int server = 0;
    for (size_t i = 1; i < len; i++) {
        if (w[i] != L'\\' && w[i] != L'/') continue;
        if (i <= 2) continue;  // a drive or root prefix is no folder that could be a link
        if (unc && !server) { server = 1; continue; }  // "\\server" alone is not a folder either; the share after it is checked
        wchar_t save = w[i];
        w[i] = 0;
        DWORD attrs = GetFileAttributesW(w);
        w[i] = save;
        if (attrs == INVALID_FILE_ATTRIBUTES || (attrs & FILE_ATTRIBUTE_REPARSE_POINT) || !(attrs & FILE_ATTRIBUTE_DIRECTORY)) return 1;
    }
    DWORD attrs = GetFileAttributesW(w);
    if (attrs == INVALID_FILE_ATTRIBUTES || (attrs & FILE_ATTRIBUTE_REPARSE_POINT)) return 1;
    return want_file ? (attrs & FILE_ATTRIBUTE_DIRECTORY) != 0 : !(attrs & FILE_ATTRIBUTE_DIRECTORY);
}

static int search_one(ScanArg *a, const char *rel) {
    char full[SEARCH_PATH_MAX + 1024];
    if (snprintf(full, sizeof full, "%s/%s", a->root, rel) >= (int)sizeof full) return 0;
    wchar_t *w = win_wide((const uint8_t *)full, (size_t)-1);
    if (!w) return 0;
    if (search_path_link(w, 1)) { free(w); return 0; }  // a candidate under a linked folder, or a link itself, is not read
    HANDLE h = CreateFileW(w, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    free(w);
    if (h == INVALID_HANDLE_VALUE) return 0;
    uint8_t *buf = a->buf;
    size_t total = 0;
    size_t carry = 0;
    int found = 0;
    for (;;) {
        DWORD n = 0;
        if (!ReadFile(h, buf + carry, SEARCH_BLOCK, &n, NULL)) break;
        if (n == 0) break;
        if (total < SEARCH_PROBE) {
            size_t lim = (size_t)n < SEARCH_PROBE - total ? (size_t)n : SEARCH_PROBE - total;
            if (memchr(buf + carry, 0, lim)) break;
        }
        total += (size_t)n;
        if (total > SEARCH_FILE_MAX && !(a->flags & 2)) {
            found = 0;
            break;
        }
        size_t rlen = carry + (size_t)n;
        if (a->flags & 1 ? search_match_any_case(buf, rlen, a) : search_match(buf, rlen, a)) {
            found = 1;
            break;
        }
        if ((size_t)n < SEARCH_BLOCK) break;
        size_t keep = a->nlen - 1u;
        if (keep > rlen) keep = rlen;
        if (keep > 0u) memmove(buf, buf + rlen - keep, keep);
        carry = keep;
    }
    CloseHandle(h);
    return found;
}
#else
static int search_one(ScanArg *a, const char *rel) {
    const char *slash = strrchr(rel, '/');
    int fd;
    if (slash && (size_t)(slash - rel) < sizeof(a->dir)) {
        size_t dlen = (size_t)(slash - rel);
        if (a->dir_fd < 0 || a->dir_len != dlen || memcmp(a->dir, rel, dlen) != 0) {
            if (a->dir_fd >= 0 && a->dir_fd != a->root_fd) close(a->dir_fd);
            memcpy(a->dir, rel, dlen);
            a->dir[dlen] = 0;
            a->dir_len = dlen;
            a->dir_fd = openat(a->root_fd, a->dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        }
        if (a->dir_fd < 0) return 0;
        fd = openat(a->dir_fd, slash + 1, O_RDONLY | O_CLOEXEC);
    } else {
        fd = openat(a->root_fd, rel, O_RDONLY | O_CLOEXEC);
    }
    if (fd < 0) return 0;
    uint8_t *buf = a->buf;
    size_t total = 0;
    size_t carry = 0;
    int found = 0;
    for (;;) {
        ssize_t n = read(fd, buf + carry, SEARCH_BLOCK);
        if (n < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (n == 0) break;
        if (total < SEARCH_PROBE) {
            size_t lim = (size_t)n < SEARCH_PROBE - total ? (size_t)n : SEARCH_PROBE - total;
            if (memchr(buf + carry, 0, lim)) break;
        }
        total += (size_t)n;
        if (total > SEARCH_FILE_MAX && !(a->flags & 2)) {
            found = 0;
            break;
        }
        size_t rlen = carry + (size_t)n;
        if (a->flags & 1 ? search_match_any_case(buf, rlen, a) : search_match(buf, rlen, a)) {
            found = 1;
            break;
        }
        if ((size_t)n < SEARCH_BLOCK) break;
        size_t keep = a->nlen - 1u;
        if (keep > rlen) keep = rlen;
        if (keep > 0u) memmove(buf, buf + rlen - keep, keep);
        carry = keep;
    }
    close(fd);
    return found;
}

#endif

static void *search_worker(void *vp) {
    ScanArg *a = (ScanArg *)vp;
    for (size_t i = a->tid; i < a->count; i += a->nth) {
        a->hits[i] = (uint8_t)search_one(a, (const char *)a->rels[i]);
    }
#if !defined(_WIN32)
    if (a->dir_fd >= 0 && a->dir_fd != a->root_fd) close(a->dir_fd);
#endif
    return NULL;
}

int32_t sys_grep_scan(const uint8_t *root, size_t root_len, const uint8_t *rels, size_t rels_len,
                      const uint8_t *needle, size_t needle_len, int32_t flags,
                      uint8_t *hits, size_t hits_len) {
    size_t count = hits_len;
    if (count == 0u) return 0;
    if (!root || !rels || !needle || !hits) return -1;
    if (needle_len == 0u || needle_len > SEARCH_BLOCK / 2u) return -1;
    if (root_len == 0u || root_len >= SEARCH_PATH_MAX) return -1;
    if (memchr(root, 0, root_len)) return -1;
    char *rootbuf = (char *)malloc(root_len + 1u);
    if (!rootbuf) return -1;
    memcpy(rootbuf, root, root_len);
    rootbuf[root_len] = 0;

    const uint8_t **relv = (const uint8_t **)malloc(count * sizeof(*relv));
    if (!relv) { free(rootbuf); return -1; }
    const uint8_t *p = rels;
    const uint8_t *end = rels + rels_len;
    for (size_t i = 0; i < count; i++) {
        if (p >= end) { free(rootbuf); free(relv); return -1; }
        relv[i] = p;
        const uint8_t *q = memchr(p, 0, (size_t)(end - p));
        if (!q || q == p) { free(rootbuf); free(relv); return -1; }
        p = q + 1;
    }

    size_t nth = count < SEARCH_THREADS ? count : SEARCH_THREADS;
    size_t stride = SEARCH_BLOCK + needle_len;
    uint8_t *pool = (uint8_t *)malloc(nth * stride);
    if (!pool) { free(rootbuf); free(relv); return -1; }
#if defined(_WIN32)
    wchar_t *root_w = win_wide((const uint8_t *)rootbuf, (size_t)-1);
    int root_bad = !root_w || search_path_link(root_w, 0);
    free(root_w);
    if (root_bad) {
        free(rootbuf);
        free(pool);
        free(relv);
        return -1;
    }
    int root_fd = -2;  // a path, not a handle, names the folder on Windows
#else
    int root_fd = open(rootbuf, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    free(rootbuf);
    if (root_fd < 0) { free(pool); free(relv); return -1; }
#endif

    uint16_t freq[256] = {0};
    for (size_t i = 0; i < needle_len; i++) freq[needle[i]]++;
    size_t rare_pos = 0;
    uint8_t rare = needle[0];
    size_t best = (size_t)-1;
    for (size_t i = 0; i < needle_len; i++) {
        static const char common[] = " etaoinsrhldcumfpgwybvkxjqz";
        const char *at = strchr(common, needle[i]);
        size_t c = !(flags & 1) ? freq[needle[i]] : at ? (size_t)(common + sizeof common - at) : 8;
        if (c < best) {
            best = c;
            rare = needle[i];
            rare_pos = i;
        }
    }

    ScanArg args[SEARCH_THREADS];
    pthread_t handles[SEARCH_THREADS];
    int made[SEARCH_THREADS];
    pthread_attr_t attr;
    int have_attr = pthread_attr_init(&attr) == 0;
    if (have_attr) {
        pthread_attr_setstacksize(&attr, SEARCH_STACK);
        pthread_attr_setguardsize(&attr, 0);
    }
    for (size_t t = 0; t < nth; t++) {
        ScanArg *a = &args[t];
        a->root_fd = root_fd;
        a->rels = relv;
        a->hits = hits;
        a->needle = needle;
        a->nlen = needle_len;
        a->rare_pos = rare_pos;
        a->rare = rare;
        a->flags = flags;
        a->count = count;
        a->tid = t;
        a->nth = nth;
        a->buf = pool + t * stride;
        a->dir_fd = -1;
        a->dir_len = 0;
#if defined(_WIN32)
        a->root = rootbuf;
#endif
        if (pthread_create(&handles[t], have_attr ? &attr : NULL, search_worker, a) == 0) {
            made[t] = 1;
        } else {
            made[t] = 0;
            search_worker(a);
        }
    }
    for (size_t t = 0; t < nth; t++) {
        if (made[t]) pthread_join(handles[t], NULL);
    }
    if (have_attr) pthread_attr_destroy(&attr);
#if defined(_WIN32)
    free(rootbuf);
#else
    close(root_fd);
#endif
    free(pool);
    free(relv);
    return 0;
}
