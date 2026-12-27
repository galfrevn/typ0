#if defined(_WIN32)
// The terminal and the one blocking wait of the program, on Windows: console raw mode with virtual-terminal input,
// a Ctrl handler, and one wait over the handles of stdin, the children, the network pipes and a wake event.
#include "sys.h"
#include "winport.h"
#include "mcp.h"
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern int32_t sys_mcp_fds(int32_t *fds, int32_t cap);
extern int sys_net_wait_handles(HANDLE *hs, int32_t *slots, int cap);  // net.c: readable response pipes
extern void sys_net_ready(int32_t slot);

#define MAX_PROC_FDS 512
#define MAX_MCP_FDS 32

enum { SIG_RESIZE = 1u, SIG_QUIT = 2u, SIG_CHILD = 8u };

static int32_t g_mcp_watch = 0;
void sys_mcp_watch(int32_t delta) {
    int32_t next = g_mcp_watch + delta;
    g_mcp_watch = next < 0 ? 0 : next;
}

static volatile LONG g_pending;
static int g_raw_on;
static int g_pipe;
static int g_out_full;
static int g_children;
static volatile LONG g_stdin_eof;
static DWORD g_orig_mode;
static DWORD g_out_mode;
static int g_modes_known;
static HANDLE g_wake_ev;
static uint32_t g_last_size;
static int g_ctrl_on;
static int g_utf8_on;          // the console code pages are 65001, and the originals below are saved
static UINT g_orig_out_cp;     // 0 when no console gave one: nothing saved, nothing to put back
static UINT g_orig_in_cp;

static HANDLE std_in(void) { return GetStdHandle(STD_INPUT_HANDLE); }
static HANDLE std_out(void) { return GetStdHandle(STD_OUTPUT_HANDLE); }

static void wake_set(void) {
    InterlockedOr(&g_pending, 0);
    if (g_wake_ev) SetEvent(g_wake_ev);
}

static BOOL WINAPI ctrl_handler(DWORD type) {
    // Swallowed: sys_wait turns it into EV_QUIT, exactly as unix signals do.
    InterlockedOr(&g_pending, (LONG)SIG_QUIT);
    if (g_wake_ev) SetEvent(g_wake_ev);
    return TRUE;
}

static void ctrl_install(void) {
    if (g_ctrl_on) return;
    g_ctrl_on = 1;
    if (!g_wake_ev) g_wake_ev = CreateEvent(NULL, TRUE, FALSE, NULL);
    SetConsoleCtrlHandler(ctrl_handler, TRUE);
}

void sys_watch_children(void) { g_children = 1; }
void sys_watch_quit(void) { ctrl_install(); }

// All output goes out as raw bytes, so UTF-8 needs the console itself to say 65001: on a legacy code page
// (CP866 and the like) the box characters would be decoded to something else. Pipes never see the code page,
// so this changes nothing for a program that reads our stdout. Once only: the originals are saved here, and
// sys_term_exit puts them back. With no console attached both reads say 0 and nothing is marked done, so a
// later call may still succeed.
static void term_utf8_once(void) {
    if (g_utf8_on) return;
    UINT out_cp = GetConsoleOutputCP();
    UINT in_cp = GetConsoleCP();
    if (!out_cp && !in_cp) return;
    g_orig_out_cp = out_cp;
    g_orig_in_cp = in_cp;
    g_utf8_on = 1;  // done before the sets: a retry must never save 65001 as the original
    if (out_cp) SetConsoleOutputCP(65001);
    if (in_cp) SetConsoleCP(65001);
}

void sys_term_utf8(void) { term_utf8_once(); }

static void term_cp_restore(void) {
    if (!g_utf8_on) return;
    g_utf8_on = 0;
    if (g_orig_out_cp) SetConsoleOutputCP(g_orig_out_cp);
    if (g_orig_in_cp) SetConsoleCP(g_orig_in_cp);
}

static void term_cook(const void *text, size_t n) {
    const char *p = (const char *)text;
    if (!g_raw_on) return;
    if (g_modes_known) {
        SetConsoleMode(std_in(), g_orig_mode);
        DWORD mode;
        if (GetConsoleMode(std_out(), &mode)) SetConsoleMode(std_out(), g_out_mode);
    }
    while (n > 0) {
        ssize_t w = win_write(1, p, n);
        if (w > 0) { p += w; n -= (size_t)w; }
        else break;
    }
    g_raw_on = 0;
}

static const char RESTORE_SEQ[] = "\x1b[?2004l\x1b[?25h\x1b[?7h\x1b[<u";
static void term_restore(void) { term_cook(RESTORE_SEQ, sizeof(RESTORE_SEQ) - 1); }

void sys_term_cooked(void) { term_restore(); }

void sys_term_exit(const uint8_t *text, size_t len, int32_t code) {
    term_cook(text, len);  // the last text still goes out under 65001
    sys_proc_shutdown();
    sys_mcp_shutdown();
    term_cp_restore();  // also when term_cook never ran (not raw): the code pages were set all the same
    ExitProcess((UINT)code);
}

int32_t sys_term_raw(void) {
    HANDLE in = std_in();
    if (!win_handle_is_console(in)) return -1;
    term_utf8_once();
    DWORD orig;
    if (!GetConsoleMode(in, &orig)) return -1;
    g_orig_mode = orig;
    win_console_capture_mode(orig);
    DWORD out_mode = 0;
    HANDLE out = std_out();
    int out_known = GetConsoleMode(out, &out_mode) != 0;
    g_out_mode = out_known ? out_mode : 0;
    g_modes_known = 1;
    ctrl_install();
    // Handlers first, as on unix: a Ctrl+C in between would leave the console raw.
    g_raw_on = 1;
    DWORD mode = orig & ~(ENABLE_LINE_INPUT | ENABLE_ECHO_INPUT | ENABLE_PROCESSED_INPUT | ENABLE_MOUSE_INPUT | ENABLE_QUICK_EDIT_MODE);
    mode |= ENABLE_VIRTUAL_TERMINAL_INPUT;
    if (!SetConsoleMode(in, mode)) { g_raw_on = 0; return -1; }
    if (out_known) SetConsoleMode(out, out_mode | ENABLE_VIRTUAL_TERMINAL_PROCESSING);
    g_stdin_eof = 0;
    g_last_size = 0;
    return 0;
}

void sys_pipe_open(void) {
    ctrl_install();
    g_pipe = 1;
}

int64_t sys_pipe_write(const uint8_t *data, size_t len) {
    ssize_t n = win_write_nb(1, data, len);
    if (n < 0) { g_out_full = 0; return -1; }
    g_out_full = (size_t)n < len;
    return n;
}

uint32_t sys_term_size(void) {
    const HANDLE hs[3] = {std_out(), std_in(), GetStdHandle(STD_ERROR_HANDLE)};
    for (int i = 0; i < 3; i++) {
        CONSOLE_SCREEN_BUFFER_INFO info;
        if (hs[i] && GetConsoleScreenBufferInfo(hs[i], &info) && info.dwSize.X > 0 && info.dwSize.Y > 0)
            return ((uint32_t)info.dwSize.X << 16) | (uint32_t)info.dwSize.Y;
    }
    return (80u << 16) | 24u;
}

int32_t sys_is_tty(int32_t fd) { return win_isatty(fd); }

uint64_t sys_now_ms(void) { return (uint64_t)GetTickCount64(); }

uint64_t sys_unix_ms(void) {
    FILETIME ft;
    GetSystemTimeAsFileTime(&ft);
    uint64_t v = ((uint64_t)ft.dwHighDateTime << 32) | ft.dwLowDateTime;
    const uint64_t EPOCH = 116444736000000000ull;  // 1601 -> 1970 in 100ns units
    return v > EPOCH ? (v - EPOCH) / 10000u : 0;
}

int64_t sys_stdin_read(uint8_t *buf, size_t cap) {
    if (g_stdin_eof) return -1;
    if (!buf || cap == 0) return 0;
    ssize_t n = win_read(0, buf, cap);
    if (n > 0) return (int64_t)n;
    if (n == 0) {
        // End of the console buffer (Ctrl+D while cooked, a closed input): unix says the same either way.
        if (win_isatty(0)) return g_raw_on ? 0 : -1;
        g_stdin_eof = 1;
        return -1;
    }
    if (errno == EAGAIN || errno == EINTR) return 0;
    g_stdin_eof = 1;
    return -1;
}

int32_t sys_stdout_write(const uint8_t *data, size_t len) {
    if (len == 0) return 0;
    if (!data) return -1;
    return win_write(1, data, len) < 0 ? -1 : 0;
}

int32_t sys_stdin_ready(int32_t timeout_ms) {
    HANDLE h = std_in();
    if (!h) return 0;
    DWORD folded = WaitForSingleObject(h, timeout_ms < 0 ? INFINITE : (DWORD)timeout_ms);
    return folded == WAIT_OBJECT_0;
}

uint32_t sys_wait(int32_t timeout_ms) {
    if (!g_wake_ev) g_wake_ev = CreateEvent(NULL, TRUE, FALSE, NULL);
    uint64_t deadline = timeout_ms < 0 ? 0 : sys_now_ms() + (uint64_t)timeout_ms;
    for (;;) {
        uint32_t ev = 0;
        if (g_raw_on) {
            uint32_t size = sys_term_size();
            if (g_last_size && size != g_last_size) ev |= SYS_EV_RESIZE;
            g_last_size = size;
        }
        LONG bits = InterlockedExchange(&g_pending, 0);
        if (bits & (LONG)SIG_RESIZE) ev |= SYS_EV_RESIZE;
        if (bits & (LONG)SIG_QUIT) ev |= SYS_EV_QUIT;
        if (bits & (LONG)SIG_CHILD) ev |= SYS_EV_PROC;
        if (g_out_full && win_write_peek(1)) { g_out_full = 0; ev |= SYS_EV_STDOUT; }
        if (ev) return ev;

        int32_t fds[MAX_PROC_FDS + MAX_MCP_FDS];
        int children = 0, child_ms = -1;
        if (g_children) {
            // The fds first, as on unix: gathering them reaps children, and the timer must see that (a just-reaped
            // child is due its grace tick, not a long wait). There is no SIGCHLD here to end the wait on exit.
            children = sys_proc_fds(fds, MAX_PROC_FDS);
            if (g_mcp_watch > 0) children += sys_mcp_fds(fds + children, MAX_MCP_FDS);
            child_ms = sys_proc_timeout_ms();
        }

        enum { MAX_WAIT = 64 };
        HANDLE hs[MAX_WAIT];
        int tag[MAX_WAIT];  // 0 stdin, 1 wake, 1000+i child i, 2000+slot network
        int nh = 0;
        int watch_in = (g_raw_on || g_pipe) && !g_stdin_eof && std_in();
        if (watch_in && nh < MAX_WAIT) { hs[nh] = std_in(); tag[nh++] = 0; }
        if (g_wake_ev && nh < MAX_WAIT) { hs[nh] = g_wake_ev; tag[nh++] = 1; }
        int net_at = nh;
        HANDLE net_hs[MAX_WAIT];
        int32_t net_slots[MAX_WAIT];
        int nnet = sys_net_wait_handles(net_hs, net_slots, MAX_WAIT - nh > 0 ? MAX_WAIT - nh : 0);
        (void)net_at;
        for (int i = 0; i < nnet && nh < MAX_WAIT; i++) { hs[nh] = net_hs[i]; tag[nh] = 2000 + net_slots[i]; nh++; }
        for (int i = 0; i < children && nh < MAX_WAIT; i++) {
            HANDLE h = win_handle_of(fds[i]);
            if (h) { hs[nh] = h; tag[nh++] = 1000 + i; }
        }
        int crowded = children + nnet + 2 > MAX_WAIT;

        DWORD slice = INFINITE;
        if (timeout_ms >= 0) {
            uint64_t now = sys_now_ms();
            slice = now < deadline ? (DWORD)(deadline - now) : 0;
        }
        if (child_ms >= 0 && (slice == INFINITE || (DWORD)child_ms < slice)) slice = (DWORD)child_ms;
        if (g_raw_on && (slice == INFINITE || slice > 100)) slice = 100;  // resize has no handle: look every 100 ms
        if (crowded && (slice == INFINITE || slice > 20)) slice = 20;
        // No SIGCHLD ends this wait: a child that ends while a grandchild holds its pipe still has to be reaped.
        if (g_children && (slice == INFINITE || slice > 250)) slice = 250;

        DWORD r = nh ? WaitForMultipleObjects((DWORD)nh, hs, FALSE, slice) : WAIT_TIMEOUT;
        if (r == WAIT_TIMEOUT) {
            if (g_children) sys_proc_tick();
            // A proc timer drove (or shortened) this slice: hand back so the caller polls its jobs and observes
            // the reap/EOF the tick may have made, as a poll timeout does on unix. Equality with child_ms is not
            // the test: the resize/crowded/children caps may cut the slice below it, and the tick can still reap.
            if (child_ms >= 0) return 0;
            if (timeout_ms >= 0 && sys_now_ms() >= deadline) return 0;
            continue;
        }
        if (r < WAIT_OBJECT_0 || r >= WAIT_OBJECT_0 + (DWORD)nh) return 0;  // signalled by the Ctrl handler or broken
        int hit = (int)(r - WAIT_OBJECT_0);
        if (tag[hit] == 0) ev |= SYS_EV_STDIN;
        else if (tag[hit] == 1) { /* pending bits are read at the top */ }
        else if (tag[hit] >= 2000) { sys_net_ready(tag[hit] - 2000); ev |= SYS_EV_NET; }
        else ev |= SYS_EV_PROC;
        if (g_wake_ev) ResetEvent(g_wake_ev);
        if (ev && tag[hit] != 1) return ev;
        if (tag[hit] == 1) continue;
        return ev;
    }
}

int32_t sys_term_run(const uint8_t *cmd, size_t len) {
    if (!len || cmd[len - 1]) return -1;
    char *line = (char *)malloc(len);
    if (!line) return -1;
    memcpy(line, cmd, len - 1);
    line[len - 1] = 0;
    int raw = g_raw_on;
    term_restore();
    wchar_t *sh = win_find_sh();
    wchar_t *cmdline;
    if (sh) {
        wchar_t *arg = win_wide((const uint8_t *)line, (size_t)-1);
        char *argv[4] = {NULL, (char *)"-c", line, NULL};
        argv[0] = win_utf8(sh);
        cmdline = win_join_words(argv);
        free(arg);
        free(argv[0]);
    } else {
        wchar_t *arg = win_wide((const uint8_t *)line, (size_t)-1);
        wchar_t buf[MAX_PATH];
        if (!GetEnvironmentVariableW(L"ComSpec", buf, MAX_PATH)) wcscpy(buf, L"cmd.exe");
        size_t need = wcslen(buf) + wcslen(arg ? arg : L"") + 8;
        cmdline = (wchar_t *)malloc(need * sizeof *cmdline);
        if (cmdline) { wcscpy(cmdline, buf); wcscat(cmdline, L" /c "); wcscat(cmdline, arg ? arg : L""); }
        free(arg);
    }
    DWORD code = 1;
    if (cmdline) {
        STARTUPINFOW si = {sizeof si};
        PROCESS_INFORMATION pi;
        si.dwFlags = STARTF_USESTDHANDLES;
        si.hStdInput = std_in();
        si.hStdOutput = std_out();
        si.hStdError = GetStdHandle(STD_ERROR_HANDLE);
        BOOL inherit = TRUE;
        // CreateProcessW inherits only inheritable handles; console handles are fine either way.
        if (CreateProcessW(sh, cmdline, NULL, NULL, inherit, 0, NULL, NULL, &si, &pi)) {
            WaitForSingleObject(pi.hProcess, INFINITE);
            GetExitCodeProcess(pi.hProcess, &code);
            CloseHandle(pi.hThread);
            CloseHandle(pi.hProcess);
        }
    }
    free(sh);
    free(cmdline);
    free(line);
    if (raw) (void)sys_term_raw();
    return (int32_t)code;
}
#else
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
#include "mcp.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <paths.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

extern char **environ;

#define MAX_PROC_FDS 512
#define MAX_MCP_FDS 32

static int32_t g_mcp_watch = 0;

void sys_mcp_watch(int32_t delta) {
    int32_t next = g_mcp_watch + delta;
    g_mcp_watch = next < 0 ? 0 : next;
}

static const char RESTORE_SEQ[] = "\x1b[?2004l\x1b[?25h\x1b[?7h\x1b[<u";

enum { SIG_RESIZE = 1u, SIG_QUIT = 2u, SIG_CONT = 4u, SIG_CHILD = 8u };

static struct termios g_orig;
static struct termios g_raw;
static volatile sig_atomic_t g_raw_on;
static int g_stdin_tty = -1;
static volatile sig_atomic_t g_stdin_eof;
static volatile sig_atomic_t g_stdin_hup;
static int g_wake_r = -1;
static int g_wake_w = -1;
static atomic_uint g_pending;
static int g_pipe;
static int g_out_full;
static int g_children;  // before the first child there is nothing to ask proc.c and mcp.c

static void term_cook(const void *text, size_t n) {
    const char *p = text;
    if (!g_raw_on) return;
    (void)tcsetattr(STDIN_FILENO, TCSANOW, &g_orig);
    while (n > 0) {
        ssize_t w = write(STDOUT_FILENO, p, n);
        if (w > 0) {
            p += w;
            n -= (size_t)w;
        } else if (w == 0 || errno != EINTR) {
            break;
        }
    }
}

static void term_restore(void) {
    term_cook(RESTORE_SEQ, sizeof(RESTORE_SEQ) - 1);
    g_raw_on = 0;
}

void sys_term_cooked(void) { term_restore(); }

void sys_term_utf8(void) {}

// Not with exit: OpenSSL would clean up while a thread may still load it or use it, and crash.
void sys_term_exit(const uint8_t *text, size_t len, int32_t code) {
    term_cook(text, len);
    sys_proc_shutdown();
    sys_mcp_shutdown();
    _exit(code);
}

static void on_wake_signal(int sig) {
    int saved = errno;
    unsigned bits = sig == SIGCHLD ? SIG_CHILD
                  : sig == SIGWINCH ? SIG_RESIZE
                  : sig == SIGCONT ? (SIG_CONT | SIG_RESIZE) : SIG_QUIT;
    (void)atomic_fetch_or_explicit(&g_pending, bits, memory_order_relaxed);
    if (g_wake_w >= 0) {
        char byte = 0;
        (void)write(g_wake_w, &byte, 1);
    }
    errno = saved;
}

static void set_handler(int sig, void (*fn)(int), int flags) {
    struct sigaction sa = {.sa_handler = fn, .sa_flags = flags};
    (void)sigaction(sig, &sa, NULL);
}

// Without a handler the signal ends the program. SA_RESETHAND takes it away before, but not for SIGTRAP, the signal of a failed check on macOS.
static void on_fatal_signal(int sig) {
    term_restore();
    set_handler(sig, SIG_DFL, 0);
    (void)raise(sig);
}

static void on_stop_signal(int sig) {
    int saved = errno;
    (void)sig;
    term_cook(RESTORE_SEQ, sizeof(RESTORE_SEQ) - 1);
    (void)raise(SIGSTOP);
    errno = saved;
}

void sys_watch_children(void) {
    if (!g_children) set_handler(SIGCHLD, on_wake_signal, SA_NOCLDSTOP);
    g_children = 1;
}

// Signals write here to end a poll. Made by the first wait, after the first frame.
static void wake_pipe(void) {
    int p[2];
    if (g_wake_r >= 0 || pipe(p) != 0) return;
    for (int i = 0; i < 2; i++) {
        (void)fcntl(p[i], F_SETFL, O_NONBLOCK);
        (void)fcntl(p[i], F_SETFD, FD_CLOEXEC);
    }
    g_wake_r = p[0];
    g_wake_w = p[1];
}

static void drain_wake_pipe(void) {
    char buf[64];
    ssize_t n;
    do n = read(g_wake_r, buf, sizeof(buf));
    while (n > 0 || (n < 0 && errno == EINTR));
}

int32_t sys_term_raw(void) {
    static const uint8_t wake[] = {SIGWINCH, SIGTERM, SIGHUP, SIGINT, SIGCONT};
    static const uint8_t fatal[] = {SIGSEGV, SIGQUIT, SIGTRAP, SIGILL, SIGABRT, SIGBUS};
    if (tcgetattr(STDIN_FILENO, &g_orig) != 0) return -1;
    g_raw = g_orig;
    g_raw.c_lflag &= ~(tcflag_t)(ECHO | ECHONL | ICANON | ISIG | IEXTEN);
    g_raw.c_iflag &= ~(tcflag_t)(IXON | ICRNL);
    g_raw.c_oflag &= ~(tcflag_t)OPOST;
    g_raw.c_cc[VMIN] = 0;
    g_raw.c_cc[VTIME] = 0;
    // The handlers come first: a signal in between would leave the terminal raw.
    g_raw_on = 1;
    set_handler(SIGPIPE, SIG_IGN, 0);
    set_handler(SIGTSTP, on_stop_signal, 0);
    for (size_t i = 0; i < sizeof(wake); i++) set_handler(wake[i], on_wake_signal, 0);
    for (size_t i = 0; i < sizeof(fatal); i++) set_handler(fatal[i], on_fatal_signal, SA_RESETHAND | SA_NODEFER);
    if (tcsetattr(STDIN_FILENO, TCSANOW, &g_raw) != 0) {
        g_raw_on = 0;
        return -1;
    }
    g_stdin_tty = 1;
    g_stdin_eof = 0;
    g_stdin_hup = 0;
    return 0;
}

void sys_pipe_open(void) {
    static const uint8_t wake[] = {SIGTERM, SIGHUP, SIGINT};
    set_handler(SIGPIPE, SIG_IGN, 0);
    for (size_t i = 0; i < sizeof(wake); i++) set_handler(wake[i], on_wake_signal, 0);
    if (!isatty(STDOUT_FILENO)) (void)fcntl(STDOUT_FILENO, F_SETFL, fcntl(STDOUT_FILENO, F_GETFL) | O_NONBLOCK);
    g_pipe = 1;
}

int64_t sys_pipe_write(const uint8_t *data, size_t len) {
    ssize_t n;
    do n = write(STDOUT_FILENO, data, len);
    while (n < 0 && errno == EINTR);
    if (n < 0 && errno != EAGAIN && errno != EWOULDBLOCK) return -1;
    if (n < 0) n = 0;
    g_out_full = (size_t)n < len;
    return n;
}

uint32_t sys_term_size(void) {
    struct winsize ws;
    static const uint8_t fds[] = {STDOUT_FILENO, STDIN_FILENO, STDERR_FILENO};
    for (size_t i = 0; i < sizeof(fds); i++)
        if (ioctl(fds[i], TIOCGWINSZ, &ws) == 0 && ws.ws_col && ws.ws_row) return ((uint32_t)ws.ws_col << 16) | (uint32_t)ws.ws_row;
    return (80u << 16) | 24u;
}

int32_t sys_is_tty(int32_t fd) { return isatty(fd) == 1; }

uint64_t sys_now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

uint64_t sys_unix_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_REALTIME, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

int64_t sys_stdin_read(uint8_t *buf, size_t cap) {
    if (g_stdin_eof) return -1;
    if (buf == NULL || cap == 0) return 0;
    if (g_pipe && poll(&(struct pollfd){STDIN_FILENO, POLLIN, 0}, 1, 0) == 0) return 0;
    ssize_t n = read(STDIN_FILENO, buf, cap);
    if (n > 0) return (int64_t)n;
    if (n == 0) {
        if (g_stdin_tty < 0) g_stdin_tty = isatty(STDIN_FILENO) == 1 ? 1 : 0;
        if (g_stdin_tty && !g_stdin_hup) return g_raw_on ? 0 : -1;  // Ctrl+D, while the terminal edits the lines
        g_stdin_eof = 1;
        return -1;
    }
    if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) return 0;
    g_stdin_eof = 1;
    return -1;
}

int32_t sys_stdout_write(const uint8_t *data, size_t len) {
    if (len == 0) return 0;
    if (data == NULL) return -1;
    int wait = !g_raw_on;
    while (len > 0) {
        if (wait) {
            if (atomic_load_explicit(&g_pending, memory_order_relaxed) & SIG_QUIT) return -1;
            struct pollfd p = {STDOUT_FILENO, POLLOUT, 0};
            int pr = poll(&p, 1, 30000);
            if (pr < 0 && errno == EINTR) continue;
            if (pr <= 0 || !(p.revents & POLLOUT)) return -1;
        }
        size_t chunk = !g_raw_on && len > PIPE_BUF ? PIPE_BUF : len;
        ssize_t n = write(STDOUT_FILENO, data, chunk);
        if (n > 0) {
            data += n;
            len -= (size_t)n;
        } else if (n == 0 || (errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK)) {
            return -1;
        } else wait = 1;
    }
    return 0;
}

// Without raw mode a signal would end the program and leave its commands running.
void sys_watch_quit(void) {
    set_handler(SIGPIPE, SIG_IGN, 0);
    set_handler(SIGINT, on_wake_signal, 0);
    set_handler(SIGTERM, on_wake_signal, 0);
    set_handler(SIGHUP, on_wake_signal, 0);
    set_handler(SIGWINCH, on_wake_signal, 0);
}

int32_t sys_stdin_ready(int32_t timeout_ms) {
    struct pollfd p = {STDIN_FILENO, POLLIN, 0};
    return poll(&p, 1, timeout_ms) > 0;
}

uint32_t sys_wait(int32_t timeout_ms) {
    enum { IN, NET, WAKE, CHILD };
    uint64_t deadline = timeout_ms < 0 ? 0 : sys_now_ms() + (uint64_t)timeout_ms;
    wake_pipe();
    for (;;) {
        int32_t fds[MAX_PROC_FDS + MAX_MCP_FDS];
        int children = 0, child_ms = -1;
        if (g_children) {
            children = sys_proc_fds(fds, MAX_PROC_FDS);
            if (g_mcp_watch > 0) children += sys_mcp_fds(fds + children, MAX_MCP_FDS);
            child_ms = sys_proc_timeout_ms();
        }
        struct pollfd p[CHILD + MAX_PROC_FDS + MAX_MCP_FDS + 1];  // poll skips the ones below 0
        p[IN] = (struct pollfd){(g_raw_on || g_pipe) && !g_stdin_eof ? STDIN_FILENO : -1, POLLIN, 0};
        p[NET] = (struct pollfd){sys_net_wake_fd(), POLLIN, 0};
        p[WAKE] = (struct pollfd){g_wake_r, POLLIN, 0};
        for (int i = 0; i < children; i++) p[CHILD + i] = (struct pollfd){fds[i], POLLIN, 0};

        p[CHILD + children] = (struct pollfd){STDOUT_FILENO, POLLOUT, 0};

        int wait_ms = -1;
        if (timeout_ms >= 0) {
            uint64_t now = sys_now_ms();
            wait_ms = now < deadline ? (int)(deadline - now) : 0;
        }
        if (child_ms >= 0 && (wait_ms < 0 || child_ms < wait_ms)) wait_ms = child_ms;
#ifdef __APPLE__
        int wire_ms = sys_wire_tick();
        if (wire_ms >= 0 && (wait_ms < 0 || wire_ms < wait_ms)) wait_ms = wire_ms;
#endif
        if (atomic_load_explicit(&g_pending, memory_order_relaxed)) wait_ms = 0;

        int net = children || g_out_full ? -2 : sys_net_poll(p, wait_ms);
        int r = net == -2 ? poll(p, (nfds_t)(CHILD + children + g_out_full), wait_ms) : net;
        int failed = r < 0 && errno != EINTR;
        uint32_t ev = 0;
        if (r > 0) {
            if (p[IN].revents) ev |= SYS_EV_STDIN;
            if (p[IN].revents & (POLLHUP | POLLERR)) g_stdin_hup = 1;
            if (p[IN].revents & POLLNVAL) g_stdin_eof = 1;
            if (p[NET].revents) ev |= SYS_EV_NET;
            if (p[NET].revents && net == -2) sys_net_wake_drain();
            if (p[WAKE].revents) drain_wake_pipe();
            for (int i = 0; i < children; i++)
                if (p[CHILD + i].revents) ev |= SYS_EV_PROC;
        }
        if (r > 0 && net == -2 && g_out_full && p[CHILD + children].revents) {
            g_out_full = 0;
            ev |= SYS_EV_STDOUT;
        }
        unsigned bits = atomic_exchange_explicit(&g_pending, 0, memory_order_relaxed);
        if ((bits & SIG_CONT) && g_raw_on) (void)tcsetattr(STDIN_FILENO, TCSANOW, &g_raw);
        if (bits & SIG_RESIZE) ev |= SYS_EV_RESIZE;
        if (bits & SIG_QUIT) ev |= SYS_EV_QUIT;
        if (bits & SIG_CHILD) ev |= SYS_EV_PROC;
        if (r == 0 && ev == 0 && child_ms >= 0) sys_proc_tick();
        if (r == 0 || ev != 0 || failed) return ev;
    }
}

int32_t sys_term_run(const uint8_t *cmd, size_t len) {
    if (!len || cmd[len - 1]) return -1;
    char *argv[] = {"sh", "-c", (char *)cmd, NULL};
    int raw = g_raw_on;
    term_restore();
    pid_t pid;
    int st = -1;
    if (posix_spawn(&pid, _PATH_BSHELL, NULL, NULL, argv, environ) == 0) {
        while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
    }
    if (raw) (void)sys_term_raw();
    return st;
}
#endif

