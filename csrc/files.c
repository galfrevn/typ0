// Files by their real path. Nothing here follows a symbolic link, not even in the middle of a path, so the file that was checked is the
// file that is used. Also one short child process with a time limit, for git.
#if defined(__linux__)
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#endif
#if defined(__APPLE__)
#ifndef _DARWIN_C_SOURCE
#define _DARWIN_C_SOURCE
#endif
#endif
#include "sys.h"

#if defined(__APPLE__)
#include <copyfile.h>
#endif
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#if defined(__linux__)
#include <sys/syscall.h>
#endif
#include <sys/wait.h>
#include <unistd.h>

#if defined(__APPLE__)
#define FOLDER O_SEARCH
#define TIME(st, what) ((uint64_t)(st).st_##what##timespec.tv_sec * 1000000000u + (uint64_t)(st).st_##what##timespec.tv_nsec)
#else
#define FOLDER (O_PATH | O_DIRECTORY)
#define TIME(st, what) ((uint64_t)(st).st_##what##tim.tv_sec * 1000000000u + (uint64_t)(st).st_##what##tim.tv_nsec)
#endif

enum { CHANGED = -1 };  // beside the errno values: the stamp is another one

extern char **environ;
static char g_path[4096];

// Opens the folder of an absolute path, and makes the missing ones when `make` is set. `leaf` becomes the last part of the path.
static int folder_of(const uint8_t *path, size_t len, int make, char **leaf) {
    if (len < 2 || len >= sizeof g_path || path[0] != '/' || path[len - 1] == '/' || memchr(path, 0, len)) return errno = EINVAL, -1;
    memcpy(g_path, path, len);
    g_path[len] = 0;
    int at = open("/", FOLDER | O_CLOEXEC);
    char *part = g_path + 1;
    for (char *end; at >= 0 && (end = strchr(part, '/')); part = end + 1) {
        *end = 0;
        int next = openat(at, part, FOLDER | O_NOFOLLOW | O_CLOEXEC);
        if (next < 0 && errno == ENOENT && make && (mkdirat(at, part, 0777) == 0 || errno == EEXIST))
            next = openat(at, part, FOLDER | O_NOFOLLOW | O_CLOEXEC);
        int why = errno;
        close(at);
        errno = why;
        at = next;
    }
    *leaf = part;
    return at;
}

static uint64_t stamp_of(const struct stat *st) {
    const uint64_t parts[] = {(uint64_t)st->st_dev, st->st_ino, (uint64_t)st->st_size, TIME(*st, m), TIME(*st, c), st->st_mode};
    uint64_t h = 1469598103934665603u;
    for (size_t i = 0; i < sizeof parts / sizeof *parts; i++) h = (h ^ parts[i]) * 1099511628211u, h ^= h >> 29;
    return h | 1;
}

static uint64_t stamp_at(int dir, const char *leaf, struct stat *st) {
    return fstatat(dir, leaf, st, AT_SYMLINK_NOFOLLOW) == 0 ? stamp_of(st) : 0;
}

int32_t sys_file_look(const uint8_t *path, size_t len, uint64_t *out, size_t cap) {
    char *leaf;
    struct stat st;
    memset(out, 0, cap * sizeof *out);
    int dir = folder_of(path, len, 0, &leaf);
    if (dir < 0) return errno;
    out[0] = stamp_at(dir, leaf, &st);
    int why = out[0] ? 0 : errno;
    close(dir);
    if (why || cap < 6) return why;
    out[1] = (uint64_t)st.st_size;
    out[2] = st.st_mode & 07777;
    out[3] = S_ISREG(st.st_mode) ? 1 : S_ISDIR(st.st_mode) ? 2 : S_ISLNK(st.st_mode) ? 3 : 4;
    out[4] = TIME(st, m);
    out[5] = TIME(st, c);
    return 0;
}

// One system call where the kernel can refuse links by itself: searches open many files.
static int open_file(const uint8_t *path, size_t len) {
    static char name[sizeof g_path];
    if (len >= sizeof name || memchr(path, 0, len)) return errno = EINVAL, -1;
    memcpy(name, path, len);
    name[len] = 0;
#if defined(__APPLE__)
    return open(name, O_RDONLY | O_NOFOLLOW_ANY | O_NONBLOCK | O_CLOEXEC);
#else
#if defined(__ANDROID__)
    int fd;  // Android app seccomp can kill the process on openat2.
#else
    const struct { uint64_t flags, mode, resolve; } how = {O_RDONLY | O_NONBLOCK | O_CLOEXEC, 0, 4};  // RESOLVE_NO_SYMLINKS
    int fd = (int)syscall(437, AT_FDCWD, name, &how, sizeof how);  // openat2, since Linux 5.6
    if (fd >= 0 || (errno != ENOSYS && errno != EPERM)) return fd;
#endif
    char *leaf;
    int dir = folder_of(path, len, 0, &leaf);
    if (dir < 0) return -1;
    fd = openat(dir, leaf, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    int why = errno;
    close(dir);
    errno = why;
    return fd;
#endif
}

int64_t sys_file_read(const uint8_t *path, size_t len, uint8_t *buf, size_t cap) {
    struct stat st;
    int fd = open_file(path, len), why;
    if (fd < 0) return -errno;
    size_t got = 0;
    ssize_t n = fstat(fd, &st) == 0 && S_ISREG(st.st_mode) ? 1 : (errno = EINVAL, -1);
    while (n > 0 && got < cap) {
        n = read(fd, buf + got, cap - got);
        if (n > 0) got += (size_t)n;
        else if (n < 0 && errno == EINTR) n = 1;
    }
    why = errno;
    close(fd);
    return n < 0 ? -why : (int64_t)got;
}

// Finder's tags and comments, and the access list.
__attribute__((noinline)) static void take_tags(int dir, const char *leaf, int fd) {
#if defined(__APPLE__)
    int old = openat(dir, leaf, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (old >= 0) fcopyfile(old, fd, NULL, COPYFILE_XATTR | COPYFILE_ACL), close(old);
#else
    (void)dir; (void)leaf; (void)fd;
#endif
}

int32_t sys_file_save(const uint8_t *path, size_t len, const uint8_t *data, size_t size, uint32_t mode, uint64_t stamp) {
    static unsigned count;
    char *leaf, temp[48];
    struct stat st;
    int dir = folder_of(path, len, 1, &leaf);
    if (dir < 0) return errno;
    snprintf(temp, sizeof temp, ".tmp-%d-%u", (int)getpid(), count++);
    int fd = openat(dir, temp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, mode ? 0600 : 0666), why = fd < 0 ? errno : 0;
    if (fd >= 0) {
        for (size_t at = 0; at < size && !why;) {
            ssize_t n = write(fd, data + at, size - at);
            if (n > 0) at += (size_t)n;
            else if (n == 0 || errno != EINTR) why = n ? errno : EIO;
        }
        if (!why && stamp) take_tags(dir, leaf, fd);
        // Last of all: is the file still the one that was read? Its owner stays, as far as we may set it.
        if (!why && stamp_at(dir, leaf, &st) != stamp) why = CHANGED;
        if (!why && stamp && st.st_uid != geteuid() && fchown(fd, st.st_uid, st.st_gid) != 0) errno = 0;
        if (!why && mode && fchmod(fd, (mode_t)mode) != 0) why = errno;
        if (close(fd) != 0 && !why) why = errno;
        if (!why && renameat(dir, temp, dir, leaf) != 0) why = errno;
        if (why) unlinkat(dir, temp, 0);
    }
    close(dir);
    return why;
}

int32_t sys_file_remove(const uint8_t *path, size_t len, uint64_t stamp, size_t keep) {
    char *leaf;
    struct stat st;
    int dir = folder_of(path, len, 0, &leaf);
    if (dir < 0) return errno;
    int why = stamp && stamp_at(dir, leaf, &st) != stamp ? CHANGED : unlinkat(dir, leaf, 0) ? errno : 0;
    close(dir);
    // Then the folders above it that are empty now, but none whose path has `keep` bytes or fewer.
    while (!why) {
        while (len && path[len - 1] != '/') len--;
        if (len < 2 || --len <= keep || (dir = folder_of(path, len, 0, &leaf)) < 0) break;
        int full = unlinkat(dir, leaf, AT_REMOVEDIR);
        close(dir);
        if (full) break;
    }
    return why;
}

int32_t sys_file_date(const uint8_t *path, size_t len, uint64_t ns) {
    char *leaf;
    int dir = folder_of(path, len, 0, &leaf);
    if (dir < 0) return errno;
    const struct timespec at = {(time_t)(ns / 1000000000u), (long)(ns % 1000000000u)};
    int why = utimensat(dir, leaf, (const struct timespec[]){at, at}, AT_SYMLINK_NOFOLLOW) ? errno : 0;
    close(dir);
    return why;
}

int32_t sys_file_cut(int32_t fd, uint64_t size) { return ftruncate(fd, (off_t)size); }

int64_t sys_run(const uint8_t *argv, size_t argv_len, const uint8_t *env, size_t env_len, const uint8_t *input, size_t input_len,
                uint8_t *out, size_t cap, uint32_t ms) {
    char words[16384], *args[64], *vars[512];
    size_t na = 0, nv = 0, got = 0;
    int in[2], back[2], status = 0;
    pid_t pid = -1;
    if (argv_len + env_len + 2 > sizeof words) return -E2BIG;
    memcpy(words, argv, argv_len);
    words[argv_len] = 0;
    memcpy(words + argv_len + 1, env, env_len);
    words[argv_len + 1 + env_len] = 0;
    for (char *p = words; p < words + argv_len && na < 63; p += strlen(p) + 1) args[na++] = p;
    char *own = words + argv_len + 1;
    for (char *p = own; p < own + env_len && nv < 32; p += strlen(p) + 1) vars[nv++] = p;
    size_t ours = nv;
    for (char **e = environ; e && *e && nv < 511; e++) {
        size_t i = 0, n = strcspn(*e, "=");
        while (i < ours && (strncmp(*e, vars[i], n) != 0 || vars[i][n] != '=')) i++;
        if (i == ours) vars[nv++] = *e;
    }
    args[na] = vars[nv] = NULL;
    if (!na || pipe(in) != 0) return -EIO;
    if (pipe(back) != 0) return close(in[0]), close(in[1]), -EIO;
    int fds[] = {in[0], in[1], back[0], back[1]};
    for (int i = 0; i < 4; i++) fcntl(fds[i], F_SETFD, FD_CLOEXEC);
    fcntl(in[1], F_SETFL, O_NONBLOCK);
    fcntl(back[0], F_SETFL, O_NONBLOCK);
    posix_spawn_file_actions_t fa;
    posix_spawnattr_t attr;
    sigset_t plain;
    sigemptyset(&plain);
    posix_spawn_file_actions_init(&fa);
    posix_spawnattr_init(&attr);
    posix_spawn_file_actions_adddup2(&fa, in[0], 0);
    posix_spawn_file_actions_adddup2(&fa, back[1], 1);
    posix_spawn_file_actions_addopen(&fa, 2, "/dev/null", O_WRONLY, 0);
    posix_spawnattr_setsigmask(&attr, &plain);
    sigaddset(&plain, SIGPIPE);
    posix_spawnattr_setsigdefault(&attr, &plain);
    posix_spawnattr_setpgroup(&attr, 0);
    posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETPGROUP);
    int why = posix_spawnp(&pid, args[0], &fa, &attr, args, vars);
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&attr);
    close(in[0]);
    close(back[1]);
    uint64_t end = sys_now_ms() + ms;
    void (*pipe_signal)(int) = signal(SIGPIPE, SIG_IGN);  // a child that stops reading gives EPIPE
    while (!why) {
        uint64_t now = sys_now_ms();
        struct pollfd p[] = {{back[0], POLLIN, 0}, {input_len ? in[1] : -1, POLLOUT, 0}};
        if (!input_len && in[1] >= 0) close(in[1]), in[1] = -1;
        if (now >= end) { why = ETIMEDOUT; break; }
        if (poll(p, 2, (int)(end - now)) <= 0) continue;
        if (p[1].revents) {
            ssize_t n = write(in[1], input, input_len);
            if (n > 0) input += n, input_len -= (size_t)n;
            else if (errno != EAGAIN && errno != EINTR) input_len = 0;
        }
        if (p[0].revents) {
            if (got == cap) { why = EFBIG; break; }
            ssize_t n = read(back[0], out + got, cap - got);
            if (n > 0) got += (size_t)n;
            else if (n == 0) break;
            else if (errno != EAGAIN && errno != EINTR) { why = errno; break; }
        }
    }
    if (in[1] >= 0) close(in[1]);
    close(back[0]);
    signal(SIGPIPE, pipe_signal);
    if (pid > 0 && why) kill(-pid, SIGKILL);
    while (pid > 0 && waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
    if (!why && !(WIFEXITED(status) && WEXITSTATUS(status) == 0)) why = ECANCELED;
    return why ? -(int64_t)why : (int64_t)got;
}
