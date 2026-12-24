// The whole C surface. Blood owns all logic; C only talks to the kernel and libcurl.
#ifndef SYS_H
#define SYS_H
#include <stddef.h>
#include <stdint.h>

// ---- term.c: terminal and the one blocking wait of the program
int32_t sys_term_run(const uint8_t *cmd, size_t len);  // cmd ends in a zero byte
int32_t sys_term_raw(void);      // raw mode, installs the signal handlers; 0 ok, -1 not a tty
void sys_term_exit(const uint8_t *text, size_t len, int32_t code);  // cooked mode again, the last text, and the end
uint32_t sys_term_size(void);    // cols << 16 | rows, 80x24 when unknown
int32_t sys_is_tty(int32_t fd);  // 1 or 0
void sys_watch_children(void);   // call before the first child: from then on sys_wait asks for them, and SIGCHLD ends it
// Blocks until something is ready or timeout_ms passes (-1 = forever). Returns a bit set of SYS_EV_*.
uint32_t sys_wait(int32_t timeout_ms);
int64_t sys_stdin_read(uint8_t *buf, size_t cap);            // >0 bytes, 0 nothing now, -1 end of input
int32_t sys_stdout_write(const uint8_t *data, size_t len);   // writes everything, retries EINTR/EAGAIN; 0 ok
uint64_t sys_now_ms(void);       // monotonic
uint64_t sys_unix_ms(void);      // wall clock
#define SYS_EV_STDIN 1u
#define SYS_EV_NET 2u
#define SYS_EV_PROC 4u
#define SYS_EV_RESIZE 8u
#define SYS_EV_QUIT 16u

// ---- net.c: HTTPS over the system libcurl, loaded with dlopen in background threads
void sys_net_warm(const uint8_t *url, size_t len);  // returns at once; loads libcurl, and connects to the host unless the URL is empty
// Headers are "Name: value\n" lines. An empty body means GET. Returns a handle >= 0, or -1.
int32_t sys_net_open(const uint8_t *url, size_t url_len, const uint8_t *headers, size_t headers_len,
                      const uint8_t *body, size_t body_len);
int64_t sys_net_read(int32_t h, uint8_t *buf, size_t cap);   // >0 bytes, 0 nothing yet, -1 finished
int32_t sys_net_status(int32_t h);                           // HTTP status, 0 before headers, -1 transport error
int64_t sys_net_error(int32_t h, uint8_t *buf, size_t cap);  // transport error text
void sys_net_close(int32_t h);                               // cancels if still running and frees the slot
int32_t sys_net_wake_fd(void);   // used by sys_wait; -1 until started
struct pollfd;
int32_t sys_net_poll(struct pollfd *p, int32_t ms);  // poll for sys_wait's first three in one cheaper call, -2 when it cannot
void sys_net_wake_drain(void);

// ---- proc.c: shell commands in their own process group, stdout and stderr merged
int32_t sys_proc_spawn(const uint8_t *cmd, size_t cmd_len, const uint8_t *cwd, size_t cwd_len);  // handle or -1
// The same behind a fence, which src/sandbox.blood writes; "" is none. It does not start when the system cannot enforce the fence.
int32_t sys_proc_spawn_in(const uint8_t *cmd, size_t cmd_len, const uint8_t *cwd, size_t cwd_len, const uint8_t *fence, size_t fence_len);
// For a command that outlives this program: its output goes to the file `log`. Returns its pid, which is also its group, or -1.
int32_t sys_proc_detach(const uint8_t *cmd, size_t cmd_len, const uint8_t *cwd, size_t cwd_len, const uint8_t *fence, size_t fence_len,
                        const uint8_t *log, size_t log_len);
uint64_t sys_proc_born(int32_t pid);  // when a process of this user started, 0 when it is gone: numbers are used again
int32_t sys_proc_stop(int32_t pid, uint64_t born);  // SIGTERM to its group, SIGKILL when asked again; 0 ok
int64_t sys_proc_read(int32_t h, uint8_t *buf, size_t cap);  // >0 bytes, 0 nothing now, -1 end of output
int32_t sys_proc_exit(int32_t h);   // -1 still running, else exit code (128 + signal when killed)
void sys_proc_kill(int32_t h);      // SIGTERM to the group, SIGKILL after 300 ms, never blocks the caller
void sys_proc_close(int32_t h);     // frees the slot
int32_t sys_proc_fds(int32_t *fds, int32_t cap);  // open read ends, used by sys_wait
void sys_proc_tick(void);            // reaps, escalates kills, finalizes grace
int32_t sys_proc_timeout_ms(void);   // ms until next proc timer, -1 when none
void sys_mcp_watch(int32_t delta);   // number of MCP calls waiting on server fds

// ---- fence.c: Seatbelt or Landlock around a command
void sys_fence_warm(const uint8_t *fence, size_t len);      // prepares it in the background, once
int32_t sys_fence_ready(const uint8_t *fence, size_t len);  // 0 the system cannot enforce it, 1 all but p, q and h, 2 all of it

// ---- search.c: parallel literal prefilter for the grep tool
// rels is NUL-separated paths relative to root; hits is filled with 1 per rel. 0 ok, -1 fallback.
int32_t sys_grep_scan(const uint8_t *root, size_t root_len, const uint8_t *rels, size_t rels_len,
                      const uint8_t *needle, size_t needle_len, int32_t icase,
                      uint8_t *hits, size_t hits_len);
#endif
