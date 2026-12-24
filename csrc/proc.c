#define _GNU_SOURCE
#include "sys.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#if defined(__APPLE__)
#include <spawn.h>
#endif

extern char **environ;
extern int32_t mcp_timeout_ms_internal(void);
extern void mcp_tick_internal(void);

#define PROC_SLOTS 16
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
static Retired g_retired[PROC_RETIRED];
static int g_wake_r = -1, g_wake_w = -1;

static void proc_slot_reset(Slot *s) { memset(s, 0, sizeof(*s)); s->fd = -1; s->pid = -1; }

static int proc_status(int st) {
    return WIFEXITED(st) ? WEXITSTATUS(st) : WIFSIGNALED(st) ? 128 + WTERMSIG(st) : 0;
}

static int proc_group_alive(pid_t pid) { return pid > 0 && (kill(-pid, 0) == 0 || errno == EPERM); }

static void proc_sigchld(int sig) {
    int saved = errno;
    char b = 0;
    (void)sig;
    if (g_wake_w >= 0) (void)write(g_wake_w, &b, 1);
    errno = saved;
}

static void proc_shutdown(void) {
    for (int i = 0; i < PROC_SLOTS; i++) if (g_slots[i].used && g_slots[i].pid > 0) kill(-g_slots[i].pid, SIGKILL);
    for (int i = 0; i < PROC_RETIRED; i++) if (g_retired[i].pid > 0) kill(-g_retired[i].pid, SIGKILL);
}

static int proc_wake_init(void) {
    if (g_wake_r >= 0) return 0;
    int p[2];
    if (pipe(p) != 0) return -1;
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = proc_sigchld;
    sa.sa_flags = SA_NOCLDSTOP;
    sigemptyset(&sa.sa_mask);
    if (sys_fd_flags(p[0]) != 0 || sys_fd_flags(p[1]) != 0 ||
        sigaction(SIGCHLD, &sa, NULL) != 0) {
        close(p[0]);
        close(p[1]);
        return -1;
    }
    g_wake_r = p[0];
    g_wake_w = p[1];
    (void)atexit(proc_shutdown);
    return 0;
}

int32_t sys_proc_wake_fd(void) { return g_wake_r; }

void sys_proc_wake_drain(void) {
    if (g_wake_r < 0) return;
    char buf[64];
    for (;;) {
        ssize_t n = read(g_wake_r, buf, sizeof(buf));
        if (n > 0 || (n < 0 && errno == EINTR)) continue;
        break;
    }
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
        for (int i = 0; i < PROC_SLOTS; i++) {
            Slot *s = &g_slots[i];
            if (!s->used || s->reaped || s->pid != p) continue;
            s->reaped = 1;
            s->reaped_ms = now;
            s->status = proc_status(st);
            break;
        }
    }
    for (int i = 0; i < PROC_SLOTS; i++) {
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
    for (int i = 0; i < PROC_SLOTS; i++) {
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
    cached = access("/bin/bash", X_OK) == 0 ? "/bin/bash" : "/bin/sh";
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

static int proc_env_overridden(const char *e) {
    static const char *names[] = {"AI_AGENT", "PAGER", "GIT_PAGER", "GIT_TERMINAL_PROMPT", "TERM", "BASH_ENV", "ENV"};
    for (int i = 0; i < 7; i++) {
        size_t n = strlen(names[i]);
        if (strncmp(e, names[i], n) == 0 && e[n] == '=') return 1;
    }
    return 0;
}

static char **proc_env_build(void) {
    static const char *add[] = {
        "AI_AGENT=1", "PAGER=cat", "GIT_PAGER=cat", "GIT_TERMINAL_PROMPT=0", "TERM=dumb"
    };
    size_t keep = 0;
    if (environ)
        for (char **e = environ; *e; e++)
            if (!proc_env_overridden(*e)) keep++;
    char **out = (char **)malloc((keep + 6) * sizeof(char *));
    if (!out) return NULL;
    size_t k = 0;
    if (environ)
        for (char **e = environ; *e; e++)
            if (!proc_env_overridden(*e)) out[k++] = *e;
    for (int i = 0; i < 5; i++) out[k++] = (char *)add[i];
    out[k] = NULL;
    return out;
}

static int g_devnull = -1;

static int proc_spawn_child(const char *path, char **argv, char *cwd, char **envp,
                            int rfd, int wfd, pid_t *pid_out) {
#if defined(__APPLE__)
    (void)rfd;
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
    if (cwd && cwd[0] && posix_spawn_file_actions_addchdir_np(&fa, cwd) != 0) bad = 1;
#pragma clang diagnostic pop
    if (!bad && posix_spawn_file_actions_adddup2(&fa, g_devnull, 0) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_adddup2(&fa, wfd, 1) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_adddup2(&fa, wfd, 2) != 0) bad = 1;
    short flags = POSIX_SPAWN_SETSID | POSIX_SPAWN_CLOEXEC_DEFAULT;
    sigset_t defs;
    sigemptyset(&defs);
    sigaddset(&defs, SIGPIPE);
    sigaddset(&defs, SIGINT);
    sigaddset(&defs, SIGQUIT);
    sigaddset(&defs, SIGTERM);
    sigaddset(&defs, SIGHUP);
    sigaddset(&defs, SIGWINCH);
    if (!bad && posix_spawnattr_setsigdefault(&attr, &defs) != 0) bad = 1;
    if (!bad) flags |= POSIX_SPAWN_SETSIGDEF;
    if (!bad && posix_spawnattr_setflags(&attr, flags) != 0) bad = 1;
    pid_t pid = -1;
    int rc = bad ? -1 : posix_spawn(&pid, path, &fa, &attr, argv, envp);
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&attr);
    if (bad || rc != 0) return -1;
    *pid_out = pid;
    return 0;
#else
    pid_t pid = fork();
    if (pid < 0) return -1;
    if (pid == 0) {
        setsid();
        if (cwd && cwd[0] && chdir(cwd) != 0) _exit(127);
        int dn = open("/dev/null", O_RDONLY);
        if (dn < 0 || dup2(dn, 0) < 0) _exit(127);
        if (dn > 2) close(dn);
        if (dup2(wfd, 1) < 0 || dup2(wfd, 2) < 0) _exit(127);
        if (wfd > 2) close(wfd);
        if (rfd > 2) close(rfd);
        struct sigaction sa;
        memset(&sa, 0, sizeof(sa));
        sa.sa_handler = SIG_DFL;
        sigemptyset(&sa.sa_mask);
        const int sigs[] = {SIGPIPE, SIGINT, SIGQUIT, SIGTERM, SIGHUP, SIGWINCH, SIGCONT, SIGCHLD};
        for (size_t i = 0; i < sizeof(sigs) / sizeof(sigs[0]); i++) sigaction(sigs[i], &sa, NULL);
        sigset_t none;
        sigemptyset(&none);
        sigprocmask(SIG_SETMASK, &none, NULL);
        execve(path, argv, envp);
        _exit(127);
    }
    *pid_out = pid;
    return 0;
#endif
}

int32_t sys_proc_spawn(const uint8_t *cmd, size_t cmd_len, const uint8_t *cwd, size_t cwd_len) {
    if (!cmd || proc_wake_init() != 0) return -1;
    proc_advance();
    int32_t slot = -1;
    for (int i = 0; i < PROC_SLOTS; i++)
        if (!g_slots[i].used) { slot = i; break; }
    if (slot < 0) return -1;
    char *cmdz = NULL, *cwdz = NULL;
    char **envp = NULL;
    int rfd = -1, wfd = -1;
    pid_t pid = -1;
    cmdz = proc_dup_bytes(cmd, cmd_len);
    if (!cmdz) goto fail;
    if (cwd && cwd_len > 0 && !(cwdz = proc_dup_bytes(cwd, cwd_len))) goto fail;
    envp = proc_env_build();
    if (!envp) goto fail;
    int pfd[2];
    if (pipe(pfd) != 0) goto fail;
    rfd = pfd[0];
    wfd = pfd[1];
    int nr = proc_move_high(rfd);
    if (nr < 0) close(rfd);
    rfd = nr;
    if (rfd < 0) goto fail;
    nr = proc_move_high(wfd);
    if (nr < 0) close(wfd);
    wfd = nr;
    if (wfd < 0) goto fail;
    int fl = fcntl(rfd, F_GETFL, 0);
    if (fl < 0 || fcntl(rfd, F_SETFL, fl | O_NONBLOCK) < 0) goto fail;
    int rc = -1;
    if (proc_direct(cmd, cmd_len, envp)) rc = proc_spawn_child(g_dpath_name, g_dargv, cwdz, envp, rfd, wfd, &pid);
    if (rc != 0) {
        char *shell = (char *)proc_shell();
        char *argv[4] = {shell, (char *)"-c", cmdz, NULL};
        rc = proc_spawn_child(shell, argv, cwdz, envp, rfd, wfd, &pid);
    }
    close(wfd);
    wfd = -1;
    free(cmdz); free(cwdz); free(envp);
    cmdz = NULL; cwdz = NULL; envp = NULL;
    if (rc != 0 || pid <= 0) goto fail;
    Slot *s = &g_slots[slot];
    proc_slot_reset(s);
    s->used = 1;
    s->fd = rfd;
    s->pid = pid;
    return slot;
fail:
    if (rfd >= 0) close(rfd);
    if (wfd >= 0) close(wfd);
    free(cmdz);
    free(cwdz);
    free(envp);
    return -1;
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
    if (!fds || cap <= 0) return 0;
    int32_t n = 0;
    for (int i = 0; i < PROC_SLOTS && n < cap; i++) {
        Slot *s = &g_slots[i];
        if (s->used && s->fd >= 0 && !s->eof) fds[n++] = s->fd;
    }
    return n;
}
