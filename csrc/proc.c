#define _GNU_SOURCE
#include "fence.h"
#include "sys.h"

#include <errno.h>
#include <fcntl.h>
#include <paths.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#if defined(__APPLE__)
#include <dlfcn.h>
#include <libproc.h>
#include <spawn.h>
#endif

extern char **environ;
extern int32_t mcp_timeout_ms_internal(void);
extern void mcp_tick_internal(void);

#define PROC_SLOTS 512
#define PROC_GRACE_MS 200
#define PROC_KILL_MS 300
#define PROC_RETIRED 128

typedef struct {
    int used, fd, reaped, status, killed, kill_done, eof;
    pid_t pid;
    uint64_t reaped_ms, kill_ms;
} Slot;

typedef struct {
    pid_t pid;
    uint64_t due;
} Retired;

static Slot g_slots[PROC_SLOTS];
static int g_top;  // slots from here on were never used
static Retired g_retired[PROC_RETIRED];

static void proc_slot_reset(Slot *s) { memset(s, 0, sizeof(*s)); s->fd = -1; s->pid = -1; }

static int proc_status(int st) {
    return WIFEXITED(st) ? WEXITSTATUS(st) : WIFSIGNALED(st) ? 128 + WTERMSIG(st) : 0;
}

static int proc_group_alive(pid_t pid) { return pid > 0 && (kill(-pid, 0) == 0 || errno == EPERM); }

void sys_proc_shutdown(void) {
    for (int i = 0; i < g_top; i++) if (g_slots[i].used && g_slots[i].pid > 0) kill(-g_slots[i].pid, SIGKILL);
    for (int i = 0; i < PROC_RETIRED; i++) if (g_retired[i].pid > 0) kill(-g_retired[i].pid, SIGKILL);
}

static void proc_retire(pid_t pid, uint64_t due) {
    if (due <= sys_now_ms()) {
        kill(-pid, SIGKILL);
        return;
    }
    for (int i = 0; i < PROC_RETIRED; i++)
        if (g_retired[i].pid <= 0) {
            g_retired[i].pid = pid;
            g_retired[i].due = due;
            return;
        }
    kill(-pid, SIGKILL);
}

static void proc_advance(void) {
    uint64_t now = sys_now_ms();
    for (;;) {
        int st = 0;
        pid_t p = waitpid(-1, &st, WNOHANG);
        if (p <= 0) {
            if (p < 0 && errno == EINTR) continue;
            break;
        }
        for (int i = 0; i < g_top; i++) {
            Slot *s = &g_slots[i];
            if (!s->used || s->reaped || s->pid != p) continue;
            s->reaped = 1;
            s->reaped_ms = now;
            s->status = proc_status(st);
            break;
        }
    }
    for (int i = 0; i < g_top; i++) {
        Slot *s = &g_slots[i];
        if (!s->used) continue;
        if (s->killed && !s->kill_done) {
            if (!proc_group_alive(s->pid)) s->kill_done = 1;
            else if (now >= s->kill_ms) { kill(-s->pid, SIGKILL); s->kill_done = 1; }
        }
        if (s->reaped && s->fd >= 0 && now >= s->reaped_ms + PROC_GRACE_MS) {
            close(s->fd); s->fd = -1; s->eof = 1;
        }
    }
    for (int i = 0; i < PROC_RETIRED; i++) {
        Retired *r = &g_retired[i];
        if (r->pid <= 0) continue;
        if (!proc_group_alive(r->pid)) r->pid = 0;
        else if (now >= r->due) { kill(-r->pid, SIGKILL); r->pid = 0; }
    }
}

void sys_proc_tick(void) { proc_advance(); mcp_tick_internal(); }

static void proc_due(uint64_t *best, int *has, uint64_t due) {
    if (!*has || due < *best) { *best = due; *has = 1; }
}

int32_t sys_proc_timeout_ms(void) {
    uint64_t now = sys_now_ms(), best = 0;
    int has = 0;
    for (int i = 0; i < g_top; i++) {
        Slot *s = &g_slots[i];
        if (!s->used) continue;
        if (s->killed && !s->kill_done) proc_due(&best, &has, s->kill_ms);
        if (s->reaped && s->fd >= 0) proc_due(&best, &has, s->reaped_ms + PROC_GRACE_MS);
    }
    for (int i = 0; i < PROC_RETIRED; i++)
        if (g_retired[i].pid > 0) proc_due(&best, &has, g_retired[i].due);
    int32_t mcp_rem = mcp_timeout_ms_internal();
    if (mcp_rem >= 0) {
        uint64_t due = now + (uint64_t)mcp_rem;
        if (!has || due < best) { best = due; has = 1; }
    }
    if (!has) return -1;
    if (best <= now) return 0;
    uint64_t rem = best - now;
    return rem > 0x7fffffffu ? 0x7fffffff : (int32_t)rem;
}

static Slot *proc_slot(int32_t h) {
    return h < 0 || h >= PROC_SLOTS || !g_slots[h].used ? NULL : &g_slots[h];
}

static int proc_move_high(int fd) {
    if (fd >= 3) {
        int fl = fcntl(fd, F_GETFD, 0);
        return fl < 0 || fcntl(fd, F_SETFD, fl | FD_CLOEXEC) < 0 ? -1 : fd;
    }
    int n = fcntl(fd, F_DUPFD_CLOEXEC, 3);
    if (n < 0) return -1;
    close(fd);
    return n;
}

static void proc_close_fd(Slot *s) {
    if (s->fd >= 0) {
        close(s->fd);
        s->fd = -1;
    }
}

static const char *proc_shell(void) {
    static const char *cached;
    if (cached) return cached;
#if defined(__ANDROID__)
    const char *bash = "/data/data/com.termux/files/usr/bin/bash";
#else
    const char *bash = "/bin/bash";
#endif
    cached = access(bash, X_OK) == 0 ? bash : _PATH_BSHELL;
    return cached;
}

#define PROC_ARGS 32
static char g_dcmd[1024], g_dpath[4096];
static char *g_dargv[PROC_ARGS + 1];
static const char *g_dpath_name;

static int proc_exec_ok(const char *path) {
    struct stat st;
    return stat(path, &st) == 0 && S_ISREG(st.st_mode) && access(path, X_OK) == 0;
}

static int proc_builtin(const char *w) {
    static const char tbl[] =
        " echo printf test pwd true false kill time cd alias umask type command hash jobs read ";
    for (const char *p = tbl; *p;) {
        const char *s = ++p;
        while (*p && *p != ' ') p++;
        if (strlen(w) == (size_t)(p - s) && memcmp(s, w, (size_t)(p - s)) == 0) return 1;
    }
    return 0;
}

static int proc_direct(const uint8_t *cmd, size_t n, char **envp) {
    if (!cmd || n == 0 || n >= sizeof g_dcmd) return 0;
    memcpy(g_dcmd, cmd, n);
    g_dcmd[n] = '\0';
    size_t a = 0;
    for (size_t i = 0; i <= n;) {
        while (g_dcmd[i] == ' ' || g_dcmd[i] == '\t') i++;
        if (i >= n) break;
        if (a >= PROC_ARGS) return 0;
        size_t ws = i;
        while (i < n && g_dcmd[i] != ' ' && g_dcmd[i] != '\t') {
            unsigned char c = (unsigned char)g_dcmd[i];
            if (c < 0x20 || c == 0x7f || strchr("\"'\\$`*?[]~{}#!&;|<>()", c)) return 0;
            i++;
        }
        g_dargv[a++] = g_dcmd + ws;
        if (i < n) g_dcmd[i++] = '\0';
    }
    g_dargv[a] = NULL;
    if (a == 0 || strchr(g_dargv[0], '=')) return 0;
    const char *dirs = NULL;
    for (char **e = envp; *e; e++) {
        if (strncmp(*e, "BASH_FUNC_", 10) == 0) return 0;
        if (strncmp(*e, "PATH=", 5) == 0) dirs = *e + 5;
    }
    const char *name = g_dargv[0];
    if (strchr(name, '/')) {
        if (name[0] != '/' || !proc_exec_ok(name)) return 0;
        g_dpath_name = name;
        return 1;
    }
    if (!dirs || proc_builtin(name)) return 0;
    size_t fn = strlen(name);
    for (const char *p = dirs; *p;) {
        const char *c = strchr(p, ':');
        size_t d = c ? (size_t)(c - p) : strlen(p);
        if (p[0] != '/' || d + 1 + fn >= sizeof g_dpath) return 0;
        memcpy(g_dpath, p, d);
        g_dpath[d] = '/';
        memcpy(g_dpath + d + 1, name, fn + 1);
        if (proc_exec_ok(g_dpath)) {
            g_dpath_name = g_dpath;
            return 1;
        }
        if (!c) break;
        p = c + 1;
    }
    return 0;
}

static char *proc_dup_bytes(const uint8_t *p, size_t n) {
    if (n == (size_t)-1) return NULL;
    char *out = (char *)malloc(n + 1);
    if (!out) return NULL;
    if (n > 0) memcpy(out, p, n);
    out[n] = '\0';
    return out;
}

static int proc_env_overridden(const char *e, int fenced) {
    static const char *names[] = {"AI_AGENT", "PAGER", "GIT_PAGER", "GIT_TERMINAL_PROMPT", "TERM", "BASH_ENV", "ENV", "TMPDIR", "SSH_AUTH_SOCK"};
    for (int i = 0; i < 7 + 2 * fenced; i++) {
        size_t n = strlen(names[i]);
        if (strncmp(e, names[i], n) == 0 && e[n] == '=') return 1;
    }
    return 0;
}

// Commands behind a strict fence run without a question, so they see no variable that may be a secret.
static int proc_env_open(const char *e) {
    static const char names[] =
        " PATH HOME USER LOGNAME SHELL LANG TZ PWD COLUMNS LINES VIRTUAL_ENV CONDA_PREFIX PYTHONPATH PYTHONHOME NODE_PATH NVM_DIR"
        " JAVA_HOME GOPATH GOROOT CARGO_HOME RUSTUP_HOME DEVELOPER_DIR SDKROOT ";
    const char *end = strchr(e, '=');
    size_t n = end ? (size_t)(end - e) : 0;
    if (strncmp(e, "LC_", 3) == 0) return 1;
    for (const char *p = names; n && (p = memmem(p, strlen(p), e, n)); p++)
        if (p[-1] == ' ' && p[n] == ' ') return 1;
    return 0;
}

static char **proc_env_build(const char *temp, int strict) {
    static const char *add[] = {
        "AI_AGENT=1", "PAGER=cat", "GIT_PAGER=cat", "GIT_TERMINAL_PROMPT=0", "TERM=dumb"
    };
    size_t keep = 0;
    if (environ)
        for (char **e = environ; *e; e++)
            if (!proc_env_overridden(*e, temp != NULL) && (!strict || proc_env_open(*e))) keep++;
    char **out = (char **)malloc((keep + 7) * sizeof(char *));
    if (!out) return NULL;
    size_t k = 0;
    if (environ)
        for (char **e = environ; *e; e++)
            if (!proc_env_overridden(*e, temp != NULL) && (!strict || proc_env_open(*e))) out[k++] = *e;
    for (int i = 0; i < 5; i++) out[k++] = (char *)add[i];
    if (temp) out[k++] = (char *)temp;
    out[k] = NULL;
    return out;
}

static int g_devnull = -1;

struct start {
    const char *path;  // NULL when only the shell can run it
    char **argv, **shell, **envp;
    const char *cwd;
    const struct fence *fence;
    int out;
};

#if defined(__APPLE__)
typedef int (*spawn_fn)(pid_t *, const char *, const posix_spawn_file_actions_t *, const posix_spawnattr_t *, char *const *, char *const *);
#endif

static pid_t proc_start_child(const struct start *s) {
#if defined(__APPLE__)
    // The child of a fork must not wait for a lock that another thread had, so it calls nothing that is still to be bound.
    static spawn_fn spawn;
    static void (*leave)(int);
    if (!spawn) spawn = (spawn_fn)dlsym(RTLD_DEFAULT, "posix_spawn");
    if (!leave) leave = (void (*)(int))dlsym(RTLD_DEFAULT, "_exit");
    if (g_devnull < 0) g_devnull = open("/dev/null", O_RDONLY | O_CLOEXEC);
    if (g_devnull < 0) return -1;
    posix_spawn_file_actions_t fa;
    posix_spawnattr_t attr;
    if (posix_spawn_file_actions_init(&fa) != 0) return -1;
    if (posix_spawnattr_init(&attr) != 0) {
        posix_spawn_file_actions_destroy(&fa);
        return -1;
    }
    int bad = 0;
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    if (s->cwd && s->cwd[0] && posix_spawn_file_actions_addchdir_np(&fa, s->cwd) != 0) bad = 1;
#pragma clang diagnostic pop
    if (!bad && posix_spawn_file_actions_adddup2(&fa, g_devnull, 0) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_adddup2(&fa, s->out, 1) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_adddup2(&fa, s->out, 2) != 0) bad = 1;
    short flags = POSIX_SPAWN_SETSID | POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETSIGDEF | (s->fence ? POSIX_SPAWN_SETEXEC : 0);
    sigset_t defs;
    sigemptyset(&defs);
    sigaddset(&defs, SIGPIPE);
    sigaddset(&defs, SIGINT);
    sigaddset(&defs, SIGQUIT);
    sigaddset(&defs, SIGTERM);
    sigaddset(&defs, SIGHUP);
    sigaddset(&defs, SIGWINCH);
    if (!bad && posix_spawnattr_setsigdefault(&attr, &defs) != 0) bad = 1;
    if (!bad && posix_spawnattr_setflags(&attr, flags) != 0) bad = 1;
    pid_t pid = -1;
    if (!bad && s->fence) {
        pid = fork();
        if (pid == 0) {
            // With SETEXEC, what closes on exec is closed before the file actions.
            fcntl(g_devnull, F_SETFD, 0);
            fcntl(s->out, F_SETFD, 0);
            if (fence_enter(s->fence) == 0) {
                if (s->path) spawn(NULL, s->path, &fa, &attr, s->argv, s->envp);
                spawn(NULL, s->shell[0], &fa, &attr, s->shell, s->envp);
            }
            leave(126);
        }
    } else if (!bad && (!s->path || spawn(&pid, s->path, &fa, &attr, s->argv, s->envp) != 0)) {
        if (spawn(&pid, s->shell[0], &fa, &attr, s->shell, s->envp) != 0) pid = -1;
    }
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&attr);
    return pid;
#else
    pid_t pid = fork();
    if (pid == 0) {
        setsid();
        if (s->cwd && s->cwd[0] && chdir(s->cwd) != 0) _exit(127);
        int dn = open("/dev/null", O_RDONLY);
        if (dn < 0 || dup2(dn, 0) < 0) _exit(127);
        if (dn > 2) close(dn);
        if (dup2(s->out, 1) < 0 || dup2(s->out, 2) < 0) _exit(127);
        struct sigaction sa;
        memset(&sa, 0, sizeof(sa));
        sa.sa_handler = SIG_DFL;
        sigemptyset(&sa.sa_mask);
        const int sigs[] = {SIGPIPE, SIGINT, SIGQUIT, SIGTERM, SIGHUP, SIGWINCH, SIGCONT, SIGCHLD};
        for (size_t i = 0; i < sizeof(sigs) / sizeof(sigs[0]); i++) sigaction(sigs[i], &sa, NULL);
        sigset_t none;
        sigemptyset(&none);
        sigprocmask(SIG_SETMASK, &none, NULL);
        if (s->fence && fence_enter(s->fence) != 0) _exit(126);
        if (s->path) execve(s->path, s->argv, s->envp);
        execve(s->shell[0], s->shell, s->envp);
        _exit(127);
    }
    return pid;
#endif
}

// Starts a command that writes to `out`. With a fence that the system cannot enforce it does not start.
static pid_t proc_start(const uint8_t *cmd, size_t cmd_len, const uint8_t *cwd, size_t cwd_len, const uint8_t *fence, size_t fence_len, int out) {
    const struct fence *f = fence_len ? fence_of(fence, fence_len) : NULL;
    const char *profile = f ? fence_wrapper(f) : NULL;
    if (fence_len && !f) return -1;
    char *line = proc_dup_bytes(cmd, cmd_len), *dir = proc_dup_bytes(cwd, cwd_len);
    char **envp = proc_env_build(f ? fence_temp() : NULL, f && fence_strict(f));
    char *sh = (char *)proc_shell();
    char *plain[] = {sh, (char *)"-c", line, NULL};
    char *wrapped[] = {(char *)"/usr/bin/sandbox-exec", (char *)"-p", (char *)profile, sh, (char *)"-c", line, NULL};
    pid_t pid = -1;
    if (line && dir && envp) {
        struct start s = {NULL, g_dargv, profile ? wrapped : plain, envp, dir, profile ? NULL : f, out};
        if (!profile && proc_direct(cmd, cmd_len, envp)) s.path = g_dpath_name;
        pid = proc_start_child(&s);
    }
    free(line);
    free(dir);
    free(envp);
    return pid;
}

static int g_log = -1;

void sys_proc_log(const uint8_t *path, size_t len) {
    char *name = proc_dup_bytes(path, len);
    if (name) g_log = open(name, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC | O_NOFOLLOW, 0600);
    free(name);
}

int32_t sys_proc_spawn_in(const uint8_t *cmd, size_t cmd_len, const uint8_t *cwd, size_t cwd_len, const uint8_t *fence, size_t fence_len) {
    static int started;
    if (!cmd) return -1;
    if (!started) (void)atexit(sys_proc_shutdown);
    started = 1;
    sys_watch_children();
    proc_advance();
    int32_t slot = -1;
    for (int i = 0; i < PROC_SLOTS; i++)
        if (!g_slots[i].used) { slot = i; break; }
    int pfd[2];
    if (slot < 0 || pipe(pfd) != 0) return -1;
    int rfd = proc_move_high(pfd[0]), wfd = proc_move_high(pfd[1]);
    if (rfd >= 0) rfd = sys_spare_low(rfd);
    int fl = rfd < 0 || wfd < 0 ? -1 : fcntl(rfd, F_GETFL, 0);
    pid_t pid = -1;
    if (fl >= 0 && fcntl(rfd, F_SETFL, fl | O_NONBLOCK) == 0) pid = proc_start(cmd, cmd_len, cwd, cwd_len, fence, fence_len, wfd);
    close(wfd < 0 ? pfd[1] : wfd);
    if (pid <= 0) {
        close(rfd < 0 ? pfd[0] : rfd);
        return -1;
    }
    Slot *s = &g_slots[slot];
    if (slot >= g_top) g_top = slot + 1;
    proc_slot_reset(s);
    s->used = 1;
    s->fd = rfd;
    s->pid = pid;
    if (g_log >= 0) {
        char row[48];
        int n = snprintf(row, sizeof row, "%d %llu\n", (int)pid, (unsigned long long)sys_proc_born(pid));
        (void)!write(g_log, row, (size_t)n);
    }
    return slot;
}

int32_t sys_proc_spawn(const uint8_t *cmd, size_t cmd_len, const uint8_t *cwd, size_t cwd_len) {
    return sys_proc_spawn_in(cmd, cmd_len, cwd, cwd_len, NULL, 0);
}

int32_t sys_proc_detach(const uint8_t *cmd, size_t cmd_len, const uint8_t *cwd, size_t cwd_len, const uint8_t *fence, size_t fence_len,
                        const uint8_t *log, size_t log_len) {
    char *path = proc_dup_bytes(log, log_len);
    int out = path ? open(path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC | O_NOFOLLOW, 0600) : -1;
    free(path);
    if (out < 0) return -1;
    int high = proc_move_high(out);
    sys_watch_children();
    pid_t pid = high < 0 ? -1 : proc_start(cmd, cmd_len, cwd, cwd_len, fence, fence_len, high);
    close(high < 0 ? out : high);
    return pid;
}

uint64_t sys_proc_born(int32_t pid) {
    if (pid <= 0) return 0;
#if defined(__APPLE__)
    struct proc_bsdinfo info;
    if (proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &info, sizeof info) != (int)sizeof info || info.pbi_uid != getuid() || info.pbi_status == 5) return 0;
    return info.pbi_start_tvsec * 1000000u + info.pbi_start_tvusec;
#else
    char path[32], text[1024];
    snprintf(path, sizeof path, "/proc/%d/stat", pid);
    struct stat st;
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    ssize_t n = fstat(fd, &st) == 0 && st.st_uid == getuid() ? read(fd, text, sizeof text - 1) : 0;
    close(fd);
    text[n > 0 ? n : 0] = '\0';
    // The name in parentheses can hold anything; the state comes after it, and the start 19 fields later.
    char *at = strrchr(text, ')');
    if (!at || at[1] != ' ' || at[2] == 'Z') return 0;
    at++;
    for (int i = 0; i < 19 && at; i++) at = strchr(at + 1, ' ');
    if (!at) return 0;
    // By hand: strtoull of C23 is a function that only glibc 2.38 and later have.
    uint64_t start = 0;
    while (*++at >= '0' && *at <= '9') start = start * 10 + (uint64_t)(*at - '0');
    return start + 1;
#endif
}

int32_t sys_proc_stop(int32_t pid, uint64_t born) {
    static int32_t asked;
    if (born == 0 || sys_proc_born(pid) != born || getpgid(pid) != pid) return -1;
    int sig = asked == pid ? SIGKILL : SIGTERM;
    asked = pid;
    return kill(-pid, sig);
}

int64_t sys_proc_read(int32_t h, uint8_t *buf, size_t cap) {
    Slot *s = proc_slot(h);
    if (!s) return -1;
    proc_advance();
    if (s->reaped && s->eof) return -1;
    if (s->eof || !buf || cap == 0) return 0;
    if (s->fd < 0) return -1;
    ssize_t n = read(s->fd, buf, cap);
    if (n > 0) return (int64_t)n;
    if (n < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) return 0;
    proc_close_fd(s);
    s->eof = 1;
    return s->reaped ? -1 : 0;
}

int32_t sys_proc_exit(int32_t h) {
    Slot *s = proc_slot(h);
    if (!s) return -1;
    proc_advance();
    return s->reaped ? s->status : -1;
}

void sys_proc_kill(int32_t h) {
    Slot *s = proc_slot(h);
    if (!s) return;
    proc_advance();
    if (s->killed) return;
    s->killed = 1;
    if (!proc_group_alive(s->pid)) {
        s->kill_done = 1;
        return;
    }
    kill(-s->pid, SIGTERM);
    s->kill_done = 0;
    s->kill_ms = sys_now_ms() + PROC_KILL_MS;
}

void sys_proc_close(int32_t h) {
    Slot *s = proc_slot(h);
    if (!s) return;
    proc_advance();
    proc_close_fd(s);
    pid_t pid = s->pid;
    if (pid > 0) {
        if (!s->killed && (!s->reaped || proc_group_alive(pid))) {
            kill(-pid, SIGTERM);
            s->killed = 1;
            s->kill_ms = sys_now_ms() + PROC_KILL_MS;
        }
        if (s->killed && !s->kill_done && proc_group_alive(pid)) proc_retire(pid, s->kill_ms);
    }
    proc_slot_reset(s);
}

int32_t sys_proc_fds(int32_t *fds, int32_t cap) {
    proc_advance();
    int32_t n = 0;
    for (int i = 0; i < g_top && n < cap; i++) {
        Slot *s = &g_slots[i];
        if (s->used && s->fd >= 0 && !s->eof) fds[n++] = s->fd;
    }
    return n;
}
