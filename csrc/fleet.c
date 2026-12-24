#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif
#include "sys.h"
#include <errno.h>
#include <string.h>
#include <sys/resource.h>
#if defined(__APPLE__)
#include <sys/clonefile.h>
#endif

void sys_fleet_room(int32_t agents) {
    struct rlimit r;
    // Those below 1024 are for libcurl, see sys_spare_low.
    rlim_t need = (agents > 20 ? 1024 : 128) + (rlim_t)agents * 6;
    if (getrlimit(RLIMIT_NOFILE, &r) != 0 || r.rlim_cur >= need) return;
    r.rlim_cur = r.rlim_max < need ? r.rlim_max : need;
    (void)setrlimit(RLIMIT_NOFILE, &r);
}

int32_t sys_clone(const uint8_t *from, size_t from_len, const uint8_t *to, size_t to_len) {
#if defined(__APPLE__)
    char a[1024], b[1024];
    if (from_len >= sizeof a || to_len >= sizeof b) return -1;
    memcpy(a, from, from_len);
    a[from_len] = '\0';
    memcpy(b, to, to_len);
    b[to_len] = '\0';
    return clonefile(a, b, CLONE_NOFOLLOW) == 0 ? 0 : -1;
#else
    (void)from; (void)from_len; (void)to; (void)to_len;
    return -1;
#endif
}
