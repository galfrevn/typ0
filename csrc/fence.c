#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#include "fence.h"
#include "sys.h"

#if defined(_WIN32)
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#else
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

#define FENCES 4
#define FENCE_WAIT_MS 1000

enum { PREPARING, READY, WRAPPED, FAILED };

// The text starts with a letter, "s" for a strict fence or "w", and goes on with a Seatbelt profile or a list of Landlock rules.
struct fence {
    char *text;
    size_t len;
    int state;
#if defined(__APPLE__)
    int from;  // where the compiled profile comes from
    pid_t child;
    void *code;
    size_t size;
#else
    int rules;
    char mode;
#endif
};
static struct fence g_fences[FENCES];
static unsigned g_next;

// Makes a folder that is this user's alone; another one's, or a link, is none.
#if !defined(_WIN32)
static int own_folder(const char *path) {
    struct stat st;
    mkdir(path, 0700);
    return lstat(path, &st) == 0 && S_ISDIR(st.st_mode) && st.st_uid == geteuid();
}
#endif

#if defined(__APPLE__)
#include <dlfcn.h>
#include <spawn.h>

// Seatbelt. The compiler of profiles takes some ms and 3 MB, so it runs once per profile, in a child that sends the result. A command's own child
// then needs one system call to enter it, the same that sandbox_apply makes.
struct profile { char *name; void *code; size_t size; };
struct profile_call { const void *code; size_t size; const char *container; size_t container_size; };
typedef struct profile *(*compile_fn)(const char *, uint64_t, char **);
typedef int (*policy_fn)(const char *, int, void *);
static compile_fn g_compile;
static policy_fn g_policy;

static int enter(const void *code, size_t size) {
    struct profile_call call = {code, size, NULL, 0};
    return g_policy("Sandbox", 0, &call);
}

static void prepare(struct fence *f) {
    f->from = -1;
    f->child = -1;
    if (!g_compile) {
        void *lib = dlopen("/usr/lib/libsandbox.1.dylib", RTLD_LAZY);
        if (lib) g_compile = (compile_fn)dlsym(lib, "sandbox_compile_string");
        g_policy = (policy_fn)dlsym(RTLD_DEFAULT, "__sandbox_ms");
    }
    int fds[2];
    if (!g_compile || !g_policy || pipe(fds) != 0) return;
    fcntl(fds[0], F_SETFD, FD_CLOEXEC);
    fcntl(fds[1], F_SETFD, FD_CLOEXEC);
    f->child = fork();
    if (f->child == 0) {
        char *why = NULL;
        struct profile *p = g_compile(f->text + 1, 0, &why);
        // Only what this system accepts is worth sending.
        if (p && p->size && enter(p->code, p->size) == 0 && write(fds[1], p->code, p->size) < 0) _exit(1);
        _exit(0);
    }
    close(fds[1]);
    if (f->child < 0) close(fds[0]); else f->from = fds[0];
}

static int wrapper_works(const struct fence *f) {
    char *argv[] = {(char *)"/usr/bin/sandbox-exec", (char *)"-p", f->text + 1, (char *)"/usr/bin/true", NULL};
    int st = 1;
    pid_t pid;
    if (posix_spawn(&pid, argv[0], NULL, NULL, argv, NULL) != 0) return 0;
    while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
    return st == 0;
}

static void finish(struct fence *f) {
    size_t cap = 0;
    struct pollfd p = {f->from, POLLIN, 0};
    while (f->from >= 0) {
        if (f->size == cap) {
            void *more = realloc(f->code, cap = cap ? cap * 2 : 8192);
            if (!more) break;
            f->code = more;
        }
        int up = poll(&p, 1, FENCE_WAIT_MS);
        if (up < 0 && errno == EINTR) continue;
        ssize_t n = up > 0 ? read(f->from, (char *)f->code + f->size, cap - f->size) : -1;
        if (n < 0 && up > 0 && errno == EINTR) continue;
        if (n < 0) f->size = 0;
        if (n <= 0) break;
        f->size += (size_t)n;
    }
    if (f->from >= 0) close(f->from);
    // proc.c may have reaped it already, and then the number can be another program's.
    if (f->child > 0 && waitpid(f->child, NULL, WNOHANG) == 0) {
        kill(f->child, SIGKILL);
        waitpid(f->child, NULL, 0);
    }
    f->from = -1;
    f->state = f->size ? READY : wrapper_works(f) ? WRAPPED : FAILED;
}

static void discard(struct fence *f) {
    if (f->state == PREPARING) finish(f);
    free(f->code);
}

int fence_enter(const struct fence *f) { return enter(f->code, f->size); }

const char *fence_wrapper(const struct fence *f) { return f->state == WRAPPED ? f->text + 1 : NULL; }

// Other programs keep sockets in the user's temporary folder that lead out of the sandbox. Commands get a folder in it, the only one with sockets
// that they may connect to.
const char *fence_temp(void) {
    static char var[1100] = "TMPDIR=";
    size_t n = confstr(_CS_DARWIN_USER_TEMP_DIR, var + 7, 1024);
    if (n == 0 || n > 1024) return NULL;
    strcpy(var + 7 + n - 1, "typ0");
    return own_folder(var + 7) ? var : NULL;
}

#elif defined(_WIN32)
// Windows has no fence the kernel will hold for a child process here: no profile, no ruleset. fence_of fails, so
// sys_fence_ready says 0 and sandbox answers honestly that commands run as the user, with the usual questions.
static void prepare(struct fence *f) { f->state = FAILED; }
static void finish(struct fence *f) { (void)f; }
static void discard(struct fence *f) { (void)f; }
int fence_enter(const struct fence *f) { (void)f; return -1; }
const char *fence_wrapper(const struct fence *f) { (void)f; return NULL; }
const char *fence_temp(void) { return NULL; }
#else
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <sched.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/syscall.h>

// Landlock. A fence is a list of entries, each ending in a zero byte: a letter and a path.
//   l  folders may be listed          r  and files read and run          w  and everything written
//   s  sockets that others made may be reached, where the kernel can tell
//   p  stays as it is                 q  stays where it is               h  is hidden
//   o  (no path) no network           n  (no path) no sockets at all
// p, q and h need a mount namespace, which some systems refuse to users; the rest holds without it.
enum {
    EXECUTE = 1, WRITE_FILE = 1 << 1, READ_FILE = 1 << 2, READ_DIR = 1 << 3, REMOVE_DIR = 1 << 4, REMOVE_FILE = 1 << 5,
    MAKE = 0x7f << 6, REFER = 1 << 13, TRUNCATE = 1 << 14, SOCKETS = 1 << 16,
    READING = EXECUTE | READ_FILE | READ_DIR, OF_FILES = EXECUTE | WRITE_FILE | READ_FILE | TRUNCATE,
};
struct ruleset_attr { uint64_t fs, net, scoped; };
struct path_attr { uint64_t allowed; int32_t parent; } __attribute__((packed));
#define CREATE_RULESET 444
#define ADD_RULE 445
#define RESTRICT_SELF 446
#define SET_MOUNT_ATTR 442

static char g_uid_map[48], g_gid_map[48];
static int g_mounts = -1;

static int put(const char *path, const char *text) {
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    ssize_t n = write(fd, text, strlen(text));
    close(fd);
    return n > 0 ? 0 : -1;
}

static int read_only(const char *path) {
    struct { uint64_t set, clear, propagation, userns; } attr = {1, 0, 0, 0};  // MOUNT_ATTR_RDONLY
    return mount(path, path, NULL, MS_BIND | MS_REC, NULL) || syscall(SET_MOUNT_ATTR, AT_FDCWD, path, 0, &attr, sizeof attr);
}

static int own_mounts(const struct fence *f) {
    if (unshare(CLONE_NEWUSER | CLONE_NEWNS) != 0) return -1;
    put("/proc/self/setgroups", "deny");
    if (put("/proc/self/uid_map", g_uid_map) || put("/proc/self/gid_map", g_gid_map)) return -1;
    if (mount(NULL, "/", NULL, MS_REC | MS_SLAVE, NULL) != 0) return -1;
    for (const char *e = f->text + 1; e < f->text + f->len; e += strlen(e) + 1) {
        const char *path = e + 1;
        struct stat st;
        if ((*e != 'p' && *e != 'q' && *e != 'h') || stat(path, &st) != 0) continue;
        if (*e == 'p' && read_only(path)) return -1;
        if (*e == 'q' && mount(path, path, NULL, MS_BIND | MS_REC, NULL)) return -1;
        if (*e == 'h' && (S_ISDIR(st.st_mode) ? mount("none", path, "tmpfs", MS_NOSUID | MS_NODEV, NULL) : mount("/dev/null", path, NULL, MS_BIND, NULL))) return -1;
    }
    return 0;
}

#if defined(__x86_64__)
#define ARCH AUDIT_ARCH_X86_64
#else
#define ARCH AUDIT_ARCH_AARCH64
#endif
#define FIELD(name) BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, name))
#define IF(value, yes, no) BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, (value), (yes), (no))
#define GIVE(what) BPF_STMT(BPF_RET | BPF_K, (what))
#define REFUSE(why) GIVE(SECCOMP_RET_ERRNO | (why))

// Sockets come from socket(), and from io_uring, which this filter cannot look into.
static int no_network(int unix_too) {
    struct sock_filter code[] = {
        FIELD(arch), IF(ARCH, 1, 0), REFUSE(EPERM),
        FIELD(nr), BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, 0x40000000, 0, 1), REFUSE(EPERM),
        IF(SYS_io_uring_setup, 0, 1), REFUSE(ENOSYS),
        IF(SYS_socket, 1, 0), GIVE(SECCOMP_RET_ALLOW),
        FIELD(args[0]), IF(AF_NETLINK, 2, 0), IF(unix_too ? AF_NETLINK : AF_UNIX, 1, 0), REFUSE(EACCES),
        GIVE(SECCOMP_RET_ALLOW),
    };
    struct sock_fprog program = {sizeof code / sizeof *code, code};
    return prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program);
}

static int enter(const struct fence *f, int mounts) {
    if (mounts && own_mounts(f)) return -1;
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) || syscall(RESTRICT_SELF, f->rules, 0)) return -1;
    return f->mode ? no_network(f->mode == 'n') : 0;
}

static int try_enter(const struct fence *f, int mounts) {
    int st = 1;
    pid_t pid = fork();
    if (pid == 0) _exit(enter(f, mounts) != 0);
    while (pid > 0 && waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
    return pid > 0 && st == 0;
}

static void prepare(struct fence *f) {
    f->rules = -1;
    f->mode = 0;
    f->state = FAILED;
    if (!fence_temp()) return;
    long version = syscall(CREATE_RULESET, NULL, 0, 1);
    for (const char *e = f->text + 1; e < f->text + f->len; e += strlen(e) + 1)
        if (*e == 'n' || *e == 'o') f->mode = *e;
    // Without the second version nothing can move between folders, and without the third truncate(2) is free to all.
    if (version < (f->mode == 'n' ? 3 : 2)) return;
    struct ruleset_attr all = {READING | WRITE_FILE | REMOVE_DIR | REMOVE_FILE | MAKE | REFER | (version > 2 ? TRUNCATE : 0), 0, version > 5 ? 3 : 0};  // no abstract sockets and no signals to the outside
    uint64_t files = all.fs;
    if (version > 8) all.fs |= SOCKETS;
    f->rules = (int)syscall(CREATE_RULESET, &all, version > 5 ? sizeof all : sizeof all.fs, 0);
    if (f->rules < 0) return;
    for (const char *e = f->text + 1; e < f->text + f->len; e += strlen(e) + 1) {
        uint64_t want = *e == 'l' ? READ_DIR : *e == 'r' ? READING : *e == 'w' ? files : *e == 's' ? all.fs & SOCKETS : 0;
        struct path_attr rule = {want, want ? open(e + 1, O_PATH | O_CLOEXEC) : -1};
        struct stat st;
        if (rule.parent < 0) continue;
        if (fstat(rule.parent, &st) == 0 && !S_ISDIR(st.st_mode)) rule.allowed &= OF_FILES;
        syscall(ADD_RULE, f->rules, 1, &rule, 0);
        close(rule.parent);
    }
    if (g_mounts < 0) {
        snprintf(g_uid_map, sizeof g_uid_map, "%u %u 1", geteuid(), geteuid());
        snprintf(g_gid_map, sizeof g_gid_map, "%u %u 1", getegid(), getegid());
        g_mounts = try_enter(f, 1);
    }
    if (g_mounts || try_enter(f, 0)) f->state = READY;
}

static void finish(struct fence *f) { (void)f; }
static void discard(struct fence *f) { if (f->rules >= 0) close(f->rules); }
int fence_enter(const struct fence *f) { return enter(f, g_mounts); }
const char *fence_wrapper(const struct fence *f) { (void)f; return NULL; }

const char *fence_temp(void) {
    static char var[40];
    snprintf(var, sizeof var, "TMPDIR=/tmp/typ0box-%u", geteuid());
    return own_folder(var + 7) ? var : NULL;
}
#endif

int fence_strict(const struct fence *f) { return f->text[0] == 's'; }

static struct fence *fence_find(const uint8_t *text, size_t len) {
    for (int i = 0; i < FENCES; i++)
        if (g_fences[i].text && g_fences[i].len == len && memcmp(g_fences[i].text, text, len) == 0) return &g_fences[i];
    char *copy = len > 1 ? malloc(len + 1) : NULL;
    if (!copy) return NULL;
    memcpy(copy, text, len);
    copy[len] = '\0';
    struct fence *f = &g_fences[g_next++ % FENCES];
    if (f->text) {
        discard(f);
        free(f->text);
    }
    memset(f, 0, sizeof *f);
    f->text = copy;
    f->len = len;
    prepare(f);
    return f;
}

const struct fence *fence_of(const uint8_t *text, size_t len) {
#if defined(__ANDROID__)
    // Probing Landlock can trigger SIGSYS under Android app seccomp.
    (void)text;
    (void)len;
    return NULL;
#else
    struct fence *f = fence_find(text, len);
    if (f && f->state == PREPARING) finish(f);
    return f && f->state != FAILED ? f : NULL;
#endif
}

void sys_fence_warm(const uint8_t *text, size_t len) {
#if defined(__APPLE__)
    (void)fence_find(text, len);
#else
    (void)text;
    (void)len;
#endif
}

// 0 not enforced, 1 enforced, 2 enforced together with p, q and h.
int32_t sys_fence_ready(const uint8_t *text, size_t len) {
    if (!fence_of(text, len)) return 0;
#if defined(__APPLE__)
    return 2;
#elif defined(_WIN32)
    return 0;
#else
    return g_mounts > 0 ? 2 : 1;
#endif
}
