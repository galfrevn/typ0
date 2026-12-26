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

#if defined(_WIN32)
#include "winport.h"
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#else
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

extern char **environ;

#define MCP_OPEN 32
#define MCP_SLOTS 96  // some are for servers on their way out
#define MCP_KILL_MS 300

// A server keeps its slot after it was closed, until it is dead. No pid: the slot is free.
typedef struct {
    pid_t pid;
    int in_fd, out_fd;
    int reaped, closed, killed;
    uint64_t kill_ms;
#if defined(_WIN32)
    HANDLE hproc, hjob;
#endif
} Slot;
#if defined(_WIN32)
static HANDLE g_mcp_hproc, g_mcp_hjob;
static void mcp_signal_soft(pid_t pid) { (void)GenerateConsoleCtrlEvent(CTRL_BREAK_EVENT, (DWORD)pid); }
static void mcp_signal_hard(Slot *s) { if (s->hjob) TerminateJobObject(s->hjob, 1); }
#endif

static Slot g_slots[MCP_SLOTS];

#if defined(_WIN32)
void sys_mcp_shutdown(void) {
    for (Slot *s = g_slots; s < g_slots + MCP_SLOTS; s++)
        if (s->pid && s->hjob) TerminateJobObject(s->hjob, 1);
}
#else
static void mcp_kill_group(pid_t pid, int sig) {
    (void)kill(-pid, sig);
    (void)kill(pid, sig);
}

void sys_mcp_shutdown(void) {
    for (Slot *s = g_slots; s < g_slots + MCP_SLOTS; s++)
        if (s->pid) mcp_kill_group(s->pid, SIGKILL);
}
#endif

void mcp_tick_internal(void) {
    uint64_t now = sys_now_ms();
    for (Slot *s = g_slots; s < g_slots + MCP_SLOTS; s++) {
        if (!s->pid) continue;
#if defined(_WIN32)
        if (!s->reaped && s->hproc) s->reaped = WaitForSingleObject(s->hproc, 0) == WAIT_OBJECT_0;
#else
        int st;
        // proc.c waits for any child, so this one can be gone already, which is an error here.
        if (!s->reaped) s->reaped = waitpid(s->pid, &st, WNOHANG) != 0;
#endif
        if (!s->closed) continue;
        if (!s->killed && now >= s->kill_ms) {
#if defined(_WIN32)
            mcp_signal_hard(s);
#else
            mcp_kill_group(s->pid, SIGKILL);
#endif
            s->killed = 1;
        }
        if (s->reaped && s->killed) {
            s->pid = 0;
#if defined(_WIN32)
            if (s->hjob) CloseHandle(s->hjob);
            if (s->hproc) CloseHandle(s->hproc);
            s->hjob = NULL;
            s->hproc = NULL;
#endif
        }
    }
}

static Slot *mcp_slot(int32_t h) {
    mcp_tick_internal();
    return h < 0 || h >= MCP_SLOTS || !g_slots[h].pid || g_slots[h].closed ? NULL : &g_slots[h];
}

static void mcp_close_fd(int *fd) {
    if (*fd >= 0) close(*fd);
    *fd = -1;
}

#if defined(_WIN32)
// The fd table only hands out handles above the standard ones, and pipe reads never wait.
static int mcp_move_high(int fd) { return fd; }
static int mcp_nonblock(int fd) { (void)fd; return 1; }
#else
// The same file above stdin, stdout and stderr, and closed in every child.
static int mcp_move_high(int fd) {
    int n = fcntl(fd, F_DUPFD_CLOEXEC, 3);
    close(fd);
    return n;
}

static int mcp_nonblock(int fd) {
    int fl = fcntl(fd, F_GETFL, 0);
    return fl >= 0 && fcntl(fd, F_SETFL, fl | O_NONBLOCK) >= 0;
}
#endif

// Splits a block of entries that each end in a NUL. Returns the end of the list.
static char **mcp_entries(char **out, char *p, const char *end) {
    for (; p < end; p += strlen(p) + 1) *out++ = p;
    return out;
}

static int mcp_spawn_child(char **argv, char **envp, const char *cwd, int in_r, int out_w, pid_t *pid) {
#if defined(__APPLE__)
    posix_spawn_file_actions_t fa;
    posix_spawnattr_t attr;
    if (posix_spawn_file_actions_init(&fa) != 0) return -1;
    if (posix_spawnattr_init(&attr) != 0) {
        posix_spawn_file_actions_destroy(&fa);
        return -1;
    }
    sigset_t defs;
    sigemptyset(&defs);
    sigaddset(&defs, SIGPIPE);
    sigaddset(&defs, SIGINT);
    sigaddset(&defs, SIGQUIT);
    sigaddset(&defs, SIGTERM);
    sigaddset(&defs, SIGHUP);
    sigaddset(&defs, SIGWINCH);
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    int bad = (*cwd && posix_spawn_file_actions_addchdir_np(&fa, cwd))
#pragma clang diagnostic pop
        || posix_spawn_file_actions_adddup2(&fa, in_r, 0)
        || posix_spawn_file_actions_adddup2(&fa, out_w, 1)
        || posix_spawn_file_actions_addopen(&fa, 2, "/dev/null", O_WRONLY, 0)
        || posix_spawnattr_setsigdefault(&attr, &defs)
        || posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSID | POSIX_SPAWN_SETSIGDEF)
        || posix_spawnp(pid, argv[0], &fa, &attr, argv, envp);
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&attr);
    return bad ? -1 : 0;
#elif defined(_WIN32)
    g_mcp_hproc = NULL;
    g_mcp_hjob = NULL;
    wchar_t *name_w = win_wide((const uint8_t *)argv[0], (size_t)-1);
    wchar_t *cwd_w = cwd && *cwd ? win_wide((const uint8_t *)cwd, (size_t)-1) : NULL;
    wchar_t exe[MAX_PATH];
    const wchar_t *exe_path = NULL;
    int via_cmd = 0;
    if (name_w && (wcschr(name_w, L'\\') || wcschr(name_w, L'/'))) {
        wcscpy(exe, name_w);
        exe_path = exe;
        const wchar_t *dot = wcsrchr(exe, L'.');
        const wchar_t *base = exe;
        for (const wchar_t *q = exe; *q; q++) if (*q == L'\\' || *q == L'/') base = q + 1;
        dot = wcsrchr(base, L'.');
        via_cmd = dot && (_wcsicmp(dot, L".bat") == 0 || _wcsicmp(dot, L".cmd") == 0);
    } else if (name_w) {
        // PATH the way the shell searches it: folder by folder, the name with each PATHEXT extension in order.
        // SearchPathW takes one extension, not the PATHEXT list, so the list is walked here, skipping folders named like the program.
        wchar_t pathext[1024];
        const wchar_t *exts = L".exe;.cmd;.bat;.com";
        DWORD pe = GetEnvironmentVariableW(L"PATHEXT", pathext, (DWORD)(sizeof pathext / sizeof *pathext));
        if (pe > 0 && pe < sizeof pathext / sizeof *pathext) exts = pathext;
        const wchar_t *base = name_w;
        for (const wchar_t *p = name_w; *p; p++) if (*p == L'\\' || *p == L'/') base = p + 1;
        int has_ext = wcsrchr(base, L'.') != NULL;
        wchar_t pathbuf[32768];
        DWORD pn = GetEnvironmentVariableW(L"PATH", pathbuf, (DWORD)(sizeof pathbuf / sizeof *pathbuf));
        int found = 0;
        if (pn > 0 && pn < sizeof pathbuf / sizeof *pathbuf) {
            // Both lists split by hand into tables first: two wcstok_s streams interleaved lose their place in this CRT.
            wchar_t *dirs[512];
            size_t ndirs = 0;
            for (wchar_t *p = pathbuf; *p && ndirs < sizeof dirs / sizeof *dirs;) {
                if (*p != L';') {
                    dirs[ndirs++] = p;
                    while (*p && *p != L';') p++;
                }
                if (*p == L';') *p++ = 0;
            }
            wchar_t extbuf[1024];
            wcscpy(extbuf, exts);
            wchar_t *ext_list[32];
            size_t nexts = 0;
            if (has_ext) {
                ext_list[nexts++] = L"";
            } else {
                for (wchar_t *p = extbuf; *p && nexts < sizeof ext_list / sizeof *ext_list;) {
                    ext_list[nexts++] = p;
                    while (*p && *p != L';') p++;
                    if (*p == L';') *p++ = 0;
                }
                if (!nexts) ext_list[nexts++] = L".exe";
            }
            for (size_t di = 0; di < ndirs && !found; di++) {
                for (size_t ei = 0; ei < nexts && !found; ei++) {
                    wchar_t cand[MAX_PATH];
                    size_t dl = wcslen(dirs[di]), nl = wcslen(name_w), el = wcslen(ext_list[ei]);
                    if (dl + 1 + nl + el < MAX_PATH) {
                        wcscpy(cand, dirs[di]);
                        if (dl && cand[dl - 1] != L'\\' && cand[dl - 1] != L'/') wcscat(cand, L"\\");
                        wcscat(cand, name_w);
                        wcscat(cand, ext_list[ei]);
                        DWORD a = GetFileAttributesW(cand);
                        if (a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY)) {
                            wcscpy(exe, cand);
                            exe_path = exe;
                            const wchar_t *dot = wcsrchr(exe, L'.');
                            via_cmd = dot && (_wcsicmp(dot, L".bat") == 0 || _wcsicmp(dot, L".cmd") == 0);
                            found = 1;
                        }
                    }
                }
            }
        }
        if (!found && wcslen(name_w) < MAX_PATH) {
            wcscpy(exe, name_w);
            exe_path = exe;
        }
    }
    wchar_t *cmdline = NULL;
    wchar_t comspec[MAX_PATH];
    if (via_cmd) {
        if (!GetEnvironmentVariableW(L"ComSpec", comspec, MAX_PATH)) wcscpy(comspec, L"cmd.exe");
        wchar_t *words = win_join_words(argv);
        if (words) {
            size_t need = wcslen(comspec) + 5 + wcslen(words) + 1;
            cmdline = (wchar_t *)malloc(need * sizeof *cmdline);
            if (cmdline) { wcscpy(cmdline, comspec); wcscat(cmdline, L" /c "); wcscat(cmdline, words); }
            free(words);
        }
    } else if (exe_path) {
        cmdline = win_join_words(argv);
    }
    wchar_t *envb = NULL;
    int have_env = win_build_env(envp, &envb) == 0;
    HANDLE err = win_nul_handle(1);
    STARTUPINFOW si = {sizeof si};
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = win_handle_of(in_r);
    si.hStdOutput = win_handle_of(out_w);
    si.hStdError = err;
    PROCESS_INFORMATION pi;
    BOOL made = cmdline && have_env && si.hStdInput && si.hStdOutput && err
        && CreateProcessW(via_cmd ? NULL : exe_path, cmdline, NULL, NULL, TRUE,
                          CREATE_NEW_PROCESS_GROUP | CREATE_UNICODE_ENVIRONMENT,
                          envb, cwd_w, &si, &pi);
    if (err) CloseHandle(err);
    free(name_w);
    free(cwd_w);
    free(cmdline);
    free(envb);
    if (!made) return -1;
    CloseHandle(pi.hThread);
    g_mcp_hproc = pi.hProcess;
    HANDLE job = CreateJobObjectW(NULL, NULL);
    if (job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION info;
        memset(&info, 0, sizeof info);
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(job, JobObjectExtendedLimitInformation, &info, sizeof info);
        if (AssignProcessToJobObject(job, pi.hProcess)) g_mcp_hjob = job;
        else CloseHandle(job);
    }
    *pid = (pid_t)pi.dwProcessId;
    return 0;
#else
    *pid = fork();
    if (*pid != 0) return *pid < 0 ? -1 : 0;
    setsid();
    const int sigs[] = {SIGPIPE, SIGINT, SIGQUIT, SIGTERM, SIGHUP, SIGWINCH};
    for (size_t i = 0; i < sizeof sigs / sizeof *sigs; i++) signal(sigs[i], SIG_DFL);
    if ((*cwd && chdir(cwd) != 0) || dup2(in_r, 0) < 0 || dup2(out_w, 1) < 0) _exit(127);
    int null = open("/dev/null", O_WRONLY); // after those two, so that it cannot be one of them
    if (null < 0 || dup2(null, 2) < 0) _exit(127);
    if (null > 2) close(null);
    execvpe(argv[0], argv, envp);
    _exit(127);
#endif
}

int32_t sys_mcp_spawn(const uint8_t *argv, size_t argv_len,
                      const uint8_t *env, size_t env_len,
                      const uint8_t *cwd, size_t cwd_len) {
    static int started;
    if (argv_len == 0 || !argv[0]) return -1;
    if (!started) {
        started = 1;
#if defined(_WIN32)
        sys_watch_children();
#else
        (void)atexit(sys_mcp_shutdown);
        sys_watch_children();
        struct sigaction sa;
        memset(&sa, 0, sizeof(sa));
        sa.sa_handler = SIG_IGN;
        (void)sigaction(SIGPIPE, &sa, NULL);
#endif
    }
    mcp_tick_internal();
    int32_t slot = -1, live = 0;
    for (int32_t i = MCP_SLOTS - 1; i >= 0; i--) {
        if (!g_slots[i].pid) slot = i;
        else live += !g_slots[i].closed;
    }
    if (slot < 0 || live >= MCP_OPEN) return -1;

    // One block for the texts and one for the lists: the arguments, a NULL, and the environment with ours at its end.
    size_t inherited = 0;
    while (environ[inherited]) inherited++;
    char *text = calloc(argv_len + env_len + cwd_len + 3, 1);
    char **list = calloc(argv_len + env_len + inherited + 2, sizeof *list);
    int in[2] = {-1, -1}, out[2] = {-1, -1};
    pid_t pid = 0;
    int ok = 0;
#if defined(_WIN32)
    if (text && list && win_pipe_ex(in, 1, 0) == 0 && win_pipe_ex(out, 0, 1) == 0) {
#else
    if (text && list && pipe(in) == 0 && pipe(out) == 0) {
#endif
        char *envs = text + argv_len + 1, *dir = envs + env_len + 1;
        memcpy(text, argv, argv_len);
        if (env_len) memcpy(envs, env, env_len);
        if (cwd_len) memcpy(dir, cwd, cwd_len);
        char **envp = mcp_entries(list, text, text + argv_len) + 1, **k = envp;
        for (char **e = environ; *e; e++) {
            size_t n = strcspn(*e, "=");
            char *p = envs;
            while (p < dir - 1 && (strncmp(p, *e, n) != 0 || p[n] != '=')) p += strlen(p) + 1;
            if (p >= dir - 1) *k++ = *e;
        }
        for (char *p = envs; p < dir - 1; p += strlen(p) + 1)
            if (*p != '=' && strchr(p, '=')) *k++ = p;
        for (int i = 0; i < 2; i++) {
            in[i] = mcp_move_high(in[i]);
            out[i] = mcp_move_high(out[i]);
        }
        ok = in[0] >= 0 && in[1] >= 0 && out[0] >= 0 && out[1] >= 0 && mcp_nonblock(in[1]) && mcp_nonblock(out[0])
            && mcp_spawn_child(list, envp, dir, in[0], out[1], &pid) == 0;
    }
    free(text);
    free(list);
    mcp_close_fd(&in[0]);
    mcp_close_fd(&out[1]);
    if (!ok) {
        mcp_close_fd(&in[1]);
        mcp_close_fd(&out[0]);
        return -1;
    }
    g_slots[slot] = (Slot){.pid = pid, .in_fd = in[1], .out_fd = out[0]};
#if defined(_WIN32)
    g_slots[slot].hproc = g_mcp_hproc;
    g_slots[slot].hjob = g_mcp_hjob;
    g_mcp_hproc = NULL;
    g_mcp_hjob = NULL;
#endif
    return slot;
}

int64_t sys_mcp_read(int32_t h, uint8_t *buf, size_t cap) {
    Slot *s = mcp_slot(h);
    if (!s || s->out_fd < 0) return -1;
    ssize_t n = read(s->out_fd, buf, cap);
    if (n > 0) return n;
    if (n < 0 && (errno == EINTR || errno == EAGAIN)) return 0;
    mcp_close_fd(&s->out_fd);
    return -1;
}

int64_t sys_mcp_write(int32_t h, const uint8_t *data, size_t len) {
    Slot *s = mcp_slot(h);
    if (!s || s->in_fd < 0) return -1;
#if defined(_WIN32)
    ssize_t n = win_write_nb(s->in_fd, data, len);
    if (n >= 0) return n;
    mcp_close_fd(&s->in_fd);
    return -1;
#else
    ssize_t n = write(s->in_fd, data, len);
    if (n >= 0) return n;
    if (errno == EINTR || errno == EAGAIN) return 0;
    mcp_close_fd(&s->in_fd);
    return -1;
#endif
}

void sys_mcp_close(int32_t h) {
    Slot *s = mcp_slot(h);
    if (!s) return;
    mcp_close_fd(&s->in_fd);
    mcp_close_fd(&s->out_fd);
#if defined(_WIN32)
    if (!s->reaped) mcp_signal_soft(s->pid);
#else
    if (!s->reaped) mcp_kill_group(s->pid, SIGTERM);
#endif
    s->closed = 1;
    s->kill_ms = sys_now_ms() + MCP_KILL_MS;
}

int32_t sys_mcp_fds(int32_t *fds, int32_t cap) {
    mcp_tick_internal();
    int32_t n = 0;
    for (Slot *s = g_slots; s < g_slots + MCP_SLOTS && n < cap; s++)
        if (s->pid && s->out_fd >= 0) fds[n++] = s->out_fd;
    return n;
}

int32_t mcp_timeout_ms_internal(void) {
    uint64_t now = sys_now_ms();
    int32_t best = -1;
    for (Slot *s = g_slots; s < g_slots + MCP_SLOTS; s++) {
        if (!s->pid || !s->closed) continue;
        int32_t ms = s->killed ? 10 : s->kill_ms > now ? (int32_t)(s->kill_ms - now) : 0;
        if (best < 0 || ms < best) best = ms;
    }
    return best;
}
