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

#include "mcp.h"
#include "sys.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

extern char **environ;

#define MCP_SLOTS 32
#define MCP_RETIRED 64
#define MCP_KILL_MS 300

typedef struct {
    int used;
    int in_fd;
    int out_fd;
    pid_t pid;
    int reaped;
    int out_eof;
    int killed;
    uint64_t kill_ms;
    int kill_done;
} Slot;

typedef struct {
    int used;
    pid_t pid;
    int reap;
    int kill_sent;
    uint64_t due;
} Retired;

static Slot g_slots[MCP_SLOTS];
static Retired g_retired[MCP_RETIRED];
static int g_sigpipe_done;
static int g_shutdown_done;

static void mcp_kill_group(pid_t pid, int sig) {
    if (pid <= 0) return;
    (void)kill(-pid, sig);
    (void)kill(pid, sig);
}

static void mcp_shutdown(void) {
    for (int i = 0; i < MCP_SLOTS; i++)
        if (g_slots[i].used) mcp_kill_group(g_slots[i].pid, SIGKILL);
    for (int i = 0; i < MCP_RETIRED; i++)
        if (g_retired[i].used) mcp_kill_group(g_retired[i].pid, SIGKILL);
}

static uint64_t mcp_now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

static void mcp_retire_add(pid_t pid, int reap, uint64_t due) {
    for (int i = 0; i < MCP_RETIRED; i++) {
        if (!g_retired[i].used) {
            g_retired[i].used = 1;
            g_retired[i].pid = pid;
            g_retired[i].reap = reap;
            g_retired[i].kill_sent = 0;
            g_retired[i].due = due;
            return;
        }
    }
    mcp_kill_group(pid, SIGKILL);
    if (reap && pid > 0) {
        int st = 0;
        (void)waitpid(pid, &st, WNOHANG);
    }
}

static void mcp_advance(void) {
    uint64_t now = mcp_now_ms();
    for (int i = 0; i < MCP_SLOTS; i++) {
        Slot *s = &g_slots[i];
        if (!s->used || s->reaped || s->pid <= 0) continue;
        int st = 0;
        pid_t r = waitpid(s->pid, &st, WNOHANG);
        if (r > 0 || (r < 0 && errno == ECHILD)) s->reaped = 1;
    }
    for (int i = 0; i < MCP_RETIRED; i++) {
        Retired *r = &g_retired[i];
        if (!r->used) continue;
        if (r->reap && r->pid > 0) {
            int st = 0;
            pid_t w = waitpid(r->pid, &st, WNOHANG);
            if (w > 0 || (w < 0 && errno == ECHILD)) r->reap = 0;
        }
        if (!r->kill_sent && now >= r->due) {
            mcp_kill_group(r->pid, SIGKILL);
            r->kill_sent = 1;
        }
        if (!r->reap && r->kill_sent) r->used = 0;
    }
}

static Slot *mcp_slot(int32_t h) {
    if (h < 0 || h >= MCP_SLOTS) return NULL;
    if (!g_slots[h].used) return NULL;
    return &g_slots[h];
}

static void mcp_slot_reset(Slot *s) {
    s->used = 0;
    s->in_fd = -1;
    s->out_fd = -1;
    s->pid = -1;
    s->reaped = 0;
    s->out_eof = 0;
    s->killed = 0;
    s->kill_ms = 0;
    s->kill_done = 0;
}

static void mcp_close_fd(int *fd) {
    if (*fd >= 0) {
        close(*fd);
        *fd = -1;
    }
}

static int mcp_move_high(int fd) {
    if (fd < 3) {
        int n = fcntl(fd, F_DUPFD_CLOEXEC, 3);
        if (n < 0) return -1;
        close(fd);
        fd = n;
    }
    int fl = fcntl(fd, F_GETFD);
    if (fl < 0) return -1;
    if (fcntl(fd, F_SETFD, fl | FD_CLOEXEC) < 0) return -1;
    return fd;
}

static int mcp_nonblock(int fd) {
    int fl = fcntl(fd, F_GETFL, 0);
    if (fl < 0 || fcntl(fd, F_SETFL, fl | O_NONBLOCK) < 0) return -1;
    return 0;
}

static char *mcp_dup(const uint8_t *p, size_t n) {
    if (!p && n) return NULL;
    char *out = (char *)malloc(n + 1);
    if (!out) return NULL;
    if (n) memcpy(out, p, n);
    out[n] = '\0';
    return out;
}

// Split a block of NUL-terminated entries; a final NUL ends the last entry.
static char **mcp_entries(char *copy, size_t n) {
    if (!copy) return NULL;
    size_t cnt = 0;
    size_t pos = 0;
    while (pos < n) {
        while (pos < n && copy[pos] != '\0') pos++;
        cnt++;
        if (pos < n) pos++;
    }
    char **out = (char **)malloc((cnt + 1) * sizeof(char *));
    if (!out) return NULL;
    size_t k = 0;
    pos = 0;
    while (pos < n) {
        size_t start = pos;
        while (pos < n && copy[pos] != '\0') pos++;
        out[k++] = copy + start;
        if (pos < n) pos++;
    }
    out[k] = NULL;
    return out;
}

static char **mcp_env_build(char *ecopy, size_t env_len, int *ok_out) {
    *ok_out = 0;
    char **ov = NULL;
    size_t ovn = 0;
    if (ecopy && env_len > 0) {
        ov = mcp_entries(ecopy, env_len);
        if (!ov) return NULL;
        for (size_t r = 0; ov[r]; r++) {
            char *eq = strchr(ov[r], '=');
            if (eq && eq != ov[r]) ov[ovn++] = ov[r];
        }
        ov[ovn] = NULL;
    }
    size_t keep = 0;
    if (environ) {
        for (char **e = environ; *e; e++) {
            const char *eq = strchr(*e, '=');
            size_t nl = eq ? (size_t)(eq - *e) : strlen(*e);
            int over = 0;
            for (size_t j = 0; j < ovn; j++) {
                const char *oeq = strchr(ov[j], '=');
                size_t ol = oeq ? (size_t)(oeq - ov[j]) : strlen(ov[j]);
                if (ol == nl && memcmp(ov[j], *e, nl) == 0) {
                    over = 1;
                    break;
                }
            }
            if (!over) keep++;
        }
    }
    char **envp = (char **)malloc((keep + ovn + 1) * sizeof(char *));
    if (!envp) {
        free(ov);
        return NULL;
    }
    size_t k = 0;
    if (environ) {
        for (char **e = environ; *e; e++) {
            const char *eq = strchr(*e, '=');
            size_t nl = eq ? (size_t)(eq - *e) : strlen(*e);
            int over = 0;
            for (size_t j = 0; j < ovn; j++) {
                const char *oeq = strchr(ov[j], '=');
                size_t ol = oeq ? (size_t)(oeq - ov[j]) : strlen(ov[j]);
                if (ol == nl && memcmp(ov[j], *e, nl) == 0) {
                    over = 1;
                    break;
                }
            }
            if (!over) envp[k++] = *e;
        }
    }
    for (size_t j = 0; j < ovn; j++) envp[k++] = ov[j];
    envp[k] = NULL;
    free(ov);
    *ok_out = 1;
    return envp;
}

static int mcp_spawn_child(char **argv, char **envp, char *cwd,
                           int in_r, int out_w, int in_w, int out_r, pid_t *pid_out) {
#if defined(__APPLE__)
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
    if (!bad && posix_spawn_file_actions_adddup2(&fa, in_r, 0) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_adddup2(&fa, out_w, 1) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_addopen(&fa, 2, "/dev/null", O_WRONLY, 0) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_addclose(&fa, in_r) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_addclose(&fa, out_w) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_addclose(&fa, in_w) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_addclose(&fa, out_r) != 0) bad = 1;
    short flags = POSIX_SPAWN_SETSID;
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
    int rc = -1;
    if (!bad) rc = posix_spawnp(&pid, argv[0], &fa, &attr, argv, envp);
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&attr);
    if (bad || rc != 0 || pid <= 0) return -1;
    *pid_out = pid;
    return 0;
#else
    pid_t pid = fork();
    if (pid < 0) return -1;
    if (pid == 0) {
        setsid();
        signal(SIGPIPE, SIG_DFL);
        signal(SIGINT, SIG_DFL);
        signal(SIGQUIT, SIG_DFL);
        signal(SIGTERM, SIG_DFL);
        signal(SIGHUP, SIG_DFL);
        signal(SIGWINCH, SIG_DFL);
        if (cwd && cwd[0] && chdir(cwd) != 0) _exit(127);
        if (dup2(in_r, 0) < 0) _exit(127);
        if (dup2(out_w, 1) < 0) _exit(127);
        int dn = open("/dev/null", O_WRONLY);
        if (dn < 0) _exit(127);
        if (dup2(dn, 2) < 0) _exit(127);
        if (dn > 2) close(dn);
        if (in_r > 2) close(in_r);
        if (out_w > 2) close(out_w);
        if (in_w > 2) close(in_w);
        if (out_r > 2) close(out_r);
        execvp(argv[0], argv);
        _exit(127);
    }
    *pid_out = pid;
    return 0;
#endif
}

int32_t sys_mcp_spawn(const uint8_t *argv, size_t argv_len,
                      const uint8_t *env, size_t env_len,
                      const uint8_t *cwd, size_t cwd_len) {
    if (!argv || argv_len == 0) return -1;
    if (!g_shutdown_done) {
        g_shutdown_done = 1;
        (void)atexit(mcp_shutdown);
        sys_watch_children();
    }
    if (!g_sigpipe_done) {
        g_sigpipe_done = 1;
        struct sigaction sa;
        memset(&sa, 0, sizeof(sa));
        sa.sa_handler = SIG_IGN;
        sigemptyset(&sa.sa_mask);
        (void)sigaction(SIGPIPE, &sa, NULL);
    }
    mcp_advance();
    int32_t slot = -1;
    for (int i = 0; i < MCP_SLOTS; i++) {
        if (!g_slots[i].used) {
            slot = i;
            break;
        }
    }
    if (slot < 0) return -1;
    char *acopy = mcp_dup(argv, argv_len);
    char *ecopy = env_len ? mcp_dup(env, env_len) : NULL;
    char *cwdz = cwd_len ? mcp_dup(cwd, cwd_len) : NULL;
    char **av = acopy ? mcp_entries(acopy, argv_len) : NULL;
    int env_ok = 0;
    char **envp = mcp_env_build(ecopy, env_len, &env_ok);
    if (!acopy || !av || !av[0] || !av[0][0] || (env_len && !ecopy) || (cwd_len && !cwdz) || !env_ok) {
        free(acopy);
        free(ecopy);
        free(cwdz);
        free(av);
        free(envp);
        return -1;
    }
    int pin[2], pout[2];
    if (pipe(pin) != 0) {
        free(acopy);
        free(ecopy);
        free(cwdz);
        free(av);
        free(envp);
        return -1;
    }
    if (pipe(pout) != 0) {
        close(pin[0]);
        close(pin[1]);
        free(acopy);
        free(ecopy);
        free(cwdz);
        free(av);
        free(envp);
        return -1;
    }
    int in_r = mcp_move_high(pin[0]);
    int in_w = mcp_move_high(pin[1]);
    int out_r = mcp_move_high(pout[0]);
    int out_w = mcp_move_high(pout[1]);
    if (in_r < 0 || in_w < 0 || out_r < 0 || out_w < 0 ||
        mcp_nonblock(in_w) != 0 || mcp_nonblock(out_r) != 0) {
        if (in_r >= 0) close(in_r);
        if (in_w >= 0) close(in_w);
        if (out_r >= 0) close(out_r);
        if (out_w >= 0) close(out_w);
        free(acopy);
        free(ecopy);
        free(cwdz);
        free(av);
        free(envp);
        return -1;
    }
    pid_t pid = -1;
    int rc = mcp_spawn_child(av, envp, cwdz, in_r, out_w, in_w, out_r, &pid);
    close(in_r);
    close(out_w);
    free(acopy);
    free(ecopy);
    free(cwdz);
    free(av);
    free(envp);
    if (rc != 0 || pid <= 0) {
        close(in_w);
        close(out_r);
        return -1;
    }
    Slot *s = &g_slots[slot];
    mcp_slot_reset(s);
    s->used = 1;
    s->in_fd = in_w;
    s->out_fd = out_r;
    s->pid = pid;
    return slot;
}

int64_t sys_mcp_read(int32_t h, uint8_t *buf, size_t cap) {
    Slot *s = mcp_slot(h);
    if (!s) return -1;
    mcp_advance();
    if (s->out_eof || s->out_fd < 0) return -1;
    if (!buf || cap == 0) return 0;
    ssize_t n = read(s->out_fd, buf, cap);
    if (n > 0) return (int64_t)n;
    if (n == 0) {
        mcp_close_fd(&s->out_fd);
        s->out_eof = 1;
        return -1;
    }
    if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) return 0;
    mcp_close_fd(&s->out_fd);
    s->out_eof = 1;
    return -1;
}

int64_t sys_mcp_write(int32_t h, const uint8_t *data, size_t len) {
    Slot *s = mcp_slot(h);
    if (!s) return -1;
    mcp_advance();
    if (s->in_fd < 0) return -1;
    if (!data || len == 0) return 0;
    ssize_t n = write(s->in_fd, data, len);
    if (n >= 0) return (int64_t)n;
    if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) return 0;
    mcp_close_fd(&s->in_fd);
    return -1;
}

void sys_mcp_close(int32_t h) {
    Slot *s = mcp_slot(h);
    if (!s) return;
    mcp_advance();
    mcp_close_fd(&s->in_fd);
    mcp_close_fd(&s->out_fd);
    if (s->pid > 0) {
        if (!s->reaped) {
            mcp_kill_group(s->pid, SIGTERM);
            mcp_retire_add(s->pid, 1, mcp_now_ms() + MCP_KILL_MS);
        } else {
            mcp_retire_add(s->pid, 0, mcp_now_ms() + MCP_KILL_MS);
        }
    }
    mcp_slot_reset(s);
}

int32_t sys_mcp_fds(int32_t *fds, int32_t cap) {
    mcp_advance();
    if (!fds || cap <= 0) return 0;
    int32_t n = 0;
    for (int i = 0; i < MCP_SLOTS && n < cap; i++) {
        Slot *s = &g_slots[i];
        if (s->used && s->out_fd >= 0 && !s->out_eof) fds[n++] = s->out_fd;
    }
    return n;
}

int32_t mcp_timeout_ms_internal(void) {
    uint64_t now = mcp_now_ms(), best = 0;
    int has = 0;
    for (int i = 0; i < MCP_RETIRED; i++) {
        Retired *r = &g_retired[i];
        if (!r->used) continue;
        uint64_t due = r->kill_sent ? now + 10 : r->due;
        if (!has || due < best) { best = due; has = 1; }
    }
    if (!has) return -1;
    if (best <= now) return 0;
    uint64_t rem = best - now;
    return rem > 0x7fffffffu ? 0x7fffffff : (int32_t)rem;
}

void mcp_tick_internal(void) { mcp_advance(); }
