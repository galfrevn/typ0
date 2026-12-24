// Native ChatGPT / Codex OAuth helper. Implements the official Codex open-source flows:
//   - OpenAI device-authorization flow (deviceauth/usercode + deviceauth/token + PKCE exchange)
//   - refresh_token grant and atomic 0600 credential storage
// Uses libcurl dynamically (like net.c, no development headers needed) and OS SHA256
// (CommonCrypto on macOS, OpenSSL libcrypto on Linux). Never writes secrets to logs.
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif
#include "auth.h"
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#ifdef AUTH_SELFTEST
#include <signal.h>
#endif
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/random.h>
#endif
#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#endif

// Test-only compile-time override. When absent (all production builds), issuer and client id
// are fixed constants: no runtime or environment variable can redirect credentials elsewhere.
#if defined(AUTH_SELFTEST) || defined(TYP0_AUTH_TEST_ISSUER)
#define AUTH_TEST_BUILD 1
#endif

#define AUTH_ISSUER "https://auth.openai.com"
#define AUTH_CLIENT_ID "app_EMoamEEZ73f0CkXaXp7hrann"  // official public Codex client
#define AUTH_ORIGINATOR "codex_cli_rs"
#define AUTH_MAX_RESPONSE 65536
#define AUTH_MAX_PATH 1024
#define AUTH_EXPIRY_SKEW 60

// ---- small utilities
static void wipe(void *p, size_t n) {
    volatile uint8_t *v = (volatile uint8_t *)p;
    while (n--) *v++ = 0;
}
static int put(char *dst, size_t cap, const char *s) {
    size_t n = strlen(s);
    if (n + 1 > cap) return 0;
    memcpy(dst, s, n + 1);
    return 1;
}
static int putn(char *dst, size_t cap, const char *s, size_t n) {
    if (n + 1 > cap) return 0;
    memcpy(dst, s, n);
    dst[n] = 0;
    return 1;
}
static int has_ctrl(const char *s) {
    for (; *s; s++) if ((unsigned char)*s < 0x20 || (unsigned char)*s == 0x7f) return 1;
    return 0;
}
static uint64_t now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}
static int64_t now_sec(void) {
    return (int64_t)time(NULL);
}
static int random_bytes(uint8_t *out, size_t n) {
#if defined(__APPLE__)
    arc4random_buf(out, n);
    return 0;
#else
    size_t done = 0;
    while (done < n) {
        ssize_t r = getrandom(out + done, n - done, 0);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) return -1;
        done += (size_t)r;
    }
    return 0;
#endif
}
static int digits_u64(uint64_t v, char *out, size_t cap) {
    char tmp[24];
    size_t n = 0;
    do { tmp[n++] = (char)('0' + v % 10); v /= 10; } while (v);
    if (n + 1 > cap) return 0;
    for (size_t i = 0; i < n; i++) out[i] = tmp[n - 1 - i];
    out[n] = 0;
    return 1;
}
static int parse_u64(const char *s, uint64_t *out) {
    if (!s || !*s) return 0;
    uint64_t v = 0;
    for (; *s; s++) {
        if (*s < '0' || *s > '9') return 0;
        if (v > (UINT64_MAX - (uint64_t)(*s - '0')) / 10) return 0;
        v = v * 10 + (uint64_t)(*s - '0');
    }
    *out = v;
    return 1;
}

// ---- base64url (RFC 4648 §5, no padding)
static const char B64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
static void b64url_encode(const uint8_t *in, size_t n, char *out) {
    size_t o = 0;
    for (size_t i = 0; i < n; i += 3) {
        uint32_t v = (uint32_t)in[i] << 16;
        if (i + 1 < n) v |= (uint32_t)in[i + 1] << 8;
        if (i + 2 < n) v |= (uint32_t)in[i + 2];
        out[o++] = B64[(v >> 18) & 63];
        out[o++] = B64[(v >> 12) & 63];
        if (i + 1 < n) out[o++] = B64[(v >> 6) & 63];
        if (i + 2 < n) out[o++] = B64[v & 63];
    }
    out[o] = 0;
}
static int b64url_val(unsigned char c) {
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '-') return 62;
    if (c == '_') return 63;
    return -1;
}
static int b64url_decode(const char *in, uint8_t *out, size_t cap, size_t *out_len) {
    size_t o = 0;
    uint32_t acc = 0;
    int bits = 0;
    for (; *in; in++) {
        if (*in == '=') break;
        int v = b64url_val((unsigned char)*in);
        if (v < 0) return 0;
        acc = (acc << 6) | (uint32_t)v;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            if (o >= cap) return 0;
            out[o++] = (uint8_t)((acc >> bits) & 0xff);
        }
    }
    *out_len = o;
    return 1;
}

// ---- SHA256 via the platform's established crypto library (never bespoke)
typedef unsigned char *(*FnSha256)(const unsigned char *, size_t, unsigned char *);
static FnSha256 p_sha256;
#ifdef __APPLE__
static unsigned char *platform_sha256(const unsigned char *data, size_t n, unsigned char *out) {
    if (n > UINT_MAX) return NULL;
    return CC_SHA256(data, (CC_LONG)n, out);
}
#endif
static int sha256_load_impl(void) {
    if (p_sha256) return 1;
#ifdef __APPLE__
    p_sha256 = platform_sha256;  // CommonCrypto's length parameter is CC_LONG, not size_t.
    return 1;
#else
    static const char *const libs[] = {"libcrypto.so.3", "libcrypto.so.1.1", "libcrypto.so"};
    for (size_t i = 0; i < sizeof(libs) / sizeof(libs[0]) && !p_sha256; i++) {
        void *h = dlopen(libs[i], RTLD_LAZY | RTLD_LOCAL);
        if (h) {
            void *sym = dlsym(h, "SHA256");
            memcpy(&p_sha256, &sym, sizeof(sym));
        }
    }
    return p_sha256 != NULL;
#endif
}
static pthread_once_t sha_once = PTHREAD_ONCE_INIT;
static int sha_available;
static void sha_init_once(void) { sha_available = sha256_load_impl(); }
static int sha256_load(void) {
    pthread_once(&sha_once, sha_init_once);
    return sha_available;
}
static int sha256_of(const char *s, size_t n, uint8_t digest[32]) {
    if (!sha256_load()) return 0;
    return p_sha256((const unsigned char *)s, n, digest) != NULL;
}
int32_t sys_auth_challenge(const uint8_t *verifier, size_t n, uint8_t *challenge, size_t ccap) {
    uint8_t d[32];
    char b[48];
    if (!verifier || !challenge || n == 0 || n > 512 || ccap < 44) return AUTH_ERR_CONFIG;
    if (!sha256_of((const char *)verifier, n, d)) return AUTH_ERR_UNSUPPORTED;
    b64url_encode(d, sizeof(d), b);
    wipe(d, sizeof(d));
    return put((char *)challenge, ccap, b) ? AUTH_OK : AUTH_ERR_CONFIG;
}
int32_t sys_auth_pkce(uint8_t *verifier, size_t vcap, uint8_t *challenge, size_t ccap) {
    uint8_t rnd[64], digest[32];
    char ver[128], chal[48];
    if (!verifier || !challenge || vcap < 88 || ccap < 44) return AUTH_ERR_CONFIG;
    if (random_bytes(rnd, sizeof(rnd)) != 0) return AUTH_ERR_UNSUPPORTED;
    b64url_encode(rnd, sizeof(rnd), ver);
    wipe(rnd, sizeof(rnd));
    if (!sha256_of(ver, strlen(ver), digest)) { wipe(ver, sizeof(ver)); return AUTH_ERR_UNSUPPORTED; }
    b64url_encode(digest, sizeof(digest), chal);
    wipe(digest, sizeof(digest));
    int ok = put((char *)verifier, vcap, ver) && put((char *)challenge, ccap, chal);
    wipe(ver, sizeof(ver)); wipe(chal, sizeof(chal));
    return ok ? AUTH_OK : AUTH_ERR_CONFIG;
}
int32_t sys_auth_encode_url(const uint8_t *s, size_t n, uint8_t *out, size_t cap) {
    if (!s || !out || cap == 0) return AUTH_ERR_CONFIG;
    size_t o = 0;
    static const char hex[] = "0123456789ABCDEF";
    for (size_t i = 0; i < n; i++) {
        unsigned char c = s[i];
        int safe = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                   (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.' || c == '~';
        if (safe) {
            if (o + 1 >= cap) return AUTH_ERR_CONFIG;
            out[o++] = (uint8_t)c;
        } else {
            if (o + 3 >= cap) return AUTH_ERR_CONFIG;
            out[o++] = '%'; out[o++] = (uint8_t)hex[c >> 4]; out[o++] = (uint8_t)hex[c & 15];
        }
    }
    out[o] = 0;
    return AUTH_OK;
}
static int url_append(char *dst, size_t cap, const char *s, size_t n) {
    size_t len = strlen(dst);
    if (len + n + 1 > cap) return 0;
    memcpy(dst + len, s, n);
    dst[len + n] = 0;
    return 1;
}
#ifdef AUTH_SELFTEST
static int hex_val(unsigned char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}
static void query_decode(const char *s, char *out, size_t cap) {
    size_t o = 0;
    for (; *s && o + 1 < cap; s++) {
        if (*s == '%' && s[1] && s[2]) {
            int h = hex_val((unsigned char)s[1]), l = hex_val((unsigned char)s[2]);
            if (h >= 0 && l >= 0) { out[o++] = (char)((h << 4) | l); s += 2; continue; }
        }
        if (*s == '+') out[o++] = ' ';
        else out[o++] = *s;
    }
    out[o] = 0;
}
static int query_param(const char *query, const char *name, char *out, size_t cap) {
    size_t nl = strlen(name);
    const char *p = query;
    while (*p) {
        const char *end = strchr(p, '&');
        size_t len = end ? (size_t)(end - p) : strlen(p);
        if (len > nl && p[nl] == '=' && memcmp(p, name, nl) == 0) {
            char raw[1024];
            if (len - nl - 1 >= sizeof(raw)) return 0;
            putn(raw, sizeof(raw), p + nl + 1, len - nl - 1);
            query_decode(raw, out, cap);
            return 1;
        }
        if (!end) break;
        p = end + 1;
    }
    return 0;
}
#endif

// ---- minimal JSON reader: extracts one named field by dotted path
static void json_skip_ws(const char **p) {
    while (**p == ' ' || **p == '\t' || **p == '\n' || **p == '\r') (*p)++;
}
static int json_parse_str(const char **p, char *out, size_t cap) {
    const char *s = *p;
    if (*s != '"') return 0;
    s++;
    size_t o = 0;
    while (*s && *s != '"') {
        unsigned char c = (unsigned char)*s++;
        if (c == '\\') {
            unsigned char e = (unsigned char)*s++;
            switch (e) {
                case '"': c = '"'; break; case '\\': c = '\\'; break; case '/': c = '/'; break;
                case 'b': c = '\b'; break; case 'f': c = '\f'; break;
                case 'n': c = '\n'; break; case 'r': c = '\r'; break; case 't': c = '\t'; break;
                case 'u': {
                    unsigned cp = 0;
                    for (int i = 0; i < 4; i++) {
                        if (!*s) return 0;
                        unsigned char h = (unsigned char)*s++;
                        unsigned v = (h >= '0' && h <= '9') ? (unsigned)(h - '0') :
                                     (h >= 'a' && h <= 'f') ? (unsigned)(h - 'a' + 10) :
                                     (h >= 'A' && h <= 'F') ? (unsigned)(h - 'A' + 10) : 0x10000u;
                        if (v > 15) return 0;
                        cp = (cp << 4) | v;
                    }
                    if (cp > 0x7f) return 0;  // secret fields are ASCII; refuse lossy conversion
                    c = (unsigned char)cp;
                    break;
                }
                default: return 0;
            }
        }
        if (c < 0x20) return 0;
        if (o + 1 >= cap) return 0;
        out[o++] = (char)c;
    }
    if (*s != '"') return 0;
    *p = s + 1;
    out[o] = 0;
    return 1;
}
static void json_skip_string(const char **p) {
    if (**p != '"') return;
    (*p)++;
    while (**p && **p != '"') {
        if (**p == '\\' && (*p)[1]) (*p)++;
        (*p)++;
    }
    if (**p == '"') (*p)++;
}
static void json_skip_value(const char **p) {
    json_skip_ws(p);
    if (**p == '"') { json_skip_string(p); return; }
    if (**p == '{' || **p == '[') {
        char open = **p, close = open == '{' ? '}' : ']';
        int depth = 0;
        while (**p) {
            if (**p == '"') { json_skip_string(p); continue; }
            if (**p == open) depth++;
            else if (**p == close && --depth == 0) { (*p)++; return; }
            (*p)++;
        }
        return;
    }
    while (**p && **p != ',' && **p != '}' && **p != ']' && **p != ' ' && **p != '\n') (*p)++;
}
static int json_walk(const char **p, const char *prefix, int depth, const char *want,
                     char *out, size_t cap) {
    if (depth > 6) return 0;
    json_skip_ws(p);
    if (**p != '{') return 0;
    (*p)++;
    for (;;) {
        json_skip_ws(p);
        if (**p == '}') { (*p)++; return 0; }
        if (**p != '"') return 0;
        char key[128], path[256];
        if (!json_parse_str(p, key, sizeof(key))) return 0;
        json_skip_ws(p);
        if (**p != ':') return 0;
        (*p)++;
        json_skip_ws(p);
        if (prefix[0]) {
            if (!putn(path, sizeof(path), prefix, strlen(prefix)) ||
                !url_append(path, sizeof(path), ".", 1) ||
                !url_append(path, sizeof(path), key, strlen(key))) return 0;
        } else {
            if (!put(path, sizeof(path), key)) return 0;
        }
        int match = strcmp(path, want) == 0;
        if (**p == '{') {
            if (json_walk(p, path, depth + 1, want, out, cap)) return 1;
        } else if (**p == '[') {
            json_skip_value(p);
        } else if (**p == '"') {
            if (match) {
                if (!json_parse_str(p, out, cap)) return 0;
                return 1;
            }
            json_skip_value(p);
        } else {
            if (match) {
                size_t o = 0;
                while (**p && **p != ',' && **p != '}' && **p != ']' &&
                       **p != ' ' && **p != '\n' && **p != '\r') {
                    if (o + 1 >= cap) return 0;
                    out[o++] = *(*p)++;
                }
                out[o] = 0;
                return o > 0;
            }
            json_skip_value(p);
        }
        json_skip_ws(p);
        if (**p == ',') { (*p)++; continue; }
        if (**p == '}') { (*p)++; return 0; }
        return 0;
    }
}
static int json_field(const char *body, const char *path, char *out, size_t cap) {
    const char *p = body;
    return json_walk(&p, "", 0, path, out, cap);
}
static int account_from_jwt(const char *jwt, char *out, size_t cap) {
    const char *a = strchr(jwt, '.');
    if (!a) return 0;
    const char *b = strchr(a + 1, '.');
    if (!b || b == a + 1) return 0;
    size_t payload_len = (size_t)(b - (a + 1));
    if (payload_len > AUTH_MAX_RESPONSE) return 0;
    char *seg = malloc(payload_len + 1);
    if (!seg) return 0;
    putn(seg, payload_len + 1, a + 1, payload_len);
    uint8_t *dec = malloc(AUTH_MAX_RESPONSE + 1);
    if (!dec) { free(seg); return 0; }
    size_t dec_len = 0;
    int ok = b64url_decode(seg, dec, AUTH_MAX_RESPONSE, &dec_len) && dec_len < AUTH_MAX_RESPONSE;
    wipe(seg, payload_len + 1);
    free(seg);
    int found = 0;
    if (ok) {
        dec[dec_len] = 0;
        found = json_field((const char *)dec, "https://api.openai.com/auth.chatgpt_account_id", out, cap);
        if (!found) found = json_field((const char *)dec, "chatgpt_account_id", out, cap);
        if (!found) found = json_field((const char *)dec, "auth.chatgpt_account_id", out, cap);
    }
    wipe(dec, AUTH_MAX_RESPONSE + 1);
    free(dec);
    return found && *out && !has_ctrl(out);
}
static int jwt_exp(const char *jwt, int64_t *out) {
    const char *a = strchr(jwt, '.');
    if (!a) return 0;
    const char *b = strchr(a + 1, '.');
    if (!b || b == a + 1 || (size_t)(b - (a + 1)) > AUTH_MAX_RESPONSE) return 0;
    size_t payload_len = (size_t)(b - (a + 1));
    char *seg = malloc(payload_len + 1);
    uint8_t *dec = malloc(AUTH_MAX_RESPONSE + 1);
    if (!seg || !dec) { free(seg); free(dec); return 0; }
    putn(seg, payload_len + 1, a + 1, payload_len);
    size_t dec_len = 0;
    int ok = b64url_decode(seg, dec, AUTH_MAX_RESPONSE, &dec_len) && dec_len < AUTH_MAX_RESPONSE;
    wipe(seg, payload_len + 1);
    free(seg);
    int found = 0;
    if (ok) {
        dec[dec_len] = 0;
        char exp[32];
        if (json_field((const char *)dec, "exp", exp, sizeof(exp))) {
            char *end = NULL;
            long long v = strtoll(exp, &end, 10);
            if (end && !*end && v > 0) { *out = (int64_t)v; found = 1; }
        }
    }
    wipe(dec, AUTH_MAX_RESPONSE + 1);
    free(dec);
    return found;
}

// ---- result formatting (never embeds secrets)
static int result_error(uint8_t *out, size_t cap, const char *msg) {
    return putn((char *)out, cap, "\0\0", 2) && put((char *)out + 2, cap > 2 ? cap - 2 : 0, msg);
}
static int result_ok(uint8_t *out, size_t cap, const char *key, const char *account) {
    size_t k = strlen(key), a = strlen(account);
    if (k + a + 4 > cap) return 0;
    memcpy(out, key, k);
    out[k] = 0;
    memcpy(out + k + 1, account, a);
    out[k + 1 + a] = 0;
    out[k + a + 2] = 0;
    return 1;
}

// ---- configuration
typedef struct {
    char issuer[256], client_id[128], dir[AUTH_MAX_PATH];
    uint64_t timeout_ms;    // 0 = default
    int test;
} AuthCfg;
static int cfg_parse(const uint8_t *cfg, size_t n, AuthCfg *c) {
    memset(c, 0, sizeof(*c));
    const char *fields[6] = {NULL, NULL, NULL, NULL, NULL, NULL};
    size_t lens[6] = {0};
    int idx = 0;
    if (cfg && n) {
        size_t start = 0;
        for (size_t i = 0; i < n && idx < 6; i++) {
            if (cfg[i] == 0) {
                fields[idx] = (const char *)cfg + start;
                lens[idx] = i - start;
                start = i + 1;
                idx++;
            }
        }
        if (idx < 6 && start <= n) {
            fields[idx] = (const char *)cfg + start;
            lens[idx] = n - start;
        }
    }
#ifdef AUTH_TEST_BUILD
    const char *issuer = (fields[0] && lens[0]) ? fields[0] : AUTH_ISSUER;
    const char *test_issuer = getenv("TYP0_TEST_AUTH_ISSUER");
    if ((!fields[0] || !lens[0]) && test_issuer && *test_issuer) issuer = test_issuer;
    const char *cid = (fields[1] && lens[1]) ? fields[1] : AUTH_CLIENT_ID;
    c->test = 1;
#else
    const char *issuer = AUTH_ISSUER;
    const char *cid = AUTH_CLIENT_ID;
    c->test = 0;
    (void)fields[0]; (void)fields[1]; (void)fields[5]; (void)lens[0]; (void)lens[1]; (void)lens[5];
#endif
#ifdef AUTH_TEST_BUILD
    size_t issuer_len = (fields[0] && lens[0]) ? lens[0] : strlen(issuer);
    size_t cid_len = (fields[1] && lens[1]) ? lens[1] : strlen(cid);
#else
    size_t issuer_len = strlen(issuer), cid_len = strlen(cid);
#endif
    if (!putn(c->issuer, sizeof(c->issuer), issuer, issuer_len))
        return 0;
    if (!putn(c->client_id, sizeof(c->client_id), cid, cid_len))
        return 0;
    while (c->issuer[0] && c->issuer[strlen(c->issuer) - 1] == '/')
        c->issuer[strlen(c->issuer) - 1] = 0;
    if (has_ctrl(c->issuer) || strchr(c->issuer, '@') || strchr(c->issuer, '?') ||
        strchr(c->issuer, '#') || strchr(c->issuer, ' ')) return 0;
    if (strcmp(c->issuer, AUTH_ISSUER) == 0) {
        /* Production issuer is fixed even in test builds. */
    } else if (c->test && strncmp(c->issuer, "http://", 7) == 0) {
        const char *host = c->issuer + 7;
        size_t hn = strcspn(host, "/:");
        if (!((hn == 9 && memcmp(host, "127.0.0.1", 9) == 0) ||
              (hn == 9 && memcmp(host, "localhost", 9) == 0))) return 0;
    } else {
        return 0;
    }
    if (!c->test && strcmp(c->client_id, AUTH_CLIENT_ID) != 0) return 0;
    if (has_ctrl(c->client_id) || !*c->client_id) return 0;
    if (fields[3] && lens[3]) {
        if (!putn(c->dir, sizeof(c->dir), fields[3], lens[3])) return 0;
    } else {
        const char *home = getenv("HOME");
        if (!home || !*home) return 0;
        if (!put(c->dir, sizeof(c->dir), home)) return 0;
        if (!url_append(c->dir, sizeof(c->dir), "/.typ0", 6)) return 0;
    }
    if (fields[4] && lens[4]) {
        char tmp[32];
        if (!putn(tmp, sizeof(tmp), fields[4], lens[4]) || !parse_u64(tmp, &c->timeout_ms)) return 0;
    }
    return 1;
}
static int ensure_dir(const char *dir) {
    struct stat st;
    if (mkdir(dir, 0700) != 0 && errno != EEXIST) return 0;
    // API-key setup can have created ~/.typ0 using the user's umask. Harden
    // our owned directory before OAuth rather than rejecting that valid flow.
    // Operate on an opened directory so chmod never follows a replaced symlink.
    int fd = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return 0;
    int ok = fstat(fd, &st) == 0 && S_ISDIR(st.st_mode) && st.st_uid == geteuid();
    if (ok && (st.st_mode & 0777) != 0700) ok = fchmod(fd, 0700) == 0;
    close(fd);
    return ok;
}
static int store_path(const AuthCfg *c, char *out, size_t cap) {
    return put(out, cap, c->dir) && url_append(out, cap, "/codex-auth.json", 16);
}
static int lock_path(const AuthCfg *c, char *out, size_t cap) {
    return put(out, cap, c->dir) && url_append(out, cap, "/.codex-auth.lock", 17);
}
static int lock_store(const AuthCfg *c) {
    char p[AUTH_MAX_PATH + 32];
    if (!ensure_dir(c->dir) || !lock_path(c, p, sizeof(p))) return -1;
    int fd = open(p, O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) return -1;
    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_uid != geteuid() ||
        (st.st_mode & 0077) != 0 || st.st_nlink != 1) { close(fd); return -1; }
    if (flock(fd, LOCK_EX) != 0) { close(fd); return -1; }
    return fd;
}
static void unlock_store(int fd) {
    if (fd >= 0) { flock(fd, LOCK_UN); close(fd); }
}
static int write_all_fd(int fd, const char *s, size_t n) {
    while (n) {
        ssize_t w = write(fd, s, n);
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) return 0;
        s += w; n -= (size_t)w;
    }
    return 1;
}
static int json_quote(const char *s, char *out, size_t cap) {
    size_t o = 0;
    if (o + 1 >= cap) return 0;
    out[o++] = '"';
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c < 0x20 || c == '"' || c == '\\') {
            if (o + 2 >= cap) return 0;
            out[o++] = '\\';
            switch (c) {
                case '"': out[o++] = '"'; break; case '\\': out[o++] = '\\'; break;
                case '\n': out[o++] = 'n'; break; case '\r': out[o++] = 'r'; break;
                case '\t': out[o++] = 't'; break;
                default:
                    if (o + 5 >= cap) return 0;
                    out[o++] = 'u'; out[o++] = '0'; out[o++] = '0';
                    out[o++] = "0123456789abcdef"[c >> 4];
                    out[o++] = "0123456789abcdef"[c & 15];
                    break;
            }
        } else {
            if (o + 1 >= cap) return 0;
            out[o++] = (char)c;
        }
    }
    if (o + 1 >= cap) return 0;
    out[o++] = '"';
    out[o] = 0;
    return 1;
}

typedef struct {
    char access[8192], refresh[8192], id_token[8192], account[256];
    int64_t expires_at;
} Tokens;
static void tokens_wipe(Tokens *t) {
    wipe(t->access, sizeof(t->access)); wipe(t->refresh, sizeof(t->refresh));
    wipe(t->id_token, sizeof(t->id_token)); wipe(t->account, sizeof(t->account));
    t->expires_at = 0;
}
static int store_save(const AuthCfg *c, const Tokens *t) {
    char path[AUTH_MAX_PATH + 32], tmp[AUTH_MAX_PATH + 48], body[32768];
    char a[8192 + 2], r[8192 + 2], id[8192 + 2], acct[320], exp[32];
    int fd = -1, staged = 0, saved = 0;
    if (!json_quote(t->access, a, sizeof(a)) || !json_quote(t->refresh, r, sizeof(r)) ||
        !json_quote(t->id_token, id, sizeof(id)) || !json_quote(t->account, acct, sizeof(acct))) goto done;
    if (!digits_u64((uint64_t)(t->expires_at > 0 ? t->expires_at : 0), exp, sizeof(exp))) goto done;
    int len = snprintf(body, sizeof(body),
        "{\"auth_mode\":\"Chatgpt\",\"expires_at\":%s,\"tokens\":{"
        "\"access_token\":%s,\"refresh_token\":%s,\"id_token\":%s,\"account_id\":%s}}",
        exp, a, r, id, acct);
    if (len <= 0 || (size_t)len >= sizeof(body)) goto done;
    if (!store_path(c, path, sizeof(path)) ||
        !putn(tmp, sizeof(tmp), path, strlen(path)) ||
        !url_append(tmp, sizeof(tmp), ".XXXXXX", 7)) goto done;
    if (!ensure_dir(c->dir)) goto done;
    fd = mkstemp(tmp);  // always creates with mode 0600
    if (fd < 0) goto done;
    staged = 1;
    int ok = write_all_fd(fd, body, (size_t)len) && fsync(fd) == 0;
    wipe(body, sizeof(body));
    if (close(fd) != 0) ok = 0;
    fd = -1;
    if (!ok || rename(tmp, path) != 0) goto done;
    staged = 0;
    int dfd = open(c->dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (dfd >= 0) { (void)fsync(dfd); close(dfd); }
    saved = 1;
done:
    if (fd >= 0) close(fd);
    if (staged) unlink(tmp);
    wipe(body, sizeof(body));
    wipe(a, sizeof(a)); wipe(r, sizeof(r)); wipe(id, sizeof(id)); wipe(acct, sizeof(acct));
    return saved;
}
static int check_private_file(const char *path, struct stat *st) {
    if (lstat(path, st) != 0 || !S_ISREG(st->st_mode)) return 0;
    if (st->st_uid != geteuid() || (st->st_mode & 0077) != 0) return 0;
    return 1;
}
static int store_load(const AuthCfg *c, Tokens *t) {
    char path[AUTH_MAX_PATH + 32], body[AUTH_MAX_RESPONSE + 1];
    struct stat st;
    tokens_wipe(t);
    if (!store_path(c, path, sizeof(path)) || !check_private_file(path, &st)) return 0;
    if (st.st_size <= 0 || st.st_size > AUTH_MAX_RESPONSE) return 0;
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return 0;
    struct stat opened;
    if (fstat(fd, &opened) != 0 || !S_ISREG(opened.st_mode) ||
        opened.st_uid != geteuid() || (opened.st_mode & 0077) ||
        opened.st_ino != st.st_ino || opened.st_dev != st.st_dev ||
        opened.st_size != st.st_size) { close(fd); return 0; }
    size_t got = 0;
    while (got < (size_t)st.st_size) {
        ssize_t r = read(fd, body + got, (size_t)st.st_size - got);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) break;
        got += (size_t)r;
    }
    close(fd);
    if (got != (size_t)st.st_size) { wipe(body, sizeof(body)); return 0; }
    body[got] = 0;
    char exp[32];
    int ok = json_field(body, "tokens.access_token", t->access, sizeof(t->access)) &&
             *t->access && !has_ctrl(t->access);
    if (ok) {
        (void)json_field(body, "tokens.refresh_token", t->refresh, sizeof(t->refresh));
        (void)json_field(body, "tokens.id_token", t->id_token, sizeof(t->id_token));
        (void)json_field(body, "tokens.account_id", t->account, sizeof(t->account));
        if (!t->account[0] && t->id_token[0]) (void)account_from_jwt(t->id_token, t->account, sizeof(t->account));
        if (json_field(body, "expires_at", exp, sizeof(exp))) {
            char *end = NULL;
            long long v = strtoll(exp, &end, 10);
            if (end && !*end && v > 0) t->expires_at = (int64_t)v;
        }
        if (!t->expires_at && t->id_token[0]) (void)jwt_exp(t->id_token, &t->expires_at);
    }
    wipe(body, sizeof(body));
    if (!ok) { tokens_wipe(t); return 0; }
    if (has_ctrl(t->refresh) || has_ctrl(t->id_token) || has_ctrl(t->account)) {
        tokens_wipe(t); return 0;
    }
    return 1;
}

// ---- dynamic libcurl (no curl/curl.h development headers required)
typedef void CURL;
typedef int CURLcode;
struct curl_slist { char *data; struct curl_slist *next; };
typedef CURLcode (*FnInit)(long);
typedef CURL *(*FnEasyInit)(void);
typedef void (*FnEasyCleanup)(CURL *);
typedef CURLcode (*FnSetopt)(CURL *, int, ...);
typedef CURLcode (*FnPerform)(CURL *);
typedef CURLcode (*FnGetinfo)(CURL *, int, ...);
typedef const char *(*FnStrerror)(CURLcode);
typedef struct curl_slist *(*FnSlistAppend)(struct curl_slist *, const char *);
typedef void (*FnSlistFree)(struct curl_slist *);
static FnInit p_init; static FnEasyInit p_easy_init; static FnEasyCleanup p_easy_cleanup;
static FnSetopt p_setopt; static FnPerform p_perform; static FnGetinfo p_getinfo;
static FnStrerror p_strerror; static FnSlistAppend p_slist_append; static FnSlistFree p_slist_free;
static int curl_load_impl(void) {
    if (p_perform) return 1;
#if defined(__APPLE__)
    static const char *const paths[] = {"/usr/lib/libcurl.4.dylib", "libcurl.4.dylib"};
#else
    static const char *const paths[] = {"libcurl.so.4", "libcurl-gnutls.so.4", "libcurl.so"};
#endif
    void *lib = NULL;
    for (size_t i = 0; i < sizeof(paths) / sizeof(paths[0]) && !lib; i++)
        lib = dlopen(paths[i], RTLD_LAZY | RTLD_LOCAL);
    if (!lib) return 0;
#define LOAD(name, dst) do { void *s = dlsym(lib, name); memcpy(&(dst), &s, sizeof(s)); if (!s) return 0; } while (0)
    LOAD("curl_global_init", p_init);
    LOAD("curl_easy_init", p_easy_init);
    LOAD("curl_easy_cleanup", p_easy_cleanup);
    LOAD("curl_easy_setopt", p_setopt);
    LOAD("curl_easy_perform", p_perform);
    LOAD("curl_easy_getinfo", p_getinfo);
    LOAD("curl_easy_strerror", p_strerror);
    LOAD("curl_slist_append", p_slist_append);
    LOAD("curl_slist_free_all", p_slist_free);
#undef LOAD
#if defined(__APPLE__)
    typedef int (*FnSslset)(int, const char *, const void ***);
    FnSslset sslset = NULL;
    void *s = dlsym(lib, "curl_global_sslset");
    memcpy(&sslset, &s, sizeof(s));
    if (sslset) (void)sslset(9 /* CURLSSLBACKEND_SECURETRANSPORT */, NULL, NULL);
#endif
    return p_init(3 /* CURL_GLOBAL_ALL */) == 0;
}
static pthread_once_t curl_once = PTHREAD_ONCE_INIT;
static int curl_available;
static void curl_init_once(void) { curl_available = curl_load_impl(); }
static int curl_load(void) {
    pthread_once(&curl_once, curl_init_once);
    return curl_available;
}
// Stable libcurl ABI option numbers (verified against include/curl/curl.h).
#define OPT_URL 10002
#define OPT_HTTPHEADER 10023
#define OPT_POSTFIELDS 10015
#define OPT_POSTFIELDSIZE 60
#define OPT_WRITEFUNCTION 20011
#define OPT_WRITEDATA 10001
#define OPT_FOLLOWLOCATION 52
#define OPT_PROTOCOLS 181
#define OPT_REDIR_PROTOCOLS 182
#define OPT_TIMEOUT 13
#define OPT_CONNECTTIMEOUT 78
#define OPT_NOSIGNAL 99
#define OPT_USERAGENT 10018
#define INFO_RESPONSE_CODE 0x200002
typedef size_t (*FnWrite)(char *, size_t, size_t, void *);
typedef struct {
    char *buf;
    size_t cap, len;
} Resp;
static size_t resp_write(char *p, size_t size, size_t n, void *ud) {
    Resp *r = ud;
    size_t add = size * n, room = r->cap - 1 - r->len;
    if (add > room) add = room;
    if (add) { memcpy(r->buf + r->len, p, add); r->len += add; }
    r->buf[r->len] = 0;
    return add == size * n ? size * n : 0;  // abort oversized responses
}
static int http_post(const AuthCfg *c, const char *url, const char *content_type,
                     const char *body, size_t body_len, int *status, Resp *resp) {
    if (!curl_load()) return AUTH_ERR_UNSUPPORTED;
    if (!url || !put(resp->buf, resp->cap, "")) return AUTH_ERR_CONFIG;
    resp->len = 0;
    CURL *e = p_easy_init();
    struct curl_slist *hdrs = NULL;
    if (!e) return AUTH_ERR_NETWORK;
    char ct[128], expect[] = "Expect:";
    if (!putn(ct, sizeof(ct), "Content-Type: ", 14) ||
        !putn(ct + 14, sizeof(ct) - 14, content_type, strlen(content_type))) {
        p_easy_cleanup(e); return AUTH_ERR_CONFIG;
    }
    hdrs = p_slist_append(hdrs, ct);
    if (!hdrs) { p_easy_cleanup(e); return AUTH_ERR_STORAGE; }
    struct curl_slist *next = p_slist_append(hdrs, expect);
    if (!next) { p_slist_free(hdrs); p_easy_cleanup(e); return AUTH_ERR_STORAGE; }
    hdrs = next;
    long code = 0;
    int rc = 0;
    if (!hdrs) rc = 1;
    if (!rc) rc |= p_setopt(e, OPT_URL, url) != 0;
    if (!rc) rc |= p_setopt(e, OPT_HTTPHEADER, hdrs) != 0;
    if (!rc) rc |= p_setopt(e, OPT_WRITEFUNCTION, (FnWrite)resp_write) != 0;
    if (!rc) rc |= p_setopt(e, OPT_WRITEDATA, resp) != 0;
    if (!rc) rc |= p_setopt(e, OPT_POSTFIELDS, body) != 0;
    if (!rc) rc |= p_setopt(e, OPT_POSTFIELDSIZE, (long)body_len) != 0;
    if (!rc) rc |= p_setopt(e, OPT_FOLLOWLOCATION, 0L) != 0;
    if (!rc) rc |= p_setopt(e, OPT_PROTOCOLS, 3L) != 0;      // HTTP | HTTPS only
    if (!rc) rc |= p_setopt(e, OPT_REDIR_PROTOCOLS, 3L) != 0;
    if (!rc) rc |= p_setopt(e, OPT_TIMEOUT, 30L) != 0;
    if (!rc) rc |= p_setopt(e, OPT_CONNECTTIMEOUT, 10L) != 0;
    if (!rc) rc |= p_setopt(e, OPT_NOSIGNAL, 1L) != 0;
    if (!rc) rc |= p_setopt(e, OPT_USERAGENT, "typ0-auth/1") != 0;
    if (!rc) rc = p_perform(e);
    if (!rc) (void)p_getinfo(e, INFO_RESPONSE_CODE, &code);
    if (status) *status = rc ? 0 : (int)code;
    if (hdrs) p_slist_free(hdrs);
    p_easy_cleanup(e);
    (void)c;
    return rc ? AUTH_ERR_NETWORK : AUTH_OK;
}
static const char *sanitize_code(const char *body) {
    char raw[128];
    if (!json_field(body, "error", raw, sizeof(raw))) return "";
    static const char *const allowed[] = {
        "expired_token", "access_denied", "authorization_pending", "slow_down",
        "invalid_grant", "invalid_token", "invalid_request", "unauthorized_client"
    };
    for (size_t i = 0; i < sizeof(allowed) / sizeof(allowed[0]); i++)
        if (strcmp(raw, allowed[i]) == 0) return allowed[i];
    return "";
}

// ---- common token exchange and persistence
static int handle_tokens(const AuthCfg *c, const char *body, uint8_t *out, size_t cap, int held_lock) {
    Tokens t;
    memset(&t, 0, sizeof(t));
    char expires[32];
    int ok = json_field(body, "access_token", t.access, sizeof(t.access)) && *t.access && !has_ctrl(t.access);
    if (ok) {
        (void)json_field(body, "refresh_token", t.refresh, sizeof(t.refresh));
        (void)json_field(body, "id_token", t.id_token, sizeof(t.id_token));
        (void)json_field(body, "account_id", t.account, sizeof(t.account));
        if (!t.account[0] && t.id_token[0]) (void)account_from_jwt(t.id_token, t.account, sizeof(t.account));
        if (!t.account[0] && t.access[0]) (void)account_from_jwt(t.access, t.account, sizeof(t.account));
        if (json_field(body, "expires_in", expires, sizeof(expires))) {
            uint64_t sec = 0;
            if (parse_u64(expires, &sec) && sec > 0 && sec < 315360000u)
                t.expires_at = now_sec() + (int64_t)sec;
        }
        if (!t.expires_at && t.id_token[0]) (void)jwt_exp(t.id_token, &t.expires_at);
        if (!t.expires_at && t.access[0]) (void)jwt_exp(t.access, &t.expires_at);
    }
    Tokens prev;
    memset(&prev, 0, sizeof(prev));
    int lockfd = held_lock >= 0 ? held_lock : lock_store(c);
    if (lockfd < 0) { tokens_wipe(&t); result_error(out, cap, "could not lock credentials"); return AUTH_ERR_STORAGE; }
    (void)store_load(c, &prev);
    if (!t.account[0] && held_lock >= 0) put(t.account, sizeof(t.account), prev.account);
    if (!ok || has_ctrl(t.refresh) || has_ctrl(t.id_token) || has_ctrl(t.account) || !t.account[0]) {
        tokens_wipe(&t);
        tokens_wipe(&prev);
        if (held_lock < 0) unlock_store(lockfd);
        result_error(out, cap, ok ? "token response missing account id" : "invalid token response");
        return AUTH_ERR_PARSE;
    }
    {
        if (held_lock >= 0 && !t.refresh[0] && prev.refresh[0]) put(t.refresh, sizeof(t.refresh), prev.refresh);
        if (!t.account[0]) put(t.account, sizeof(t.account), prev.account);
        int saved = store_save(c, &t);
        if (held_lock < 0) unlock_store(lockfd);
        tokens_wipe(&prev);
        if (!saved) { tokens_wipe(&t); result_error(out, cap, "could not save credentials"); return AUTH_ERR_STORAGE; }
    }
    int res = result_ok(out, cap, t.access, t.account) ? AUTH_OK : AUTH_ERR_CONFIG;
    tokens_wipe(&t);
    return res;
}

// ---- in-flight flow state (secrets wiped on completion / cancel)
typedef struct {
    int active;
    char device_auth_id[256], user_code[128], verification_url[512];
    uint64_t interval_sec, start_ms, deadline_ms;
    char issuer[256], client_id[128];
} Flow;
static Flow g_flow;
static void flow_reset(void) {
    wipe(&g_flow, sizeof(g_flow));
}
void sys_auth_cancel(void) { flow_reset(); }
void sys_auth_wait(int32_t seconds) {
    if (seconds <= 0) return;
    struct timespec ts = { .tv_sec = seconds, .tv_nsec = 0 };
    while (nanosleep(&ts, &ts) != 0 && errno == EINTR) {}
}

static int auth_exchange(const AuthCfg *c, const char *code, const char *verifier,
                         const char *redirect, uint8_t *out, size_t cap) {
    char body[8192], url[320], ec[384], ea[3072], er[1536], ev[1536];
    if (!put(url, sizeof(url), c->issuer) || !url_append(url, sizeof(url), "/oauth/token", 12))
        { result_error(out, cap, "invalid issuer"); return AUTH_ERR_CONFIG; }
    if (sys_auth_encode_url((const uint8_t *)c->client_id, strlen(c->client_id), (uint8_t *)ec, sizeof(ec)) ||
        sys_auth_encode_url((const uint8_t *)code, strlen(code), (uint8_t *)ea, sizeof(ea)) ||
        sys_auth_encode_url((const uint8_t *)redirect, strlen(redirect), (uint8_t *)er, sizeof(er)) ||
        sys_auth_encode_url((const uint8_t *)verifier, strlen(verifier), (uint8_t *)ev, sizeof(ev))) {
        result_error(out, cap, "request too large"); return AUTH_ERR_CONFIG;
    }
    int n = snprintf(body, sizeof(body),
        "grant_type=authorization_code&client_id=%s&code=%s&redirect_uri=%s&code_verifier=%s",
        ec, ea, er, ev);
    wipe(ea, sizeof(ea)); wipe(ev, sizeof(ev));
    if (n <= 0 || (size_t)n >= sizeof(body)) { wipe(body, sizeof(body)); result_error(out, cap, "request too large"); return AUTH_ERR_CONFIG; }
    char *buf = malloc(AUTH_MAX_RESPONSE);
    if (!buf) { wipe(body, sizeof(body)); result_error(out, cap, "out of memory"); return AUTH_ERR_STORAGE; }
    Resp r = {buf, AUTH_MAX_RESPONSE, 0};
    int status = 0;
    int rc = http_post(c, url, "application/x-www-form-urlencoded", body, (size_t)n, &status, &r);
    wipe(body, sizeof(body));
    if (rc != AUTH_OK) { wipe(buf, AUTH_MAX_RESPONSE); free(buf); result_error(out, cap, "token endpoint unreachable"); return AUTH_ERR_NETWORK; }
    if (status != 200) {
        const char *err = sanitize_code(r.buf);
        char msg[128];
        snprintf(msg, sizeof(msg), "token exchange failed (HTTP %d%s%s)",
                 status, *err ? ": " : "", err);
        wipe(buf, AUTH_MAX_RESPONSE); free(buf);
        result_error(out, cap, msg); return AUTH_ERR_HTTP;
    }
    int res = handle_tokens(c, r.buf, out, cap, -1);
    wipe(buf, AUTH_MAX_RESPONSE);
    free(buf);
    return res;
}
int32_t sys_auth_exchange_code(const uint8_t *cfg, size_t n,
                               const uint8_t *code, size_t code_len,
                               const uint8_t *verifier, size_t verifier_len,
                               const uint8_t *redirect, size_t redirect_len,
                               uint8_t *out, size_t cap) {
    AuthCfg c;
    char cd[1024], ver[512], red[512];
    if (!cfg_parse(cfg, n, &c) || !out || cap < 16) return AUTH_ERR_CONFIG;
    if (!code || !code_len || code_len >= sizeof(cd) || !verifier || !verifier_len ||
        verifier_len >= sizeof(ver) || !redirect || !redirect_len || redirect_len >= sizeof(red)) {
        return result_error(out, cap, "invalid exchange parameters") ? AUTH_ERR_CONFIG : AUTH_ERR_CONFIG;
    }
    putn(cd, sizeof(cd), (const char *)code, code_len);
    putn(ver, sizeof(ver), (const char *)verifier, verifier_len);
    putn(red, sizeof(red), (const char *)redirect, redirect_len);
    int rc = auth_exchange(&c, cd, ver, red, out, cap);
    wipe(cd, sizeof(cd)); wipe(ver, sizeof(ver)); wipe(red, sizeof(red));
    return rc;
}

// ---- official device-authorization flow
int32_t sys_auth_device_begin(const uint8_t *cfg, size_t n, uint8_t *out, size_t cap) {
    AuthCfg c;
    if (!cfg_parse(cfg, n, &c) || !out || cap < 32) return AUTH_ERR_CONFIG;
    flow_reset();
    char url[320], body[512];
    if (!put(url, sizeof(url), c.issuer) || !url_append(url, sizeof(url), "/api/accounts/deviceauth/usercode", 33))
        return result_error(out, cap, "invalid issuer") ? AUTH_ERR_CONFIG : AUTH_ERR_CONFIG;
    int bl = snprintf(body, sizeof(body), "{\"client_id\":\"%s\"}", c.client_id);
    if (bl <= 0 || (size_t)bl >= sizeof(body)) return AUTH_ERR_CONFIG;
    char *buf = malloc(AUTH_MAX_RESPONSE);
    if (!buf) return result_error(out, cap, "out of memory") ? AUTH_ERR_STORAGE : AUTH_ERR_STORAGE;
    Resp r = {buf, AUTH_MAX_RESPONSE, 0};
    int status = 0;
    int rc = http_post(&c, url, "application/json", body, (size_t)bl, &status, &r);
    wipe(body, sizeof(body));
    if (rc != AUTH_OK) { wipe(buf, AUTH_MAX_RESPONSE); free(buf); return result_error(out, cap, "device authorization endpoint unreachable") ? AUTH_ERR_NETWORK : AUTH_ERR_NETWORK; }
    if (status != 200) {
        char msg[128];
        snprintf(msg, sizeof(msg), "device code login is not enabled (HTTP %d)", status);
        wipe(buf, AUTH_MAX_RESPONSE); free(buf);
        return result_error(out, cap, msg) ? AUTH_ERR_UNSUPPORTED : AUTH_ERR_UNSUPPORTED;
    }
    char aid[256], code[128], iv[32], vurl[512];
    int ok = json_field(r.buf, "device_auth_id", aid, sizeof(aid)) && *aid && !has_ctrl(aid) &&
             json_field(r.buf, "user_code", code, sizeof(code)) && *code && !has_ctrl(code);
    if (!ok) { wipe(buf, AUTH_MAX_RESPONSE); free(buf); return result_error(out, cap, "invalid device authorization response") ? AUTH_ERR_PARSE : AUTH_ERR_PARSE; }
    if (!json_field(r.buf, "interval", iv, sizeof(iv)) || !parse_u64(iv, &g_flow.interval_sec) || g_flow.interval_sec == 0)
        g_flow.interval_sec = 5;
    if (g_flow.interval_sec > 30) g_flow.interval_sec = 30;
    /* Do not direct a user to an untrusted URL supplied in a response. */
    if (!put(vurl, sizeof(vurl), c.issuer) || !url_append(vurl, sizeof(vurl), "/codex/device", 13)) {
        wipe(buf, AUTH_MAX_RESPONSE); free(buf); return AUTH_ERR_CONFIG;
    }
    wipe(buf, AUTH_MAX_RESPONSE);
    free(buf);
    put(g_flow.device_auth_id, sizeof(g_flow.device_auth_id), aid);
    put(g_flow.user_code, sizeof(g_flow.user_code), code);
    put(g_flow.verification_url, sizeof(g_flow.verification_url), vurl);
    put(g_flow.issuer, sizeof(g_flow.issuer), c.issuer);
    put(g_flow.client_id, sizeof(g_flow.client_id), c.client_id);
    g_flow.start_ms = now_ms();
    g_flow.deadline_ms = g_flow.start_ms + (c.timeout_ms ? c.timeout_ms : 900000u);
    g_flow.active = 1;
    wipe(aid, sizeof(aid)); wipe(code, sizeof(code));
    size_t cl = strlen(g_flow.user_code), ul = strlen(g_flow.verification_url);
    char ivs[24];
    digits_u64(g_flow.interval_sec, ivs, sizeof(ivs));
    if (cl + ul + strlen(ivs) + 5 > cap) { flow_reset(); return result_error(out, cap, "output buffer too small") ? AUTH_ERR_CONFIG : AUTH_ERR_CONFIG; }
    memcpy(out, g_flow.user_code, cl); out[cl] = 0;
    memcpy(out + cl + 1, g_flow.verification_url, ul); out[cl + 1 + ul] = 0;
    put((char *)out + cl + ul + 2, cap - cl - ul - 2, ivs);
    out[cl + ul + 3 + strlen(ivs)] = 0;  // empty message field
    return AUTH_OK;
}
int32_t sys_auth_device_poll(const uint8_t *cfg, size_t n, uint8_t *out, size_t cap) {
    AuthCfg c;
    if (!cfg_parse(cfg, n, &c) || !out || cap < 16) return AUTH_ERR_CONFIG;
    if (g_flow.active != 1) return result_error(out, cap, "device login was not started") ? AUTH_ERR_LOGIN_REQUIRED : AUTH_ERR_LOGIN_REQUIRED;
    if (now_ms() >= g_flow.deadline_ms) {
        flow_reset();
        return result_error(out, cap, "device login timed out") ? AUTH_ERR_TIMEOUT : AUTH_ERR_TIMEOUT;
    }
    char url[320], body[1024], qa[768], qu[384];
    if (!put(url, sizeof(url), g_flow.issuer) || !url_append(url, sizeof(url), "/api/accounts/deviceauth/token", sizeof("/api/accounts/deviceauth/token") - 1))
        return AUTH_ERR_CONFIG;
    if (!json_quote(g_flow.device_auth_id, qa, sizeof(qa)) ||
        !json_quote(g_flow.user_code, qu, sizeof(qu))) return AUTH_ERR_PARSE;
    int bl = snprintf(body, sizeof(body), "{\"device_auth_id\":%s,\"user_code\":%s}", qa, qu);
    wipe(qa, sizeof(qa)); wipe(qu, sizeof(qu));
    if (bl <= 0 || (size_t)bl >= sizeof(body)) return AUTH_ERR_CONFIG;
    char *buf = malloc(AUTH_MAX_RESPONSE);
    if (!buf) return AUTH_ERR_STORAGE;
    Resp r = {buf, AUTH_MAX_RESPONSE, 0};
    int status = 0;
    int rc = http_post(&c, url, "application/json", body, (size_t)bl, &status, &r);
    wipe(body, sizeof(body));
    if (rc != AUTH_OK) { wipe(buf, AUTH_MAX_RESPONSE); free(buf); return result_error(out, cap, "device token endpoint unreachable") ? AUTH_ERR_NETWORK : AUTH_ERR_NETWORK; }
    if (status == 403 || status == 404 || status == 400) {
        const char *err = sanitize_code(r.buf);
        wipe(buf, AUTH_MAX_RESPONSE); free(buf);
        if (strcmp(err, "expired_token") == 0 || strcmp(err, "access_denied") == 0) {
            flow_reset();
            return result_error(out, cap, "device authorization denied or expired") ? AUTH_ERR_LOGIN_REQUIRED : AUTH_ERR_LOGIN_REQUIRED;
        }
        if (status == 400 && strcmp(err, "authorization_pending") != 0 && strcmp(err, "slow_down") != 0) {
            flow_reset();
            return result_error(out, cap, "device authorization rejected") ? AUTH_ERR_HTTP : AUTH_ERR_HTTP;
        }
        return result_error(out, cap, "waiting for approval") ? AUTH_PENDING : AUTH_PENDING;
    }
    if (status != 200) {
        char msg[128];
        snprintf(msg, sizeof(msg), "device authorization failed (HTTP %d)", status);
        wipe(buf, AUTH_MAX_RESPONSE); free(buf);
        flow_reset();
        return result_error(out, cap, msg) ? AUTH_ERR_HTTP : AUTH_ERR_HTTP;
    }
    char code[1024], chal[128], ver[256], red[512];
    int ok = json_field(r.buf, "authorization_code", code, sizeof(code)) && *code && !has_ctrl(code) &&
             json_field(r.buf, "code_challenge", chal, sizeof(chal)) && *chal &&
             json_field(r.buf, "code_verifier", ver, sizeof(ver)) && *ver && !has_ctrl(ver);
    wipe(buf, AUTH_MAX_RESPONSE);
    free(buf);
    if (!ok) { wipe(code, sizeof(code)); wipe(ver, sizeof(ver)); flow_reset(); return result_error(out, cap, "invalid device authorization response") ? AUTH_ERR_PARSE : AUTH_ERR_PARSE; }
    uint8_t expect[64];
    int res = sys_auth_challenge((const uint8_t *)ver, strlen(ver), expect, sizeof(expect));
    if (res != AUTH_OK || strcmp((const char *)expect, chal) != 0) {
        wipe(code, sizeof(code)); wipe(ver, sizeof(ver)); wipe(expect, sizeof(expect)); flow_reset();
        return result_error(out, cap, "device PKCE challenge mismatch") ? AUTH_ERR_STATE : AUTH_ERR_STATE;
    }
    wipe(expect, sizeof(expect));
    put(red, sizeof(red), g_flow.issuer);
    url_append(red, sizeof(red), "/deviceauth/callback", 20);
    res = auth_exchange(&c, code, ver, red, out, cap);
    wipe(code, sizeof(code)); wipe(ver, sizeof(ver));
    if (res == AUTH_OK) flow_reset();
    return res;
}

// ---- refresh / prepare / logout / deliberate import
static int do_refresh(const AuthCfg *c, uint8_t *out, size_t cap, int only_if_expired) {
    Tokens t;
    memset(&t, 0, sizeof(t));
    int lockfd = lock_store(c);
    if (lockfd < 0 || !store_load(c, &t) || !t.refresh[0]) {
        unlock_store(lockfd);
        tokens_wipe(&t);
        return result_error(out, cap, "not logged in") ? AUTH_ERR_LOGIN_REQUIRED : AUTH_ERR_LOGIN_REQUIRED;
    }
    if (only_if_expired && (t.expires_at == 0 || t.expires_at > now_sec() + AUTH_EXPIRY_SKEW)) {
        int res = result_ok(out, cap, t.access, t.account) ? AUTH_OK : AUTH_ERR_CONFIG;
        tokens_wipe(&t); unlock_store(lockfd); return res;
    }
    char url[320], body[32768], client[384], refresh[16384];
    if (!put(url, sizeof(url), c->issuer) || !url_append(url, sizeof(url), "/oauth/token", 12)) {
        unlock_store(lockfd); tokens_wipe(&t); return AUTH_ERR_CONFIG;
    }
    if (!json_quote(c->client_id, client, sizeof(client)) || !json_quote(t.refresh, refresh, sizeof(refresh))) {
        tokens_wipe(&t); unlock_store(lockfd); return AUTH_ERR_CONFIG;
    }
    int bl = snprintf(body, sizeof(body), "{\"grant_type\":\"refresh_token\",\"client_id\":%s,\"refresh_token\":%s}",
                      client, refresh);
    wipe(refresh, sizeof(refresh));
    if (bl <= 0 || (size_t)bl >= sizeof(body)) { wipe(body, sizeof(body)); tokens_wipe(&t); unlock_store(lockfd); return AUTH_ERR_CONFIG; }
    char *buf = malloc(AUTH_MAX_RESPONSE);
    if (!buf) { wipe(body, sizeof(body)); tokens_wipe(&t); unlock_store(lockfd); return AUTH_ERR_STORAGE; }
    Resp r = {buf, AUTH_MAX_RESPONSE, 0};
    int status = 0;
    int rc = http_post(c, url, "application/json", body, (size_t)bl, &status, &r);
    wipe(body, sizeof(body));
    tokens_wipe(&t);
    if (rc != AUTH_OK) { wipe(buf, AUTH_MAX_RESPONSE); free(buf); unlock_store(lockfd); return result_error(out, cap, "token refresh endpoint unreachable") ? AUTH_ERR_NETWORK : AUTH_ERR_NETWORK; }
    if (status != 200) {
        const char *err = sanitize_code(r.buf);
        char msg[128];
        snprintf(msg, sizeof(msg), "token refresh failed (HTTP %d%s%s)", status, *err ? ": " : "", err);
        wipe(buf, AUTH_MAX_RESPONSE); free(buf);
        int code = (status == 400 && (strcmp(err, "invalid_grant") == 0 ||
                    strcmp(err, "invalid_token") == 0 || strcmp(err, "unauthorized_client") == 0))
                   ? AUTH_ERR_LOGIN_REQUIRED : AUTH_ERR_HTTP;
        unlock_store(lockfd);
        return result_error(out, cap, msg) ? code : code;
    }
    int res = handle_tokens(c, r.buf, out, cap, lockfd);
    unlock_store(lockfd);
    wipe(buf, AUTH_MAX_RESPONSE);
    free(buf);
    return res;
}
int32_t sys_auth_refresh(const uint8_t *cfg, size_t n, uint8_t *out, size_t cap) {
    AuthCfg c;
    if (!cfg_parse(cfg, n, &c) || !out || cap < 16) return AUTH_ERR_CONFIG;
    return do_refresh(&c, out, cap, 0);
}
int32_t sys_auth_prepare(const uint8_t *cfg, size_t n, uint8_t *out, size_t cap) {
    AuthCfg c;
    if (!cfg_parse(cfg, n, &c) || !out || cap < 16) return AUTH_ERR_CONFIG;
    Tokens t;
    memset(&t, 0, sizeof(t));
    int lockfd = lock_store(&c);
    int loaded = lockfd >= 0 && store_load(&c, &t);
    unlock_store(lockfd);
    if (!loaded) {
        tokens_wipe(&t);
        return result_error(out, cap, "not logged in") ? AUTH_ERR_LOGIN_REQUIRED : AUTH_ERR_LOGIN_REQUIRED;
    }
    int fresh = t.expires_at == 0 || t.expires_at > now_sec() + AUTH_EXPIRY_SKEW;
    if (fresh) {
        int res = result_ok(out, cap, t.access, t.account) ? AUTH_OK : AUTH_ERR_CONFIG;
        tokens_wipe(&t);
        return res;
    }
    tokens_wipe(&t);
    return do_refresh(&c, out, cap, 1);
}
int32_t sys_auth_logout(const uint8_t *cfg, size_t n) {
    AuthCfg c;
    if (!cfg_parse(cfg, n, &c)) return AUTH_ERR_CONFIG;
    Tokens t;
    memset(&t, 0, sizeof(t));
    int lockfd = lock_store(&c);
    if (lockfd < 0) return AUTH_ERR_STORAGE;
    char path[AUTH_MAX_PATH + 32];
    int removed = store_path(&c, path, sizeof(path)) && (unlink(path) == 0 || errno == ENOENT);
    unlock_store(lockfd);
    tokens_wipe(&t);
    return removed ? AUTH_OK : AUTH_ERR_STORAGE;
}
int32_t sys_auth_import(const uint8_t *cfg, size_t n,
                        const uint8_t *src, size_t src_len,
                        uint8_t *out, size_t cap) {
    AuthCfg c;
    if (!cfg_parse(cfg, n, &c) || !out || cap < 16) return AUTH_ERR_CONFIG;
    char path[AUTH_MAX_PATH + 32], body[AUTH_MAX_RESPONSE + 1];
    struct stat st;
    if (src && src_len) {
        if (!putn(path, sizeof(path), (const char *)src, src_len) || has_ctrl(path)) return AUTH_ERR_CONFIG;
    } else {
        const char *home = getenv("HOME");
        if (!home || !*home || !put(path, sizeof(path), home) ||
            !url_append(path, sizeof(path), "/.codex/auth.json", 17)) return AUTH_ERR_CONFIG;
    }
    // Never follow symlinks or read a world/group-readable Codex cache.
    if (!check_private_file(path, &st) || st.st_size <= 0 || st.st_size > AUTH_MAX_RESPONSE)
        return result_error(out, cap, "Codex auth cache is missing or not private") ? AUTH_ERR_STORAGE : AUTH_ERR_STORAGE;
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return result_error(out, cap, "could not read Codex auth cache") ? AUTH_ERR_STORAGE : AUTH_ERR_STORAGE;
    struct stat opened;
    if (fstat(fd, &opened) != 0 || !S_ISREG(opened.st_mode) ||
        opened.st_uid != geteuid() || (opened.st_mode & 0077) ||
        opened.st_ino != st.st_ino || opened.st_dev != st.st_dev ||
        opened.st_size != st.st_size) {
        close(fd);
        return result_error(out, cap, "Codex auth cache changed") ? AUTH_ERR_STORAGE : AUTH_ERR_STORAGE;
    }
    size_t got = 0;
    while (got < (size_t)st.st_size) {
        ssize_t r = read(fd, body + got, (size_t)st.st_size - got);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) break;
        got += (size_t)r;
    }
    close(fd);
    if (got != (size_t)st.st_size) { wipe(body, sizeof(body)); return AUTH_ERR_STORAGE; }
    body[got] = 0;
    Tokens t;
    memset(&t, 0, sizeof(t));
    int ok = json_field(body, "tokens.access_token", t.access, sizeof(t.access)) && *t.access && !has_ctrl(t.access);
    if (ok) {
        (void)json_field(body, "tokens.refresh_token", t.refresh, sizeof(t.refresh));
        (void)json_field(body, "tokens.id_token", t.id_token, sizeof(t.id_token));
        (void)json_field(body, "tokens.account_id", t.account, sizeof(t.account));
        if (!t.account[0] && t.id_token[0]) (void)account_from_jwt(t.id_token, t.account, sizeof(t.account));
        if (!t.account[0] && t.access[0]) (void)account_from_jwt(t.access, t.account, sizeof(t.account));
        if (t.id_token[0]) (void)jwt_exp(t.id_token, &t.expires_at);
        else if (t.access[0]) (void)jwt_exp(t.access, &t.expires_at);
    }
    wipe(body, sizeof(body));
    // Reject API keys and non-ChatGPT caches; require a usable ChatGPT account id.
    if (!ok || !t.account[0] || strncmp(t.access, "sk-", 3) == 0 ||
        (strchr(t.access, '.') == NULL && !c.test)) {
        tokens_wipe(&t);
        return result_error(out, cap, "Codex auth cache has no ChatGPT OAuth tokens") ? AUTH_ERR_PARSE : AUTH_ERR_PARSE;
    }
    int lockfd = lock_store(&c);
    int saved = lockfd >= 0 && store_save(&c, &t);
    unlock_store(lockfd);
    int res = saved ? (result_ok(out, cap, t.access, t.account) ? AUTH_OK : AUTH_ERR_CONFIG)
                    : (result_error(out, cap, "could not save imported credentials") ? AUTH_ERR_STORAGE : AUTH_ERR_STORAGE);
    tokens_wipe(&t);
    return res;
}

// The worker is the sole owner of g_flow while running. Cancel only marks the
// job; in particular it never clears flow state or removes a worker's files.
#define JOB_OUT_SIZE 16384
static struct {
    pthread_mutex_t mutex;
    int running, cancelled, ready, rc, kind, begun, staged;
    char dir[AUTH_MAX_PATH];
    uint8_t result[JOB_OUT_SIZE];
} job = { .mutex = PTHREAD_MUTEX_INITIALIZER };

static void job_cleanup(void) {
    if (job.dir[0]) {
        AuthCfg c;
        memset(&c, 0, sizeof(c));
        put(c.dir, sizeof(c.dir), job.dir);
        char path[AUTH_MAX_PATH + 32];
        if (store_path(&c, path, sizeof(path))) unlink(path);
        if (lock_path(&c, path, sizeof(path))) unlink(path);
        rmdir(job.dir);
    }
    wipe(job.dir, sizeof(job.dir));
    wipe(job.result, sizeof(job.result));
    job.ready = job.begun = job.staged = 0;
    flow_reset();
}

static void *job_worker(void *unused) {
    (void)unused;
    uint8_t out[JOB_OUT_SIZE] = {0};
    uint8_t cfg[AUTH_MAX_PATH + 4] = {0};
    size_t n = strlen(job.dir);
    memcpy(cfg + 3, job.dir, n);
    int kind = job.kind;
    int rc = kind == 1 ? sys_auth_device_begin(cfg, n + 4, out, sizeof(out))
                       : sys_auth_device_poll(cfg, n + 4, out, sizeof(out));
    pthread_mutex_lock(&job.mutex);
    if (job.cancelled) {
        job_cleanup();
    } else {
        if (rc != AUTH_OK && rc != AUTH_PENDING && !out[2])
            result_error(out, sizeof(out), "ChatGPT authentication failed");
        memcpy(job.result, out, sizeof(out));
        job.rc = rc;
        job.ready = 1;
        if (kind == 1 && rc == AUTH_OK) job.begun = 1;
        if (kind == 2 && rc == AUTH_OK) job.staged = 1;
    }
    wipe(out, sizeof(out));
    job.running = 0;
    pthread_mutex_unlock(&job.mutex);
    return NULL;
}

int32_t sys_auth_job_start(int32_t kind, uint8_t *out, size_t cap) {
    if (!out || cap < 64) return AUTH_ERR_CONFIG;
    pthread_mutex_lock(&job.mutex);
    int rc = AUTH_ERR_STATE;
    const char *error = "ChatGPT login is busy";
    if (job.running || job.ready) goto done;
    if (kind == 1) {
        job_cleanup();
        AuthCfg c;
        error = "Could not create private login directory";
        if (!cfg_parse(NULL, 0, &c) || !ensure_dir(c.dir) ||
            snprintf(job.dir, sizeof(job.dir), "%s/.oauth-XXXXXX", c.dir) >= (int)sizeof(job.dir) ||
            !mkdtemp(job.dir)) {
            job.dir[0] = 0;
            rc = AUTH_ERR_STORAGE;
            goto done;
        }
    } else if (kind != 2 || !job.begun || job.staged) {
        error = "ChatGPT login was not started";
        goto done;
    }
    job.kind = kind;
    job.cancelled = 0;
    job.running = 1;
    pthread_t thread;
    pthread_attr_t attr;
    if (pthread_attr_init(&attr) != 0) {
        job.running = 0;
        job_cleanup();
        error = "Could not start login worker";
        goto done;
    }
    int err = pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    if (!err) err = pthread_create(&thread, &attr, job_worker, NULL);
    pthread_attr_destroy(&attr);
    if (err) {
        job.running = 0;
        job_cleanup();
        error = "Could not start login worker";
        goto done;
    }
    rc = AUTH_OK;
done:
    if (rc != AUTH_OK) result_error(out, cap, error);
    pthread_mutex_unlock(&job.mutex);
    return rc;
}

int32_t sys_auth_job_result(uint8_t *out, size_t cap) {
    if (!out || cap < JOB_OUT_SIZE) return AUTH_ERR_CONFIG;
    pthread_mutex_lock(&job.mutex);
    int rc = 1;
    if (job.ready) {
        memcpy(out, job.result, JOB_OUT_SIZE);
        wipe(job.result, sizeof(job.result));
        job.ready = 0;
        rc = job.rc;
    }
    pthread_mutex_unlock(&job.mutex);
    return rc;
}

void sys_auth_job_cancel(void) {
    pthread_mutex_lock(&job.mutex);
    job.cancelled = 1;
    if (!job.running) job_cleanup();
    pthread_mutex_unlock(&job.mutex);
}

int32_t sys_auth_job_commit(uint8_t *out, size_t cap) {
    if (!out || cap < 64) return AUTH_ERR_CONFIG;
    pthread_mutex_lock(&job.mutex);
    int rc = AUTH_ERR_STATE;
    if (job.running || job.ready || !job.staged) {
        result_error(out, cap, "No completed ChatGPT login to save");
    } else {
        AuthCfg real, stage;
        Tokens tokens;
        memset(&tokens, 0, sizeof(tokens));
        memset(&stage, 0, sizeof(stage));
        put(stage.dir, sizeof(stage.dir), job.dir);
        int ok = cfg_parse(NULL, 0, &real) && store_load(&stage, &tokens);
        int fd = ok ? lock_store(&real) : -1;
        ok = fd >= 0 && store_save(&real, &tokens);
        unlock_store(fd);
        tokens_wipe(&tokens);
        if (ok) { job_cleanup(); rc = AUTH_OK; }
        else {
            result_error(out, cap, "Could not save ChatGPT credentials");
            rc = AUTH_ERR_STORAGE;
        }
    }
    pthread_mutex_unlock(&job.mutex);
    return rc;
}

int32_t sys_auth_open_url(const uint8_t *url, size_t len) {
    if (!url || !len || len >= 2048) return AUTH_ERR_CONFIG;
    char text[2048];
    memcpy(text, url, len); text[len] = 0;
    if (strlen(text) != len || has_ctrl(text) ||
        (strncmp(text, "https://", 8) && strncmp(text, "http://", 7)))
        return AUTH_ERR_CONFIG;
    int pipefd[2];
    if (pipe(pipefd) != 0) return AUTH_ERR_UNSUPPORTED;
    if (fcntl(pipefd[1], F_SETFD, FD_CLOEXEC) != 0) {
        close(pipefd[0]); close(pipefd[1]); return AUTH_ERR_UNSUPPORTED;
    }
    pid_t p = fork();
    if (p < 0) { close(pipefd[0]); close(pipefd[1]); return AUTH_ERR_UNSUPPORTED; }
    if (p == 0) {
        close(pipefd[0]);
        pid_t child = fork();
        if (child < 0) { (void)write(pipefd[1], "x", 1); _exit(1); }
        if (child > 0) _exit(0);
        (void)setsid();
#ifdef __APPLE__
        execlp("open", "open", text, (char *)NULL);
#else
        execlp("xdg-open", "xdg-open", text, (char *)NULL);
#endif
        (void)write(pipefd[1], "x", 1);
        _exit(127);
    }
    close(pipefd[1]);
    int status;
    pid_t waited;
    do { waited = waitpid(p, &status, 0); } while (waited < 0 && errno == EINTR);
    char error;
    ssize_t nread;
    do { nread = read(pipefd[0], &error, 1); } while (nread < 0 && errno == EINTR);
    close(pipefd[0]);
    return waited == p && WIFEXITED(status) && WEXITSTATUS(status) == 0 && nread == 0
        ? AUTH_OK : AUTH_ERR_UNSUPPORTED;
}

#ifdef AUTH_SELFTEST
// Self-contained local-fixture test harness; no real credentials or user interaction.
#include <arpa/inet.h>
static volatile int g_stop;
typedef struct {
    int fd;
    int mode;  // 0 = pending once, 1 = always pending, 2 = immediate approve
    int polls, exchanges, refreshes, code_ok, state_ok, bad_pkce;
    char challenge[128], verifier[128], code[64];
    char last_refresh[128];
} Fixture;
static void fx_send(int fd, int status, const char *ct, const char *fmt, ...) {
    char body[4096], hdr[256];
    va_list ap;
    va_start(ap, fmt);
    int bl = vsnprintf(body, sizeof(body), fmt, ap);
    va_end(ap);
    if (bl <= 0 || (size_t)bl >= sizeof(body)) return;
    int n = snprintf(hdr, sizeof(hdr),
        "HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %d\r\nConnection: close\r\n\r\n",
        status, status == 200 ? "OK" : status == 403 ? "Forbidden" : "Bad Request", ct, bl);
    (void)write_all_fd(fd, hdr, (size_t)n);
    (void)write_all_fd(fd, body, (size_t)bl);
}
static size_t cfg_build(char *dst, size_t cap, const char *issuer, const char *cid,
                        const char *port, const char *dir, const char *timeout, const char *test) {
    const char *f[6] = {issuer, cid, port, dir, timeout, test};
    size_t at = 0;
    for (int i = 0; i < 6; i++) {
        size_t n = f[i] ? strlen(f[i]) : 0;
        if (at + n + 1 > cap) return 0;
        if (n) memcpy(dst + at, f[i], n);
        at += n;
        dst[at++] = 0;
    }
    return at;
}
static const char *TEST_JWT =
    "eyJhbGciOiJub25lIn0."
    "eyJodHRwczovL2FwaS5vcGVuYWkuY29tL2F1dGgiOnsiY2hhdGdwdF9hY2NvdW50X2lkIjoiYWNjdC1maXh0dXJlIn19."
    "sig";
static void *fx_serve(void *arg) {
    Fixture *f = arg;
    char buf[16384];
    while (!g_stop) {
        struct pollfd p = {.fd = f->fd, .events = POLLIN};
        if (poll(&p, 1, 100) <= 0) continue;
        int c = accept(f->fd, NULL, NULL);
        if (c < 0) continue;
        size_t got = 0;
        for (;;) {
            struct pollfd cp = {.fd = c, .events = POLLIN};
            if (poll(&cp, 1, 1000) <= 0) break;
            ssize_t r = read(c, buf + got, sizeof(buf) - 1 - got);
            if (r <= 0) break;
            got += (size_t)r;
            buf[got] = 0;
            char *hend = strstr(buf, "\r\n\r\n");
            if (!hend) continue;
            size_t hlen = (size_t)(hend - buf) + 4;
            size_t clen = 0;
            char *cl = strcasestr(buf, "content-length:");
            if (cl) clen = strtoul(cl + 15, NULL, 10);
            if (got < hlen + clen) continue;
            char *body = buf + hlen;
            char req[256], path[256];
            sscanf(buf, "%255s %255s", req, path);
            if (strcmp(path, "/api/accounts/deviceauth/usercode") == 0) {
                fx_send(c, 200, "application/json",
                    "{\"device_auth_id\":\"dev-1\",\"user_code\":\"ABCD-EFGH\",\"interval\":\"1\"}");
            } else if (strcmp(path, "/api/accounts/deviceauth/token") == 0) {
                f->polls++;
                if (f->mode == 1 || (f->mode == 0 && f->polls == 1))
                    fx_send(c, 403, "application/json", "{\"error\":\"authorization_pending\"}");
                else if (f->mode == 2)
                    fx_send(c, 403, "application/json", "{\"error\":\"access_denied\"}");
                else if (f->mode == 3)
                    fx_send(c, 403, "application/json", "{\"error\":\"expired_token\"}");
                else if (f->mode == 4)
                    fx_send(c, 200, "application/json", "{\"unrelated\":[\"long string that must never hang\"],\"authorization_code\":");
                else
                    fx_send(c, 200, "application/json",
                        "{\"authorization_code\":\"auth-code-1\",\"code_challenge\":\"%s\",\"code_verifier\":\"%s\"}",
                        f->challenge, f->verifier);
            } else if (strcmp(path, "/oauth/token") == 0) {
                char grant[64], cv[256], rt[256], cid[128];
                int is_json = (strstr(body, "\"grant_type\"") != NULL);
                if (is_json) {
                    (void)json_field(body, "grant_type", grant, sizeof(grant));
                    (void)json_field(body, "refresh_token", rt, sizeof(rt));
                    (void)json_field(body, "client_id", cid, sizeof(cid));
                } else {
                    (void)query_param(body, "grant_type", grant, sizeof(grant));
                    (void)query_param(body, "code_verifier", cv, sizeof(cv));
                    (void)query_param(body, "client_id", cid, sizeof(cid));
                }
                if (strcmp(cid, AUTH_CLIENT_ID) != 0) f->code_ok = 0;
                if (strcmp(grant, "authorization_code") == 0) {
                    if (strcmp(cv, f->verifier) != 0 || f->bad_pkce) f->code_ok = 0;
                    else f->code_ok = 1;
                    f->exchanges++;
                    if (f->mode == 6) usleep(800000);
                    if (f->mode == 5) fx_send(c, 400, "application/json", "{\"error\":\"invalid_grant\"}");
                    else fx_send(c, 200, "application/json",
                        "{\"access_token\":\"access-first\",\"refresh_token\":\"refresh-first\","
                        "\"id_token\":\"%s\",\"expires_in\":3600}", TEST_JWT);
                } else if (strcmp(grant, "refresh_token") == 0) {
                    if (strcmp(rt, "refresh-first") != 0) f->refreshes = -1;
                    else f->refreshes++;
                    put(f->last_refresh, sizeof(f->last_refresh), rt);
                    fx_send(c, 200, "application/json",
                        "{\"access_token\":\"access-second\",\"refresh_token\":\"refresh-second\","
                        "\"id_token\":\"%s\",\"expires_in\":3600}", TEST_JWT);
                } else {
                    fx_send(c, 400, "application/json", "{\"error\":\"unsupported_grant_type\"}");
                }
            } else if (strcmp(path, "/oauth/revoke") == 0) {
                fx_send(c, 200, "application/json", "{}");
            } else {
                fx_send(c, 404, "text/plain", "not found");
            }
            close(c);
            break;
        }
    }
    return NULL;
}
#define CHECK(cond, label) do { if (!(cond)) { fprintf(stderr, "FAIL: %s\n", label); exit(1); } printf("ok: %s\n", label); } while (0)
static int field(const uint8_t *out, int idx, char *dst, size_t cap) {
    const uint8_t *p = out;
    for (int i = 0; i < idx; i++) {
        p += strlen((const char *)p) + 1;
        if (!*p && i + 1 < idx) { /* empty */ }
    }
    return put(dst, cap, (const char *)p);
}
static int await_job(uint8_t *out) {
    for (int i = 0; i < 500; i++) {
        int rc = sys_auth_job_result(out, JOB_OUT_SIZE);
        if (rc != 1) return rc;
        usleep(10000);
    }
    return 1;
}
int main(void) {
    signal(SIGPIPE, SIG_IGN);
    char quoted[32];
    CHECK(json_quote("a\b", quoted, sizeof(quoted)) && strcmp(quoted, "\"a\\u0008\"") == 0,
          "JSON control escaping uses four hexadecimal digits");
    // RFC 7636 PKCE test vector.
    char chal[64];
    CHECK(sys_auth_challenge((const uint8_t *)"dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk", 43,
                             (uint8_t *)chal, sizeof(chal)) == AUTH_OK &&
          strcmp(chal, "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM") == 0, "PKCE S256 RFC 7636 vector");
    char v1[128], c1[64], v2[128], c2[64];
    CHECK(sys_auth_pkce((uint8_t *)v1, sizeof(v1), (uint8_t *)c1, sizeof(c1)) == AUTH_OK &&
          sys_auth_pkce((uint8_t *)v2, sizeof(v2), (uint8_t *)c2, sizeof(c2)) == AUTH_OK &&
          strlen(v1) == 86 && strlen(c1) == 43 &&
          sys_auth_challenge((const uint8_t *)v1, strlen(v1), (uint8_t *)chal, sizeof(chal)) == AUTH_OK &&
          strcmp(chal, c1) == 0 && strcmp(v1, v2) != 0, "OS-random PKCE verifier and challenge");
    uint8_t out[16384];
    CHECK(sys_auth_encode_url((const uint8_t *)"", 0, out, 0) == AUTH_ERR_CONFIG,
          "URL encoding rejects zero-capacity output");
    char cfg[1024], f0[4096], f1[1024], f2[64], msg[256];
    // Non-test mode refuses non-https issuer and custom client id.
#ifndef AUTH_TEST_BUILD
    static const char bad_http[] = "http://127.0.0.1:1\0\0\0\0\0";
    static const char bad_cid[] = "\0app_fake_client\0";
    CHECK(cfg_parse((const uint8_t *)bad_http, sizeof(bad_http) - 1, &(AuthCfg){0}) == 0,
          "plain HTTP issuer refused outside test mode");
    CHECK(cfg_parse((const uint8_t *)bad_cid, sizeof(bad_cid) - 1, &(AuthCfg){0}) == 0,
          "custom client id refused outside test mode");
#else
    static const char bad_https[] = "http://example.com\0\0\0\0\0test";
    CHECK(cfg_parse((const uint8_t *)bad_https, sizeof(bad_https) - 1, &(AuthCfg){0}) == 0,
          "test build still refuses non-loopback HTTP issuer");
    static const char bad_remote_tls[] = "https://example.com";
    CHECK(cfg_parse((const uint8_t *)bad_remote_tls, sizeof(bad_remote_tls) - 1, &(AuthCfg){0}) == 0,
          "test build refuses remote HTTPS override");
#endif
    // Config with empty fields -> defaults.
    AuthCfg def;
    CHECK(cfg_parse((const uint8_t *)"\0", 1, &def) && strcmp(def.issuer, AUTH_ISSUER) == 0 &&
          strcmp(def.client_id, AUTH_CLIENT_ID) == 0,
          "official issuer and client id defaults");

    char dir[] = "/tmp/opencode/auth-selftest.XXXXXX";
    CHECK(mkdtemp(dir) != NULL, "temporary credential directory");
    Fixture fx;
    memset(&fx, 0, sizeof(fx));
    fx.fd = -1; fx.code_ok = -1;
    struct sockaddr_in sa = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    fx.fd = socket(AF_INET, SOCK_STREAM, 0);
    CHECK(bind(fx.fd, (struct sockaddr *)&sa, sizeof(sa)) == 0 && listen(fx.fd, 16) == 0, "local fixture listener");
    socklen_t slen = sizeof(sa);
    CHECK(getsockname(fx.fd, (struct sockaddr *)&sa, &slen) == 0, "local fixture port");
    int port = ntohs(sa.sin_port);
    char issuer[128];
    snprintf(issuer, sizeof(issuer), "http://127.0.0.1:%d", port);
    size_t cfg_len = cfg_build(cfg, sizeof(cfg), issuer, AUTH_CLIENT_ID, "", dir, "", "test");
    CHECK(cfg_len > 0, "build test config");
    snprintf(fx.challenge, sizeof(fx.challenge), "%s", c1);
    snprintf(fx.verifier, sizeof(fx.verifier), "%s", v1);
    snprintf(fx.code, sizeof(fx.code), "fixture-code");
    pthread_t tid;
    CHECK(pthread_create(&tid, NULL, fx_serve, &fx) == 0, "fixture server thread");

    // Storage starts empty; prepare never silently reads Codex cache.
    CHECK(sys_auth_prepare((const uint8_t *)cfg, cfg_len, out, sizeof(out)) == AUTH_ERR_LOGIN_REQUIRED,
          "prepare with no credentials requires login");
    char codex_path[512], codex_json[4096];
    snprintf(codex_path, sizeof(codex_path), "%s/codex-cache.json", dir);
    snprintf(codex_json, sizeof(codex_json),
        "{\"tokens\":{\"access_token\":\"imported-key\",\"refresh_token\":\"imported-refresh\","
        "\"id_token\":\"%s\",\"account_id\":\"acct-imported\"}}", TEST_JWT);
    int cfd = open(codex_path, O_CREAT | O_WRONLY | O_TRUNC, 0600);
    CHECK(cfd >= 0 && write_all_fd(cfd, codex_json, strlen(codex_json)), "write fixture Codex cache");
    close(cfd);
    CHECK(sys_auth_prepare((const uint8_t *)cfg, cfg_len, out, sizeof(out)) == AUTH_ERR_LOGIN_REQUIRED,
          "prepare does not silently import Codex cache");
    int irc = sys_auth_import((const uint8_t *)cfg, cfg_len, (const uint8_t *)codex_path, strlen(codex_path),
                              out, sizeof(out));
    field(out, 2, msg, sizeof(msg));
    CHECK(irc == AUTH_OK &&
          field(out, 0, f0, sizeof(f0)) && strcmp(f0, "imported-key") == 0 &&
          field(out, 1, f1, sizeof(f1)) && strcmp(f1, "acct-imported") == 0,
          "deliberate Codex cache import returns key and account id");
    char store[600];
    snprintf(store, sizeof(store), "%s/codex-auth.json", dir);
    struct stat st;
    CHECK(stat(store, &st) == 0 && (st.st_mode & 0777) == 0600, "credential file mode is 0600");
    CHECK(sys_auth_prepare((const uint8_t *)cfg, cfg_len, out, sizeof(out)) == AUTH_OK &&
          field(out, 0, f0, sizeof(f0)) && strcmp(f0, "imported-key") == 0,
          "prepare returns cached key");
    CHECK(sys_auth_logout((const uint8_t *)cfg, cfg_len) == AUTH_OK && access(store, F_OK) != 0,
          "logout removes credential file");

    // Device flow: begin -> pending -> approved -> PKCE exchange -> persist -> refresh -> logout.
    CHECK(sys_auth_device_begin((const uint8_t *)cfg, cfg_len, out, sizeof(out)) == AUTH_OK &&
          field(out, 0, f0, sizeof(f0)) && strcmp(f0, "ABCD-EFGH") == 0 &&
          field(out, 1, f1, sizeof(f1)) && strstr(f1, "/codex/device") != NULL &&
          field(out, 2, f2, sizeof(f2)) && strcmp(f2, "1") == 0,
          "device begin returns code, URL and interval");
    CHECK(sys_auth_device_poll((const uint8_t *)cfg, cfg_len, out, sizeof(out)) == AUTH_PENDING,
          "device poll reports pending");
    CHECK(sys_auth_device_poll((const uint8_t *)cfg, cfg_len, out, sizeof(out)) == AUTH_OK &&
          field(out, 0, f0, sizeof(f0)) && strcmp(f0, "access-first") == 0 &&
          field(out, 1, f1, sizeof(f1)) && strcmp(f1, "acct-fixture") == 0,
          "device poll completes PKCE exchange and persists key + account id");
    CHECK(fx.code_ok == 1 && fx.exchanges == 1, "exchange used client_id and verified code_verifier");
    CHECK(stat(store, &st) == 0 && (st.st_mode & 0777) == 0600, "device credential file mode is 0600");
    CHECK(sys_auth_prepare((const uint8_t *)cfg, cfg_len, out, sizeof(out)) == AUTH_OK &&
          field(out, 0, f0, sizeof(f0)) && strcmp(f0, "access-first") == 0,
          "prepare serves cached token before refresh");
    CHECK(sys_auth_refresh((const uint8_t *)cfg, cfg_len, out, sizeof(out)) == AUTH_OK &&
          field(out, 0, f0, sizeof(f0)) && strcmp(f0, "access-second") == 0 &&
          fx.refreshes == 1, "refresh rotates token atomically");
    CHECK(sys_auth_logout((const uint8_t *)cfg, cfg_len) == AUTH_OK && access(store, F_OK) != 0,
          "logout removes local credentials");
    int badfd = open(store, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    CHECK(badfd >= 0 && write_all_fd(badfd, "{}", 2) && close(badfd) == 0,
          "create invalid credential cache");
    CHECK(chmod(store, 0644) == 0 &&
          sys_auth_prepare((const uint8_t *)cfg, cfg_len, out, sizeof(out)) != AUTH_OK,
          "reject non-private cache");
    CHECK(chmod(store, 0600) == 0 &&
          sys_auth_prepare((const uint8_t *)cfg, cfg_len, out, sizeof(out)) != AUTH_OK,
          "reject malformed private cache");
    CHECK(sys_auth_logout((const uint8_t *)cfg, cfg_len) == AUTH_OK && access(store, F_OK) != 0,
          "logout removes malformed cache");
    char lockname[AUTH_MAX_PATH + 32];
    CHECK(snprintf(lockname, sizeof(lockname), "%s/.codex-auth.lock", dir) > 0 &&
          unlink(lockname) == 0 && symlink(store, lockname) == 0,
          "create lock symlink");
    CHECK(sys_auth_prepare((const uint8_t *)cfg, cfg_len, out, sizeof(out)) != AUTH_OK &&
          access(store, F_OK) != 0, "reject lock symlink without following it");
    CHECK(unlink(lockname) == 0, "remove lock symlink");
    for (int mode = 2; mode <= 5; mode++) {
        fx.mode = mode;
        CHECK(sys_auth_device_begin((const uint8_t *)cfg, cfg_len, out, sizeof(out)) == AUTH_OK,
              "negative fixture begins device authorization");
        int expected = mode == 2 || mode == 3 ? AUTH_ERR_LOGIN_REQUIRED :
                       mode == 4 ? AUTH_ERR_PARSE : AUTH_ERR_HTTP;
        CHECK(sys_auth_device_poll((const uint8_t *)cfg, cfg_len, out, sizeof(out)) == expected,
              "denied, expired, malformed and exchange failure reject login");
        CHECK(access(store, F_OK) != 0, "failure did not save credentials");
    }

    // Timeout path (always-pending fixture, short deadline).
    fx.mode = 1;
    char tcfg[1024];
    size_t tlen = cfg_build(tcfg, sizeof(tcfg), issuer, AUTH_CLIENT_ID, "", dir, "5000", "test");
    CHECK(sys_auth_device_begin((const uint8_t *)tcfg, tlen, out, sizeof(out)) == AUTH_OK,
          "device begin with short timeout");
    CHECK(sys_auth_device_poll((const uint8_t *)tcfg, tlen, out, sizeof(out)) == AUTH_PENDING,
          "short-timeout fixture returns pending");
    usleep(5100000);
    CHECK(sys_auth_device_poll((const uint8_t *)tcfg, tlen, out, sizeof(out)) == AUTH_ERR_TIMEOUT,
          "device poll times out cleanly");

    CHECK(setenv("HOME", dir, 1) == 0 && setenv("TYP0_TEST_AUTH_ISSUER", issuer, 1) == 0,
          "configure isolated async fixture");
    AuthCfg real;
    CHECK(cfg_parse(NULL, 0, &real) && ensure_dir(real.dir), "async real store directory");
    Tokens original;
    memset(&original, 0, sizeof(original));
    put(original.access, sizeof(original.access), "existing-token");
    CHECK(store_save(&real, &original), "seed existing credentials");
    tokens_wipe(&original);
    fx.mode = 6;
    uint64_t before = now_ms();
    CHECK(sys_auth_job_start(1, out, sizeof(out)) == AUTH_OK && now_ms() - before < 500,
          "async begin returns promptly");
    CHECK(await_job(out) == AUTH_OK && strcmp((char *)out, "ABCD-EFGH") == 0,
          "async begin returns device code");
    CHECK(sys_auth_job_start(2, out, sizeof(out)) == AUTH_OK, "async poll starts");
    usleep(200000);
    char stage_path[AUTH_MAX_PATH];
    pthread_mutex_lock(&job.mutex);
    put(stage_path, sizeof(stage_path), job.dir);
    pthread_mutex_unlock(&job.mutex);
    before = now_ms();
    sys_auth_job_cancel();
    CHECK(now_ms() - before < 500, "async cancel returns while exchange is blocked");
    CHECK(sys_auth_job_start(1, out, sizeof(out)) == AUTH_ERR_STATE,
          "cancelled worker blocks overlapping start");
    for (int i = 0; i < 500 && access(stage_path, F_OK) == 0; i++) usleep(10000);
    CHECK(access(stage_path, F_OK) != 0 && store_load(&real, &original) &&
          strcmp(original.access, "existing-token") == 0,
          "cancelled late exchange cleans stage and preserves existing credentials");
    tokens_wipe(&original);
    fx.mode = 7;
    CHECK(sys_auth_job_start(1, out, sizeof(out)) == AUTH_OK && await_job(out) == AUTH_OK &&
          sys_auth_job_start(2, out, sizeof(out)) == AUTH_OK && await_job(out) == AUTH_OK,
          "async approval completes");
    CHECK(store_load(&real, &original) && strcmp(original.access, "existing-token") == 0,
          "approved credentials remain staged until commit");
    tokens_wipe(&original);
    CHECK(sys_auth_job_commit(out, sizeof(out)) == AUTH_OK &&
          store_load(&real, &original) && strcmp(original.access, "access-first") == 0,
          "async commit atomically saves staged credentials");
    tokens_wipe(&original);
    fx.mode = 5;
    CHECK(sys_auth_job_start(1, out, sizeof(out)) == AUTH_OK && await_job(out) == AUTH_OK &&
          sys_auth_job_start(2, out, sizeof(out)) == AUTH_OK && await_job(out) == AUTH_ERR_HTTP,
          "async exchange failure is reported");
    CHECK(sys_auth_job_commit(out, sizeof(out)) == AUTH_ERR_STATE &&
          store_load(&real, &original) && strcmp(original.access, "access-first") == 0,
          "failed async exchange leaves prior credentials intact");
    tokens_wipe(&original);
    sys_auth_job_cancel();
    (void)sys_auth_logout(NULL, 0);
    char real_lock[AUTH_MAX_PATH + 32];
    if (lock_path(&real, real_lock, sizeof(real_lock))) unlink(real_lock);
    rmdir(real.dir);

    g_stop = 1;
    pthread_join(tid, NULL);
    close(fx.fd);
    CHECK(sys_auth_logout((const uint8_t *)cfg, cfg_len) == AUTH_OK, "final logout");
    rmdir(dir);
    printf("ALL AUTH SELFTESTS PASSED\n");
    return 0;
}
#endif
