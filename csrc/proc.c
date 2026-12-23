#define _GNU_SOURCE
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

#define PROC_SLOTS 16
#define PROC_GRACE_MS 200
#define PROC_KILL_MS 300
#define PROC_RETIRED 128

typedef struct {
    int used;
    int fd;
    pid_t pid;
    int reaped;
    int status;
    uint64_t reaped_ms;
    int eof;
    int killed;
    int kill_done;
    uint64_t kill_ms;
} Slot;

typedef struct {
    int used;
    pid_t pid;
    int reap;
    int kill_sent;
    uint64_t due;
} Retired;

static Slot g_slots[PROC_SLOTS];
static Retired g_retired[PROC_RETIRED];

static uint64_t proc_now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

static void proc_slot_reset(Slot *s) {
    s->used = 0;
    s->fd = -1;
    s->pid = -1;
    s->reaped = 0;
    s->status = 0;
    s->reaped_ms = 0;
    s->eof = 0;
    s->killed = 0;
    s->kill_done = 0;
    s->kill_ms = 0;
}

static void proc_capture(Slot *s) {
    int st = 0;
    pid_t r = waitpid(s->pid, &st, WNOHANG);
    if (r > 0) {
        s->reaped = 1;
        s->reaped_ms = proc_now_ms();
        if (WIFEXITED(st)) s->status = WEXITSTATUS(st);
        else if (WIFSIGNALED(st)) s->status = 128 + WTERMSIG(st);
        else s->status = 0;
    } else if (r < 0 && errno == ECHILD) {
        s->reaped = 1;
        s->reaped_ms = proc_now_ms();
        s->status = 127;
    }
}

static void proc_retire_remove(int i) {
    g_retired[i] = g_retired[PROC_RETIRED - 1];
    g_retired[PROC_RETIRED - 1].used = 0;
}

static void proc_retire_add(pid_t pid, int reap, uint64_t due) {
    for (int i = 0; i < PROC_RETIRED; i++) {
        if (!g_retired[i].used) {
            g_retired[i].used = 1;
            g_retired[i].pid = pid;
            g_retired[i].reap = reap;
            g_retired[i].kill_sent = 0;
            g_retired[i].due = due;
            return;
        }
    }
    // Table is full: finish this one directly so nothing leaks.
    if (pid > 0) kill(-pid, SIGKILL);
    if (reap) {
        int st = 0;
        while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
    }
}

static void proc_advance(void) {
    uint64_t now = proc_now_ms();
    for (int i = 0; i < PROC_SLOTS; i++) {
        Slot *s = &g_slots[i];
        if (!s->used) continue;
        if (!s->reaped && s->pid > 0) proc_capture(s);
        if (s->killed && !s->kill_done && s->pid > 0 && now >= s->kill_ms) {
            kill(-s->pid, SIGKILL);
            s->kill_done = 1;
        }
    }
    for (int i = 0; i < PROC_RETIRED; i++) {
        Retired *r = &g_retired[i];
        if (!r->used) continue;
        if (r->reap && r->pid > 0) {
            int st = 0;
            pid_t w = waitpid(r->pid, &st, WNOHANG);
            if (w > 0 || (w < 0 && errno == ECHILD)) r->reap = 0;
        }
        if (!r->kill_sent && now >= r->due) {
            if (r->pid > 0) kill(-r->pid, SIGKILL);
            r->kill_sent = 1;
        }
        if (!r->reap && r->kill_sent) proc_retire_remove(i--);
    }
}

static Slot *proc_slot(int32_t h) {
    if (h < 0 || h >= PROC_SLOTS) return NULL;
    if (!g_slots[h].used) return NULL;
    return &g_slots[h];
}

static int proc_move_high(int fd) {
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

static void proc_close_fd(Slot *s) {
    if (s->fd >= 0) {
        close(s->fd);
        s->fd = -1;
    }
}

static const char *proc_shell(void) {
    const char *s = getenv("SHELL");
    if (!s || s[0] != '/') return "/bin/sh";
    const char *base = strrchr(s, '/');
    base = base ? base + 1 : s;
    if (strcmp(base, "zsh") == 0 || strcmp(base, "bash") == 0) return s;
    return "/bin/sh";
}

static char *proc_dup_bytes(const uint8_t *p, size_t n) {
    char *out = (char *)malloc(n + 1);
    if (!out) return NULL;
    if (n > 0) memcpy(out, p, n);
    out[n] = '\0';
    return out;
}

static int proc_env_overridden(const char *e) {
    static const char *names[] = {"AI_AGENT", "PAGER", "GIT_PAGER", "GIT_TERMINAL_PROMPT", "TERM"};
    for (int i = 0; i < 5; i++) {
        size_t n = strlen(names[i]);
        if (strncmp(e, names[i], n) == 0 && e[n] == '=') return 1;
    }
    return 0;
}

static char **proc_env_build(void) {
    static const char *add[] = {
        "AI_AGENT=typ0", "PAGER=cat", "GIT_PAGER=cat", "GIT_TERMINAL_PROMPT=0", "TERM=dumb"
    };
    size_t keep = 0;
    if (environ) {
        for (char **e = environ; *e; e++) {
            if (!proc_env_overridden(*e)) keep++;
        }
    }
    char **out = (char **)malloc((keep + 6) * sizeof(char *));
    if (!out) return NULL;
    size_t k = 0;
    if (environ) {
        for (char **e = environ; *e; e++) {
            if (!proc_env_overridden(*e)) out[k++] = *e;
        }
    }
    for (int i = 0; i < 5; i++) out[k++] = (char *)add[i];
    out[k] = NULL;
    return out;
}

static int proc_spawn_child(const char *shell, char *cmd, char *cwd, char **envp,
                            int rfd, int wfd, pid_t *pid_out) {
    char *argv[4];
    argv[0] = (char *)shell;
    argv[1] = (char *)"-c";
    argv[2] = cmd;
    argv[3] = NULL;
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
    if (!bad && posix_spawn_file_actions_addopen(&fa, 0, "/dev/null", O_RDONLY, 0) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_adddup2(&fa, wfd, 1) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_adddup2(&fa, wfd, 2) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_addclose(&fa, rfd) != 0) bad = 1;
    if (!bad && posix_spawn_file_actions_addclose(&fa, wfd) != 0) bad = 1;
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
    if (!bad) rc = posix_spawn(&pid, shell, &fa, &attr, argv, envp);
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
        if (dn < 0) _exit(127);
        if (dup2(dn, 0) < 0) _exit(127);
        if (dn > 2) close(dn);
        if (dup2(wfd, 1) < 0) _exit(127);
        if (dup2(wfd, 2) < 0) _exit(127);
        if (wfd > 2) close(wfd);
        if (rfd > 2) close(rfd);
        execve(shell, argv, envp);
        _exit(127);
    }
    *pid_out = pid;
    return 0;
#endif
}

int32_t sys_proc_spawn(const uint8_t *cmd, size_t cmd_len, const uint8_t *cwd, size_t cwd_len) {
    if (!cmd) return -1;
    proc_advance();
    char *cmdz = proc_dup_bytes(cmd, cmd_len);
    if (!cmdz) return -1;
    char *cwdz = NULL;
    if (cwd && cwd_len > 0) {
        cwdz = proc_dup_bytes(cwd, cwd_len);
        if (!cwdz) {
            free(cmdz);
            return -1;
        }
    }
    char **envp = proc_env_build();
    if (!envp) {
        free(cmdz);
        free(cwdz);
        return -1;
    }
    int32_t slot = -1;
    for (int i = 0; i < PROC_SLOTS; i++) {
        if (!g_slots[i].used) {
            slot = i;
            break;
        }
    }
    if (slot < 0) {
        free(cmdz);
        free(cwdz);
        free(envp);
        return -1;
    }
    int pfd[2];
    if (pipe(pfd) != 0) {
        free(cmdz);
        free(cwdz);
        free(envp);
        return -1;
    }
    int rfd = proc_move_high(pfd[0]);
    int wfd = proc_move_high(pfd[1]);
    if (rfd < 0 || wfd < 0) {
        if (rfd >= 0) close(rfd);
        if (wfd >= 0) close(wfd);
        free(cmdz);
        free(cwdz);
        free(envp);
        return -1;
    }
    int fl = fcntl(rfd, F_GETFL);
    if (fl < 0 || fcntl(rfd, F_SETFL, fl | O_NONBLOCK) < 0) {
        close(rfd);
        close(wfd);
        free(cmdz);
        free(cwdz);
        free(envp);
        return -1;
    }
    pid_t pid = -1;
    int rc = proc_spawn_child(proc_shell(), cmdz, cwdz, envp, rfd, wfd, &pid);
    close(wfd);
    free(cmdz);
    free(cwdz);
    free(envp);
    if (rc != 0 || pid <= 0) {
        close(rfd);
        return -1;
    }
    Slot *s = &g_slots[slot];
    proc_slot_reset(s);
    s->used = 1;
    s->fd = rfd;
    s->pid = pid;
    return slot;
}

int64_t sys_proc_read(int32_t h, uint8_t *buf, size_t cap) {
    Slot *s = proc_slot(h);
    if (!s) return -1;
    proc_advance();
    if (s->eof || s->fd < 0) return -1;
    if (!buf || cap == 0) {
        if (s->reaped && proc_now_ms() >= s->reaped_ms + PROC_GRACE_MS) {
            proc_close_fd(s);
            s->eof = 1;
            return -1;
        }
        return 0;
    }
    if (s->reaped && proc_now_ms() >= s->reaped_ms + PROC_GRACE_MS) {
        proc_close_fd(s);
        s->eof = 1;
        return -1;
    }
    ssize_t n = read(s->fd, buf, cap);
    if (n > 0) return (int64_t)n;
    if (n == 0) {
        proc_close_fd(s);
        s->eof = 1;
        return -1;
    }
    if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) {
        if (s->reaped && proc_now_ms() >= s->reaped_ms + PROC_GRACE_MS) {
            proc_close_fd(s);
            s->eof = 1;
            return -1;
        }
        return 0;
    }
    proc_close_fd(s);
    s->eof = 1;
    return -1;
}

int32_t sys_proc_exit(int32_t h) {
    Slot *s = proc_slot(h);
    if (!s) return -1;
    proc_advance();
    if (!s->reaped) proc_capture(s);
    if (!s->reaped) return -1;
    return s->status;
}

void sys_proc_kill(int32_t h) {
    Slot *s = proc_slot(h);
    if (!s) return;
    proc_advance();
    if (s->killed) return;
    if (s->pid > 0) kill(-s->pid, SIGTERM);
    s->killed = 1;
    s->kill_done = 0;
    s->kill_ms = proc_now_ms() + PROC_KILL_MS;
}

void sys_proc_close(int32_t h) {
    Slot *s = proc_slot(h);
    if (!s) return;
    proc_advance();
    proc_close_fd(s);
    if (s->pid > 0) {
        if (!s->reaped) {
            uint64_t due;
            if (s->killed) {
                due = s->kill_ms;
            } else {
                kill(-s->pid, SIGTERM);
                due = proc_now_ms() + PROC_KILL_MS;
            }
            proc_retire_add(s->pid, 1, due);
        } else if (s->killed && !s->kill_done) {
            proc_retire_add(s->pid, 0, s->kill_ms);
        }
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
