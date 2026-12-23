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
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdatomic.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

extern char **environ;

#define MAX_PROC_FDS 64
#define MAX_MCP_FDS 32

static int32_t g_mcp_watch = 0;

void sys_mcp_watch(int32_t delta) {
    int32_t next = g_mcp_watch + delta;
    g_mcp_watch = next < 0 ? 0 : next;
}

static const char RESTORE_SEQ[] = "\x1b[?2004l\x1b[?25h\x1b[?7h\x1b[<u";

enum { SIG_RESIZE = 1u, SIG_QUIT = 2u, SIG_CONT = 4u };

static struct termios g_orig;
static struct termios g_raw;
static volatile sig_atomic_t g_raw_on;
static int g_stdin_tty = -1;
static volatile sig_atomic_t g_stdin_eof;
static volatile sig_atomic_t g_stdin_hup;
static int g_sig_r = -1;
static int g_sig_w = -1;
static atomic_uint g_pending;

static void write_all_fd(int fd, const char *p, size_t n) {
    while (n > 0) {
        ssize_t w = write(fd, p, n);
        if (w > 0) {
            p += w;
            n -= (size_t)w;
        } else if (w < 0 && errno == EINTR) {
            continue;
        } else {
            break;
        }
    }
}

void sys_term_restore(void) {
    if (!g_raw_on) return;
    g_raw_on = 0;
    (void)tcsetattr(STDIN_FILENO, TCSANOW, &g_orig);
    write_all_fd(STDOUT_FILENO, RESTORE_SEQ, sizeof(RESTORE_SEQ) - 1);
}

static void on_wake_signal(int sig) {
    int saved = errno;
    unsigned bits = sig == SIGWINCH ? SIG_RESIZE : (sig == SIGCONT ? (SIG_CONT | SIG_RESIZE) : SIG_QUIT);
    (void)atomic_fetch_or_explicit(&g_pending, bits, memory_order_relaxed);
    if (g_sig_w >= 0) {
        char byte = 0;
        (void)write(g_sig_w, &byte, 1);
    }
    errno = saved;
}

static void on_fatal_signal(int sig) {
    sys_term_restore();
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = SIG_DFL;
    sigemptyset(&sa.sa_mask);
    (void)sigaction(sig, &sa, NULL);
    sigset_t ss;
    sigemptyset(&ss);
    sigaddset(&ss, sig);
    (void)sigprocmask(SIG_UNBLOCK, &ss, NULL);
    (void)raise(sig);
    _exit(128 + sig);
}

static void on_stop_signal(int sig) {
    int saved = errno;
    if (g_raw_on) {
        (void)tcsetattr(STDIN_FILENO, TCSANOW, &g_orig);
        write_all_fd(STDOUT_FILENO, RESTORE_SEQ, sizeof(RESTORE_SEQ) - 1);
    }
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = SIG_DFL;
    sigemptyset(&sa.sa_mask);
    (void)sigaction(sig, &sa, NULL);
    sigset_t ss;
    sigemptyset(&ss);
    sigaddset(&ss, sig);
    (void)sigprocmask(SIG_UNBLOCK, &ss, NULL);
    (void)raise(sig);
    errno = saved;
}

static int set_handler(int sig, void (*fn)(int)) {
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = fn;
    sigemptyset(&sa.sa_mask);
    return sigaction(sig, &sa, NULL);
}

int32_t sys_fd_flags(int32_t fd) {
    int fl = fcntl(fd, F_GETFL, 0);
    if (fl < 0 || fcntl(fd, F_SETFL, fl | O_NONBLOCK) < 0) return -1;
    int fdfl = fcntl(fd, F_GETFD, 0);
    if (fdfl < 0 || fcntl(fd, F_SETFD, fdfl | FD_CLOEXEC) < 0) return -1;
    return 0;
}

static void drain_signal_pipe(void) {
    if (g_sig_r < 0) return;
    char buf[64];
    for (;;) {
        ssize_t n = read(g_sig_r, buf, sizeof(buf));
        if (n > 0) continue;
        if (n < 0 && errno == EINTR) continue;
        break;
    }
}

int32_t sys_term_raw(void) {
    (void)set_handler(SIGPIPE, SIG_IGN);
    (void)waitpid(-1, NULL, WNOHANG);  // the child that unpacked the program
    if (!isatty(STDIN_FILENO)) return -1;
    if (g_raw_on) return 0;
    if (g_sig_r < 0) {
        int p[2];
        if (pipe(p) != 0) return -1;
        if (sys_fd_flags(p[0]) != 0 || sys_fd_flags(p[1]) != 0) {
            close(p[0]);
            close(p[1]);
            return -1;
        }
        g_sig_r = p[0];
        g_sig_w = p[1];
    }
    if (tcgetattr(STDIN_FILENO, &g_orig) != 0) return -1;
    g_raw = g_orig;
    g_raw.c_lflag &= ~(tcflag_t)(ECHO | ECHONL | ICANON | ISIG | IEXTEN);
    g_raw.c_iflag &= ~(tcflag_t)(IXON | ICRNL);
    g_raw.c_oflag &= ~(tcflag_t)OPOST;
    g_raw.c_cc[VMIN] = 0;
    g_raw.c_cc[VTIME] = 0;
    if (tcsetattr(STDIN_FILENO, TCSANOW, &g_raw) != 0) return -1;

    int ok = set_handler(SIGWINCH, on_wake_signal) == 0 &&
             set_handler(SIGTERM, on_wake_signal) == 0 &&
             set_handler(SIGHUP, on_wake_signal) == 0 &&
             set_handler(SIGINT, on_wake_signal) == 0 &&
             set_handler(SIGCONT, on_wake_signal) == 0 &&
             set_handler(SIGSEGV, on_fatal_signal) == 0 &&
             set_handler(SIGQUIT, on_fatal_signal) == 0 &&
             set_handler(SIGTRAP, on_fatal_signal) == 0 &&
             set_handler(SIGILL, on_fatal_signal) == 0 &&
             set_handler(SIGABRT, on_fatal_signal) == 0 &&
             set_handler(SIGBUS, on_fatal_signal) == 0 &&
             set_handler(SIGTSTP, on_stop_signal) == 0;
    if (!ok) {
        (void)tcsetattr(STDIN_FILENO, TCSANOW, &g_orig);
        return -1;
    }
    atomic_store_explicit(&g_pending, 0, memory_order_relaxed);
    g_stdin_tty = 1;
    g_stdin_eof = 0;
    g_stdin_hup = 0;
    g_raw_on = 1;
    return 0;
}

uint32_t sys_term_size(void) {
    struct winsize ws;
    if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws) != 0 || ws.ws_col == 0 || ws.ws_row == 0) {
        if (ioctl(STDIN_FILENO, TIOCGWINSZ, &ws) != 0 || ws.ws_col == 0 || ws.ws_row == 0)
            return (80u << 16) | 24u;
    }
    return ((uint32_t)ws.ws_col << 16) | (uint32_t)ws.ws_row;
}

int32_t sys_is_tty(int32_t fd) {
    if (fd < 0) return 0;
    return isatty((int)fd) == 1 ? 1 : 0;
}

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
    ssize_t n = read(STDIN_FILENO, buf, cap);
    if (n > 0) return (int64_t)n;
    if (n == 0) {
        if (g_stdin_tty < 0) g_stdin_tty = isatty(STDIN_FILENO) == 1 ? 1 : 0;
        if (g_stdin_tty && !g_stdin_hup) return 0;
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
    while (len > 0) {
        ssize_t n = write(STDOUT_FILENO, data, len);
        if (n > 0) {
            data += n;
            len -= (size_t)n;
        } else if (n < 0 && errno == EINTR) {
            continue;
        } else if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            struct pollfd p = {STDOUT_FILENO, POLLOUT, 0};
            int pr = poll(&p, 1, -1);
            if (pr < 0 && errno == EINTR) continue;
            if (pr <= 0 || (p.revents & (POLLERR | POLLHUP | POLLNVAL))) return -1;
        } else {
            return -1;
        }
    }
    return 0;
}

uint32_t sys_wait(int32_t timeout_ms) {
    uint64_t deadline = 0;
    if (timeout_ms >= 0) deadline = sys_now_ms() + (uint64_t)timeout_ms;

    for (;;) {
        int32_t proc_fds[MAX_PROC_FDS];
        int proc_avail = sys_proc_fds(proc_fds, MAX_PROC_FDS);
        if (proc_avail < 0) proc_avail = 0;
        if (proc_avail > MAX_PROC_FDS) proc_avail = MAX_PROC_FDS;

        int32_t mcp_fds[MAX_MCP_FDS];
        int mcp_avail = 0;
        if (g_mcp_watch > 0) {
            mcp_avail = sys_mcp_fds(mcp_fds, MAX_MCP_FDS);
            if (mcp_avail < 0) mcp_avail = 0;
            if (mcp_avail > MAX_MCP_FDS) mcp_avail = MAX_MCP_FDS;
        }

        struct pollfd pfds[MAX_PROC_FDS + MAX_MCP_FDS + 5];
        nfds_t nf = 0;
        int i_stdin = -1, i_net = -1, i_proc = -1, i_mcp = -1, i_wake = -1, i_pwake = -1;
        if (!g_stdin_eof) {
            i_stdin = (int)nf;
            pfds[nf++] = (struct pollfd){STDIN_FILENO, POLLIN, 0};
        }
        int net_fd = sys_net_wake_fd();
        if (net_fd >= 0) {
            i_net = (int)nf;
            pfds[nf++] = (struct pollfd){net_fd, POLLIN, 0};
        }
        i_proc = (int)nf;
        int proc_count = 0;
        for (int i = 0; i < proc_avail; i++) {
            if (proc_fds[i] < 0) continue;
            pfds[nf++] = (struct pollfd){proc_fds[i], POLLIN, 0};
            proc_count++;
        }
        i_mcp = (int)nf;
        int mcp_count = 0;
        for (int i = 0; i < mcp_avail; i++) {
            if (mcp_fds[i] < 0) continue;
            pfds[nf++] = (struct pollfd){mcp_fds[i], POLLIN, 0};
            mcp_count++;
        }
        if (g_sig_r >= 0) {
            i_wake = (int)nf;
            pfds[nf++] = (struct pollfd){g_sig_r, POLLIN, 0};
        }
        int pwake_fd = sys_proc_wake_fd();
        if (pwake_fd >= 0) {
            i_pwake = (int)nf;
            pfds[nf++] = (struct pollfd){pwake_fd, POLLIN, 0};
        }

        int32_t proc_tmo = sys_proc_timeout_ms();
        int tmo = -1;
        if (timeout_ms >= 0) {
            uint64_t now = sys_now_ms();
            if (now >= deadline) {
                tmo = 0;
            } else {
                uint64_t rem = deadline - now;
                tmo = rem > 0x7fffffffu ? 0x7fffffff : (int)rem;
            }
        }
        if (proc_tmo >= 0 && (tmo < 0 || proc_tmo < tmo)) tmo = proc_tmo;

        int r = poll(pfds, nf, tmo);
        int saved_errno = errno;
        uint32_t ev = 0;

        if (r > 0) {
            if (i_stdin >= 0) {
                short re = pfds[i_stdin].revents;
                if (re & (POLLIN | POLLHUP | POLLERR)) {
                    if (re & (POLLHUP | POLLERR)) g_stdin_hup = 1;
                    ev |= SYS_EV_STDIN;
                }
                if (re & POLLNVAL) {
                    g_stdin_eof = 1;
                    ev |= SYS_EV_STDIN;
                }
            }
            if (i_net >= 0 && (pfds[i_net].revents & (POLLIN | POLLHUP | POLLERR | POLLNVAL))) {
                sys_net_wake_drain();
                ev |= SYS_EV_NET;
            }
            if (i_proc >= 0) {
                for (int i = 0; i < proc_count; i++) {
                    if (pfds[i_proc + i].revents & (POLLIN | POLLHUP | POLLERR | POLLNVAL)) {
                        ev |= SYS_EV_PROC;
                        break;
                    }
                }
            }
            if (i_mcp >= 0) {
                for (int i = 0; i < mcp_count; i++) {
                    if (pfds[i_mcp + i].revents & (POLLIN | POLLHUP | POLLERR | POLLNVAL)) {
                        ev |= SYS_EV_PROC;
                        break;
                    }
                }
            }
            if (i_wake >= 0 && (pfds[i_wake].revents & (POLLIN | POLLHUP | POLLERR)))
                drain_signal_pipe();
            if (i_pwake >= 0 && (pfds[i_pwake].revents & (POLLIN | POLLHUP | POLLERR | POLLNVAL))) {
                sys_proc_wake_drain();
                ev |= SYS_EV_PROC;
            }
        }

        unsigned bits = atomic_exchange_explicit(&g_pending, 0, memory_order_relaxed);
        if (bits & SIG_CONT) {
            if (g_raw_on) (void)tcsetattr(STDIN_FILENO, TCSANOW, &g_raw);
            bits |= SIG_RESIZE;
        }
        if (bits & SIG_RESIZE) ev |= SYS_EV_RESIZE;
        if (bits & SIG_QUIT) ev |= SYS_EV_QUIT;

        if (ev != 0) return ev;
        if (r > 0) continue;
        if (r == 0) { if (proc_tmo >= 0) sys_proc_tick(); return 0; }
        if (saved_errno == EINTR) continue;
        return 0;
    }
}

int32_t sys_term_run(const uint8_t *cmd, size_t len) {
    if (!len || cmd[len - 1]) return -1;
    char *argv[] = {"sh", "-c", (char *)cmd, NULL};
    sys_term_restore();
    pid_t pid;
    int st = -1;
    if (posix_spawn(&pid, "/bin/sh", NULL, NULL, argv, environ) == 0) {
        while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
    }
    (void)sys_term_raw();
    return st;
}
