// The Windows side of the C surface (csrc/sys.h). Everything here exists only under _WIN32: a small fd table over
// HANDLEs, threads and locks over Win32, and the few libc names the shared code spells the POSIX way.
#ifndef WINPORT_H
#define WINPORT_H
#if defined(_WIN32)

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <windows.h>
#include <ws2tcpip.h>

#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <signal.h>

typedef intptr_t ssize_t;
typedef int32_t pid_t;  // the MSVC CRT does not spell it

#ifdef __cplusplus
extern "C" {
#endif

// ---- fd table: an int fd names a HANDLE (pipe end, console, file, event). 0, 1, 2 are the standard handles.
enum { WIN_PIPE_R = 1, WIN_PIPE_W = 2, WIN_CONSOLE_IN = 3, WIN_CONSOLE_OUT = 4, WIN_FILE_R = 5, WIN_FILE_W = 6, WIN_EVENT = 7 };

int win_register_handle(HANDLE h, int kind);           // takes ownership of h; fd or -1
HANDLE win_handle_of(int fd);                          // NULL when fd is not open
int win_kind_of(int fd);
int win_pipe(int fds[2], int inherit_write);           // 0 ok; the write end inherits when asked, the read end never does
int win_pipe_ex(int fds[2], int inherit_read, int inherit_write);  // both ends as asked (a child's stdin and stdout)
ssize_t win_read(int fd, void *buf, size_t cap);       // >0 bytes, 0 end of input, -1 with errno (EAGAIN when nothing waits)
int win_read_ready(int fd);                            // 1 data or end waits, 0 nothing, -1 broken
ssize_t win_write(int fd, const void *buf, size_t len);  // writes all of it; -1 with errno
ssize_t win_write_nb(int fd, const void *buf, size_t len);  // pipe write that never waits: bytes done (maybe from the last call), 0 while one is in flight, -1 gone
int win_write_peek(int fd);                            // 1 when no write is in flight, or the one in flight has finished
int win_close(int fd);
int win_fcntl(int fd, int cmd, ...);
int win_isatty(int fd);
HANDLE win_std_handle(int which);                      // which: 0 stdin, 1 stdout, 2 stderr
int win_handle_is_console(HANDLE h);

// ---- console modes, for sys_question: the mode as it was before raw mode, and line input while a question is open.
DWORD win_console_saved_mode(void);
void win_console_capture_mode(DWORD mode);
void win_console_line_mode(int on);

// ---- wide strings: paths and command lines arrive as UTF-8 bytes.
wchar_t *win_wide(const uint8_t *s, size_t n);         // malloc'd, NUL-terminated; NULL on failure. n == (size_t)-1 means strlen.
char *win_utf8(const wchar_t *s);                      // malloc'd UTF-8; NULL on failure
int win_set_errno_from(DWORD err);                     // maps a Win32 error onto errno, returns -1

// ---- processes: the shell typ0 runs lines with, and command lines made of quoted words.
// The sh of Git for Windows or MSYS2 when there is one (typ0's own scripts are sh), else cmd.exe. NULL when it is cmd.
wchar_t *win_find_sh(void);
BOOL win_find_on_path(const wchar_t *name, wchar_t *out, size_t out_count, BOOL *via_cmd);  // PATHxPATHEXT search; see winport.c
int win_is_cmd_shell(const wchar_t *exe);              // the basename is cmd.exe
wchar_t *win_quote(const wchar_t *word);               // one word for a CreateProcessW command line (malloc'd)
wchar_t *win_join_words(char *const *words);           // NULL-terminated argv as one command line (malloc'd)
HANDLE win_nul_handle(int writable);                   // the NUL device, inheritable
int win_build_env(char *const *entries, wchar_t **block);  // "K=V" entries (UTF-8) as a CreateProcessW environment block

// ---- threads and locks, spelled pthread because net.c and search.c do.
typedef struct { SRWLOCK lock; } pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER {SRWLOCK_INIT}
typedef struct { CONDITION_VARIABLE cv; } pthread_cond_t;
typedef HANDLE pthread_t;
typedef struct { size_t stacksize; int detached; } pthread_attr_t;
#define PTHREAD_CREATE_JOINABLE 0
#define PTHREAD_CREATE_DETACHED 1
int pthread_mutex_init(pthread_mutex_t *m, const void *attr);
int pthread_mutex_lock(pthread_mutex_t *m);
int pthread_mutex_unlock(pthread_mutex_t *m);
int pthread_mutex_destroy(pthread_mutex_t *m);
int pthread_cond_init(pthread_cond_t *c, const void *attr);
int pthread_cond_wait(pthread_cond_t *c, pthread_mutex_t *m);
int pthread_cond_signal(pthread_cond_t *c);
int pthread_cond_broadcast(pthread_cond_t *c);
int pthread_cond_destroy(pthread_cond_t *c);
int pthread_attr_init(pthread_attr_t *a);
int pthread_attr_destroy(pthread_attr_t *a);
int pthread_attr_setstacksize(pthread_attr_t *a, size_t size);
int pthread_attr_setdetachstate(pthread_attr_t *a, int state);
int pthread_attr_setguardsize(pthread_attr_t *a, size_t size);
int pthread_create(pthread_t *tid, const pthread_attr_t *attr, void *(*start)(void *), void *arg);
int pthread_join(pthread_t tid, void **ret);
int pthread_detach(pthread_t tid);
int pthread_sigmask(int how, const void *set, void *oldset);
void win_sigemptyset(void *set);
void win_sigfillset(void *set);
void win_sigaddset(void *set, int sig);
void win_sigdelset(void *set, int sig);
int win_sigismember(const void *set, int sig);
void *win_signal(int sig, void (*fn)(int));
int win_raise(int sig);
int win_kill(int pid, int sig);
int win_getentropy(void *buf, size_t len);
void *win_dlopen(const char *name, int flags);
void *win_dlsym(void *handle, const char *name);
char *win_dlerror(void);
int win_access(const char *path, int mode);
void *win_memmem(const void *hay, size_t hay_len, const void *needle, size_t needle_len);
#define F_OK 0
#define X_OK 1
#define W_OK 2
#define R_OK 4
#define RTLD_LAZY 1
#define RTLD_NOW 2
#define RTLD_LOCAL 0
#ifndef SIGPIPE
#define SIGPIPE 32
#endif
#ifndef SIGWINCH
#define SIGWINCH 33
#endif
#ifndef SIGCONT
#define SIGCONT 34
#endif
#ifndef SIGHUP
#define SIGHUP 35
#endif
#ifndef SIGQUIT
#define SIGQUIT 36
#endif
#ifndef SIGTSTP
#define SIGTSTP 37
#endif
#ifndef SIGBUS
#define SIGBUS 38
#endif
#ifndef SIGTRAP
#define SIGTRAP 39
#endif
#ifndef SIGCHLD
#define SIGCHLD 40
#endif
#ifndef SIGKILL
#define SIGKILL 41
#endif
#ifndef SIGUSR1
#define SIGUSR1 42
#endif
#ifndef SIGUSR2
#define SIGUSR2 43
#endif
#ifndef SA_NOCLDSTOP
#define SA_NOCLDSTOP 0
#endif
#define SIG_BLOCK 0
#define SIG_UNBLOCK 1
#define SIG_SETMASK 2
#ifndef O_NONBLOCK
#define O_NONBLOCK 0x8000
#endif
#ifndef O_CLOEXEC
#define O_CLOEXEC 0x100000
#endif
#ifndef F_GETFL
#define F_GETFL 3
#define F_SETFL 4
#define F_GETFD 1
#define F_SETFD 2
#define F_DUPFD_CLOEXEC 1030
#define FD_CLOEXEC 1
#endif
#ifndef EAGAIN
#define EAGAIN 11
#endif
#ifndef EINTR
#define EINTR 4
#endif
#ifndef EPIPE
#define EPIPE 32
#endif
#ifndef EWOULDBLOCK
#define EWOULDBLOCK EAGAIN
#endif
#ifndef ETIMEDOUT
#define ETIMEDOUT 110
#endif
#ifndef EFBIG
#define EFBIG 27
#endif
#ifndef ECANCELED
#define ECANCELED 125
#endif
#ifndef ELOOP
#define ELOOP 40
#endif
#ifndef ENOSPC
#define ENOSPC 28
#endif
#ifndef EEXIST
#define EEXIST 17
#endif
#ifndef ENOTDIR
#define ENOTDIR 20
#endif
#ifndef EISDIR
#define EISDIR 21
#endif
#ifndef ENOTEMPTY
#define ENOTEMPTY 39
#endif
#ifndef EINVAL
#define EINVAL 22
#endif
#ifndef ENOENT
#define ENOENT 2
#endif
#ifndef EBADF
#define EBADF 9
#endif
#ifndef EIO
#define EIO 5
#endif
#ifndef EACCES
#define EACCES 13
#endif
#ifndef EPERM
#define EPERM 1
#endif
#ifndef ERANGE
#define ERANGE 34
#endif
#ifndef E2BIG
#define E2BIG 7
#endif
#ifndef ENOMEM
#define ENOMEM 12
#endif
#ifndef ESPIPE
#define ESPIPE 29
#endif
#ifndef EXDEV
#define EXDEV 18
#endif
#ifndef EBUSY
#define EBUSY 16
#endif
typedef int socklen_t;
#ifdef __cplusplus
}
#endif
// After every system header the shared code will include: spell the POSIX names the Win32 ones.
#ifndef _WINPORT_INTERNAL
#define read win_read
#define write win_write
#define close win_close
#define fcntl win_fcntl
#define isatty win_isatty
#define pipe(fds) win_pipe((fds), 0)
#define signal win_signal
#define raise win_raise
#define kill win_kill
#define getentropy win_getentropy
#define dlopen win_dlopen
#define dlsym win_dlsym
#define dlerror win_dlerror
#define access win_access
#define memmem win_memmem
#define sigemptyset(s) win_sigemptyset(s)
#define sigfillset(s) win_sigfillset(s)
#define sigaddset(s, n) win_sigaddset((s), (n))
#define sigdelset(s, n) win_sigdelset((s), (n))
#define sigismember(s, n) win_sigismember((s), (n))
#endif
#endif
#endif


