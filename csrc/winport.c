#define _CRT_SECURE_NO_WARNINGS
#define _WINPORT_INTERNAL
#include "winport.h"
#include <process.h>
#include <stdio.h>
#include <malloc.h>

#ifndef _SIGSET_T_DEFINED
typedef unsigned long long sigset_t;
#define _SIGSET_T_DEFINED
#endif
extern int rand_s(unsigned int *value);

#define WIN_FDS 4096
typedef struct {
    HANDLE h;
    int kind;
    OVERLAPPED ov;
    HANDLE ev;
    char *pend;      // copy of a write in flight (win_write_nb), owned by the entry
    size_t pend_len;
    int pend_on;
} WinFd;
static WinFd g_fds[WIN_FDS];
static SRWLOCK g_lock = SRWLOCK_INIT;
static int g_std_ready;
static DWORD g_saved_mode;
static int g_saved_known;

static void lock(void) { AcquireSRWLockExclusive(&g_lock); }
static void unlock(void) { ReleaseSRWLockExclusive(&g_lock); }

int win_set_errno_from(DWORD err) {
    int e;
    switch (err) {
        case ERROR_FILE_NOT_FOUND: case ERROR_PATH_NOT_FOUND: case ERROR_INVALID_NAME: e = ENOENT; break;
        case ERROR_ACCESS_DENIED: case ERROR_SHARING_VIOLATION: case ERROR_LOCK_VIOLATION: e = EACCES; break;
        case ERROR_ALREADY_EXISTS: e = EEXIST; break;
        case ERROR_BROKEN_PIPE: e = EPIPE; break;
        case ERROR_NO_DATA: case ERROR_IO_PENDING: e = EAGAIN; break;
        case ERROR_INVALID_HANDLE: e = EBADF; break;
        case ERROR_DIRECTORY: case ERROR_BAD_PATHNAME: e = ENOTDIR; break;
        case ERROR_DIR_NOT_EMPTY: e = ENOTEMPTY; break;
        case ERROR_NOT_SAME_DEVICE: e = EXDEV; break;
        case ERROR_HANDLE_EOF: e = 0; break;
        case ERROR_INVALID_PARAMETER: e = EINVAL; break;
        case ERROR_NOT_ENOUGH_MEMORY: e = ENOMEM; break;
        case ERROR_DISK_FULL: e = ENOSPC; break;
        case ERROR_FILE_TOO_LARGE: e = EFBIG; break;
        case ERROR_BUSY: e = EBUSY; break;
        case WAIT_TIMEOUT: e = EAGAIN; break;
        default: e = EIO; break;
    }
    _set_errno(e);
    return -1;
}

static int std_kind(DWORD which) {
    HANDLE h = GetStdHandle(which == 0 ? STD_INPUT_HANDLE : which == 1 ? STD_OUTPUT_HANDLE : STD_ERROR_HANDLE);
    if (h == NULL || h == INVALID_HANDLE_VALUE) return 0;
    DWORD mode;
    if (GetConsoleMode(h, &mode)) return which == 0 ? WIN_CONSOLE_IN : WIN_CONSOLE_OUT;
    if (which == 0 && GetFileType(h) == FILE_TYPE_PIPE) return WIN_PIPE_R;
    return which == 0 ? WIN_FILE_R : WIN_FILE_W;
}

static void std_init_locked(void) {
    if (g_std_ready) return;
    g_std_ready = 1;
    for (int i = 0; i < 3; i++) {
        HANDLE h = GetStdHandle(i == 0 ? STD_INPUT_HANDLE : i == 1 ? STD_OUTPUT_HANDLE : STD_ERROR_HANDLE);
        g_fds[i].h = (h == INVALID_HANDLE_VALUE) ? NULL : h;
        g_fds[i].kind = std_kind((DWORD)i);
    }
}

HANDLE win_std_handle(int which) {
    return GetStdHandle(which == 0 ? STD_INPUT_HANDLE : which == 1 ? STD_OUTPUT_HANDLE : STD_ERROR_HANDLE);
}

int win_handle_is_console(HANDLE h) {
    DWORD mode;
    return h && h != INVALID_HANDLE_VALUE && GetConsoleMode(h, &mode);
}

HANDLE win_handle_of(int fd) {
    if (fd < 0 || fd >= WIN_FDS) return NULL;
    lock();
    std_init_locked();
    HANDLE h = g_fds[fd].h;
    unlock();
    return h;
}

int win_kind_of(int fd) {
    if (fd < 0 || fd >= WIN_FDS) return 0;
    lock();
    std_init_locked();
    int k = g_fds[fd].kind;
    unlock();
    return k;
}

int win_register_handle(HANDLE h, int kind) {
    if (!h || h == INVALID_HANDLE_VALUE) return -1;
    lock();
    std_init_locked();
    int fd = -1;
    for (int i = 3; i < WIN_FDS; i++) if (!g_fds[i].h) { fd = i; break; }
    if (fd >= 0) { memset(&g_fds[fd], 0, sizeof g_fds[fd]); g_fds[fd].h = h; g_fds[fd].kind = kind; }
    unlock();
    return fd;
}

static WinFd *slot_of(int fd) {
    if (fd < 0 || fd >= WIN_FDS) return NULL;
    std_init_locked();
    return g_fds[fd].h ? &g_fds[fd] : NULL;
}

int win_pipe(int fds[2], int inherit_write) { return win_pipe_ex(fds, 0, inherit_write); }

int win_pipe_ex(int fds[2], int inherit_read, int inherit_write) {
    HANDLE r = NULL, w = NULL;
    SECURITY_ATTRIBUTES sa = {sizeof sa, NULL, TRUE};
    if (!CreatePipe(&r, &w, &sa, 0)) return win_set_errno_from(GetLastError());
    if (!inherit_read) SetHandleInformation(r, HANDLE_FLAG_INHERIT, 0);
    if (!inherit_write) SetHandleInformation(w, HANDLE_FLAG_INHERIT, 0);
    int rf = win_register_handle(r, WIN_PIPE_R);
    int wf = rf >= 0 ? win_register_handle(w, WIN_PIPE_W) : -1;
    if (rf < 0 || wf < 0) {
        if (rf >= 0) win_close(rf);
        if (w) CloseHandle(w);
        _set_errno(ENOMEM);
        return -1;
    }
    fds[0] = rf;
    fds[1] = wf;
    return 0;
}

int win_read_ready(int fd) {
    lock();
    WinFd *s = slot_of(fd);
    if (!s) { unlock(); _set_errno(EBADF); return -1; }
    HANDLE h = s->h;
    int kind = s->kind;
    unlock();
    if (kind == WIN_PIPE_R) {
        DWORD avail = 0;
        if (PeekNamedPipe(h, NULL, 0, NULL, &avail, NULL)) return avail > 0;
        if (GetLastError() == ERROR_BROKEN_PIPE) return 1;
        return win_set_errno_from(GetLastError());
    }
    if (kind == WIN_CONSOLE_IN || kind == WIN_PIPE_R) return WaitForSingleObject(h, 0) == WAIT_OBJECT_0;
    if (kind == WIN_FILE_R) return 1;
    _set_errno(EINVAL);
    return -1;
}

ssize_t win_read(int fd, void *buf, size_t cap) {
    if (!buf || cap == 0) return 0;
    lock();
    WinFd *s = slot_of(fd);
    if (!s) { unlock(); _set_errno(EBADF); return -1; }
    HANDLE h = s->h;
    int kind = s->kind;
    unlock();
    if (kind == WIN_PIPE_R) {
        DWORD avail = 0;
        if (!PeekNamedPipe(h, NULL, 0, NULL, &avail, NULL)) {
            if (GetLastError() == ERROR_BROKEN_PIPE) return 0;
            return win_set_errno_from(GetLastError());
        }
        if (avail == 0) { _set_errno(EAGAIN); return -1; }
        if (avail > cap) avail = (DWORD)cap;
        DWORD got = 0;
        if (!ReadFile(h, buf, avail, &got, NULL)) {
            if (GetLastError() == ERROR_BROKEN_PIPE && got == 0) return 0;
            return win_set_errno_from(GetLastError());
        }
        return (ssize_t)got;
    }
    if (kind == WIN_CONSOLE_IN) {
        // A console read waits for a key by itself; the caller only reads when sys_wait saw input, and sometimes asks anyway.
        if (WaitForSingleObject(h, 0) != WAIT_OBJECT_0) { _set_errno(EAGAIN); return -1; }
        DWORD got = 0;
        if (!ReadFile(h, buf, (DWORD)cap, &got, NULL)) return win_set_errno_from(GetLastError());
        return (ssize_t)got;
    }
    if (kind == WIN_FILE_R) {
        DWORD got = 0;
        if (!ReadFile(h, buf, (DWORD)cap, &got, NULL)) return win_set_errno_from(GetLastError());
        return (ssize_t)got;
    }
    _set_errno(EINVAL);
    return -1;
}

ssize_t win_write(int fd, const void *buf, size_t len) {
    lock();
    WinFd *s = slot_of(fd);
    if (!s) { unlock(); _set_errno(EBADF); return -1; }
    HANDLE h = s->h;
    unlock();
    const char *p = (const char *)buf;
    size_t left = len;
    while (left > 0) {
        DWORD put = 0;
        DWORD want = left > 0x10000000u ? 0x10000000u : (DWORD)left;
        if (!WriteFile(h, p, want, &put, NULL)) {
            if (put > 0) { p += put; left -= put; continue; }
            return win_set_errno_from(GetLastError());
        }
        if (put == 0) { _set_errno(EIO); return -1; }
        p += put;
        left -= put;
    }
    return (ssize_t)len;
}

ssize_t win_write_nb(int fd, const void *buf, size_t len) {
    lock();
    WinFd *s = slot_of(fd);
    if (!s) { unlock(); _set_errno(EBADF); return -1; }
    HANDLE h = s->h;
    if (s->pend_on) {
        DWORD done = 0;
        BOOL ok = GetOverlappedResult(h, &s->ov, &done, FALSE);
        DWORD err = ok ? ERROR_SUCCESS : GetLastError();
        if (!ok && err == ERROR_IO_INCOMPLETE) { unlock(); return 0; }
        free(s->pend);
        s->pend = NULL;
        s->pend_on = 0;
        if (s->ev) { CloseHandle(s->ev); s->ev = NULL; }
        size_t n = s->pend_len;
        s->pend_len = 0;
        unlock();
        if (!ok && err != ERROR_SUCCESS) return win_set_errno_from(err);
        return done == (DWORD)n ? (ssize_t)n : (ssize_t)done;
    }
    if (len == 0) { unlock(); return 0; }
    char *copy = (char *)malloc(len);
    if (!copy) { unlock(); _set_errno(ENOMEM); return -1; }
    memcpy(copy, buf, len);
    HANDLE ev = CreateEvent(NULL, TRUE, FALSE, NULL);
    if (!ev) { free(copy); unlock(); return win_set_errno_from(GetLastError()); }
    memset(&s->ov, 0, sizeof s->ov);
    s->ov.hEvent = ev;
    s->ev = ev;
    s->pend = copy;
    s->pend_len = len;
    DWORD put = 0;
    BOOL ok = WriteFile(h, copy, (DWORD)len, &put, &s->ov);
    if (ok) {
        free(s->pend);
        s->pend = NULL;
        s->pend_len = 0;
        CloseHandle(s->ev);
        s->ev = NULL;
        unlock();
        return (ssize_t)put;
    }
    DWORD err = GetLastError();
    if (err == ERROR_IO_PENDING) { s->pend_on = 1; unlock(); return 0; }
    if (err == ERROR_INVALID_FUNCTION || err == ERROR_NOT_SUPPORTED) {
        // A pipe some other program made without FILE_FLAG_OVERLAPPED: write it the plain way, as unix does.
        free(s->pend);
        s->pend = NULL;
        s->pend_len = 0;
        CloseHandle(s->ev);
        s->ev = NULL;
        unlock();
        return win_write(fd, buf, len);
    }
    free(s->pend);
    s->pend = NULL;
    s->pend_len = 0;
    CloseHandle(s->ev);
    s->ev = NULL;
    unlock();
    return win_set_errno_from(err);
}

int win_write_peek(int fd) {
    lock();
    WinFd *s = slot_of(fd);
    if (!s || !s->pend_on) { unlock(); return 1; }
    DWORD done = 0;
    BOOL ok = GetOverlappedResult(s->h, &s->ov, &done, FALSE);
    int ready = ok || GetLastError() != ERROR_IO_INCOMPLETE;
    unlock();
    return ready;
}

int win_close(int fd) {
    if (fd < 0 || fd >= WIN_FDS) { _set_errno(EBADF); return -1; }
    lock();
    std_init_locked();
    WinFd *s = &g_fds[fd];
    HANDLE h = s->h;
    char *pend = s->pend;
    HANDLE ev = s->ev;
    int is_std = fd < 3;
    if (h) memset(s, 0, sizeof *s);
    unlock();
    free(pend);
    if (ev) CloseHandle(ev);
    if (h && !is_std) CloseHandle(h);
    return 0;
}

int win_fcntl(int fd, int cmd, ...) {
    lock();
    WinFd *s = slot_of(fd);
    if (!s) { unlock(); _set_errno(EBADF); return -1; }
    int kind = s->kind;
    HANDLE h = s->h;
    unlock();
    switch (cmd) {
        case F_GETFL: return (kind == WIN_PIPE_R || kind == WIN_PIPE_W) ? O_NONBLOCK : 0;
        case F_SETFL: return 0;
        case F_GETFD: return 0;
        case F_SETFD: return 0;
        case F_DUPFD_CLOEXEC: {
            HANDLE dup = NULL;
            if (!DuplicateHandle(GetCurrentProcess(), h, GetCurrentProcess(), &dup, 0, TRUE, DUPLICATE_SAME_ACCESS)) return win_set_errno_from(GetLastError());
            int nfd = win_register_handle(dup, kind);
            if (nfd < 0) { CloseHandle(dup); _set_errno(ENOMEM); return -1; }
            return nfd;
        }
        default: _set_errno(EINVAL); return -1;
    }
}

int win_isatty(int fd) {
    HANDLE h = win_handle_of(fd);
    return win_handle_is_console(h);
}

DWORD win_console_saved_mode(void) {
    if (!g_saved_known) {
        DWORD mode = 0;
        if (GetConsoleMode(GetStdHandle(STD_INPUT_HANDLE), &mode)) { g_saved_mode = mode; g_saved_known = 1; }
    }
    return g_saved_mode;
}

void win_console_capture_mode(DWORD mode) {
    if (!g_saved_known) { g_saved_mode = mode; g_saved_known = 1; }
}

void win_console_line_mode(int on) {
    HANDLE h = GetStdHandle(STD_INPUT_HANDLE);
    if (!win_handle_is_console(h)) return;
    DWORD mode;
    if (!GetConsoleMode(h, &mode)) return;
    if (!g_saved_known) win_console_capture_mode(mode);
    DWORD want = on ? (g_saved_mode | ENABLE_LINE_INPUT | ENABLE_ECHO_INPUT | ENABLE_PROCESSED_INPUT)
                    : g_saved_mode;
    // Strip mouse reporting the saved mode may carry: line reads and records do not mix.
    want &= ~ENABLE_MOUSE_INPUT;
    SetConsoleMode(h, want);
}

wchar_t *win_wide(const uint8_t *s, size_t n) {
    if (!s) return NULL;
    int len = n == (size_t)-1 ? -1 : (int)n;
    int need = MultiByteToWideChar(CP_UTF8, 0, (const char *)s, len, NULL, 0);
    if (need <= 0) return NULL;
    wchar_t *out = (wchar_t *)malloc((size_t)need * sizeof *out);
    if (!out) return NULL;
    int got = MultiByteToWideChar(CP_UTF8, 0, (const char *)s, len, out, need);
    if (got <= 0) { free(out); return NULL; }
    if (n != (size_t)-1 && (size_t)got == n) { /* embedded NUL would have ended it; append our own */ }
    wchar_t *term = (wchar_t *)realloc(out, ((size_t)need + 1) * sizeof *out);
    if (!term) { free(out); return NULL; }
    term[need] = 0;
    return term;
}

char *win_utf8(const wchar_t *s) {
    if (!s) return NULL;
    int need = WideCharToMultiByte(CP_UTF8, 0, s, -1, NULL, 0, NULL, NULL);
    if (need <= 0) return NULL;
    char *out = (char *)malloc((size_t)need);
    if (!out) return NULL;
    if (!WideCharToMultiByte(CP_UTF8, 0, s, -1, out, need, NULL, NULL)) { free(out); return NULL; }
    return out;
}

static int file_exists_w(const wchar_t *path) {
    DWORD a = GetFileAttributesW(path);
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}

// A copy of an environment variable, sized to what it holds now (the size query counts the NUL).
// NULL when the variable is unset or empty, or on allocation failure; a variable that grows
// between the query and the copy is retried a few times instead of being read truncated.
static wchar_t *win_env_dup(const wchar_t *var) {
    for (int attempt = 0; attempt < 8; attempt++) {
        DWORD need = GetEnvironmentVariableW(var, NULL, 0);
        if (need <= 1) return NULL;
        wchar_t *buf = (wchar_t *)malloc((size_t)need * sizeof *buf);
        if (!buf) return NULL;
        DWORD got = GetEnvironmentVariableW(var, buf, need);
        if (got > 0 && got < need) return buf;
        free(buf);
        if (got == 0) return NULL;
    }
    return NULL;
}

// The one PATHxPATHEXT walk, shared by sys_run (files.c) and the MCP launcher (mcp.c).
// A name with a path separator is used as it is (no existence check, as before), copied only
// when it fits `out_count`. A bare name is tried folder by folder - capped at 512 folders and
// 32 extensions, dir-outer/ext-inner - with each PATHEXT extension in order, unless the name
// already carries one, in which case only the exact name is tried. One pair of surrounding
// double quotes is stripped from each PATH entry. An entry (or extension) that would not fit
// `out` is skipped and the search continues with the rest. From a PATHEXT-generated candidate
// only .exe/.com/.bat/.cmd count as found - a .PY/.PS1/.VBS hit must not shadow a real
// executable in a later folder - while an exact-name candidate keeps found semantics whatever
// its extension. Folders themselves never count. On a hit the full path is in `out` (never
// written past `out_count`) and *via_cmd, when given, says the hit is a .bat/.cmd to run
// through cmd. Returns FALSE when nothing was found; callers fall back to the bare name.
BOOL win_find_on_path(const wchar_t *name, wchar_t *out, size_t out_count, BOOL *via_cmd) {
    if (via_cmd) *via_cmd = FALSE;
    if (!name || !*name || !out || out_count == 0) return FALSE;
    out[0] = L'\0';
    size_t name_len = wcslen(name);
    if (wcschr(name, L'\\') || wcschr(name, L'/')) {
        if (name_len >= out_count) return FALSE;
        wcscpy(out, name);
        const wchar_t *base = name;
        for (const wchar_t *p = name; *p; p++) if (*p == L'\\' || *p == L'/') base = p + 1;
        const wchar_t *dot = wcsrchr(base, L'.');
        if (via_cmd && dot && (_wcsicmp(dot, L".bat") == 0 || _wcsicmp(dot, L".cmd") == 0)) *via_cmd = TRUE;
        return TRUE;
    }
    if (name_len >= out_count) return FALSE;
    const wchar_t *name_dot = wcsrchr(name, L'.');
    int has_ext = name_dot != NULL;

    wchar_t *pathbuf = win_env_dup(L"PATH");
    if (!pathbuf) return FALSE;
    wchar_t *pathext_buf = win_env_dup(L"PATHEXT");
    const wchar_t *exts_src = pathext_buf && *pathext_buf ? pathext_buf : L".exe;.cmd;.bat;.com";
    wchar_t *extbuf = (wchar_t *)malloc((wcslen(exts_src) + 1) * sizeof *extbuf);
    if (!extbuf) { free(pathext_buf); free(pathbuf); return FALSE; }
    wcscpy(extbuf, exts_src);
    free(pathext_buf);

    // Both lists split by hand into tables first: two wcstok_s streams interleaved lose their place in this CRT.
    wchar_t *dirs[512];
    size_t ndirs = 0;
    for (wchar_t *p = pathbuf; *p && ndirs < sizeof dirs / sizeof *dirs;) {
        if (*p == L';') { p++; continue; }
        wchar_t *dir = p;
        while (*p && *p != L';') p++;
        if (*p == L';') *p++ = L'\0';
        size_t dl = wcslen(dir);
        if (dl >= 2 && dir[0] == L'"' && dir[dl - 1] == L'"') { dir++; dl -= 2; dir[dl] = L'\0'; }
        if (dl == 0) continue;
        dirs[ndirs++] = dir;
    }
    wchar_t *ext_list[32];
    size_t nexts = 0;
    if (has_ext) {
        ext_list[nexts++] = L"";
    } else {
        for (wchar_t *p = extbuf; *p && nexts < sizeof ext_list / sizeof *ext_list;) {
            ext_list[nexts++] = p;
            while (*p && *p != L';') p++;
            if (*p == L';') *p++ = L'\0';
        }
        if (!nexts) ext_list[nexts++] = L".exe";
    }

    BOOL found = FALSE;
    for (size_t di = 0; di < ndirs && !found; di++) {
        for (size_t ei = 0; ei < nexts && !found; ei++) {
            const wchar_t *ext = ext_list[ei];
            // A PATHEXT entry may omit the dot (PATHEXT=EXE;CMD): compare dotless, build dotted.
            const wchar_t *ext_bare = ext[0] == L'.' ? ext + 1 : ext;
            if (!has_ext
                && _wcsicmp(ext_bare, L"exe") != 0 && _wcsicmp(ext_bare, L"com") != 0
                && _wcsicmp(ext_bare, L"bat") != 0 && _wcsicmp(ext_bare, L"cmd") != 0)
                continue;
            size_t dl = wcslen(dirs[di]), el = wcslen(ext);
            size_t dot_pad = (!has_ext && el > 0 && ext[0] != L'.') ? 1 : 0;
            if (dl + 1 + name_len + el + dot_pad >= out_count) continue;
            wcscpy(out, dirs[di]);
            if (out[dl - 1] != L'\\' && out[dl - 1] != L'/') wcscat(out, L"\\");
            wcscat(out, name);
            if (dot_pad) wcscat(out, L".");
            wcscat(out, ext);
            if (file_exists_w(out)) {
                if (via_cmd) {
                    const wchar_t *dot = has_ext ? name_dot : ext_bare;
                    const wchar_t *bare = (has_ext && dot && dot[0] == L'.') ? dot + 1 : dot;
                    *via_cmd = bare && (_wcsicmp(bare, L"bat") == 0 || _wcsicmp(bare, L"cmd") == 0);
                }
                found = TRUE;
            }
        }
    }
    if (!found) out[0] = L'\0';
    free(pathbuf);
    free(extbuf);
    return found;
}

wchar_t *win_find_sh(void) {
    wchar_t env[MAX_PATH];
    if (GetEnvironmentVariableW(L"TYP0_SHELL", env, MAX_PATH) > 0 && file_exists_w(env)) {
        wchar_t *out = (wchar_t *)malloc((wcslen(env) + 1) * sizeof *out);
        if (out) wcscpy(out, env);
        return out;
    }
    wchar_t cand[MAX_PATH];
    if (win_find_on_path(L"sh.exe", cand, MAX_PATH, NULL)) {
        wchar_t *out = (wchar_t *)malloc((wcslen(cand) + 1) * sizeof *out);
        if (out) wcscpy(out, cand);
        return out;
    }
    const wchar_t *roots[] = {L"ProgramFiles", L"ProgramW6432", L"ProgramFiles(x86)"};
    for (size_t i = 0; i < sizeof roots / sizeof *roots; i++) {
        wchar_t base[MAX_PATH];
        if (!GetEnvironmentVariableW(roots[i], base, MAX_PATH)) continue;
        const wchar_t *tails[] = {L"\\Git\\bin\\sh.exe", L"\\Git\\usr\\bin\\sh.exe"};
        for (size_t t = 0; t < 2; t++) {
            wchar_t cand[MAX_PATH];
            if (wcslen(base) + wcslen(tails[t]) >= MAX_PATH) continue;
            wcscpy(cand, base);
            wcscat(cand, tails[t]);
            if (file_exists_w(cand)) {
                wchar_t *out = (wchar_t *)malloc((wcslen(cand) + 1) * sizeof *out);
                if (out) wcscpy(out, cand);
                return out;
            }
        }
    }
    wchar_t local[MAX_PATH];
    if (GetEnvironmentVariableW(L"LOCALAPPDATA", local, MAX_PATH)) {
        wchar_t cand[MAX_PATH];
        if (wcslen(local) + 24 < MAX_PATH) {
            wcscpy(cand, local);
            wcscat(cand, L"\\Programs\\Git\\bin\\sh.exe");
            if (file_exists_w(cand)) {
                wchar_t *out = (wchar_t *)malloc((wcslen(cand) + 1) * sizeof *out);
                if (out) wcscpy(out, cand);
                return out;
            }
        }
    }
    return NULL;
}

int win_is_cmd_shell(const wchar_t *exe) {
    if (!exe) return 0;
    const wchar_t *base = exe;
    for (const wchar_t *p = exe; *p; p++) if (*p == L'\\' || *p == L'/') base = p + 1;
    return _wcsicmp(base, L"cmd.exe") == 0;
}

wchar_t *win_quote(const wchar_t *word) {
    if (!word) word = L"";
    size_t len = wcslen(word);
    int need = 0;
    for (size_t i = 0; i < len; i++) if (word[i] == L'"') need++;
    int quote = len == 0 || wcspbrk(word, L" \t\"") != NULL;
    wchar_t *out = (wchar_t *)malloc((len + (size_t)need * 2 + 3) * sizeof *out);
    if (!out) return NULL;
    wchar_t *p = out;
    if (quote) *p++ = L'"';
    for (size_t i = 0; i < len; i++) {
        size_t slashes = 0;
        while (word[i] == L'\\') { slashes++; i++; if (i >= len) break; }
        if (i < len && word[i] == L'"') {
            for (size_t k = 0; k < slashes * 2 + 1; k++) *p++ = L'\\';
            *p++ = L'"';
            continue;
        }
        for (size_t k = 0; k < slashes; k++) *p++ = L'\\';
        if (i >= len) break;
        if (quote && i == len - 1) { /* trailing slashes handled below */ }
        *p++ = word[i];
    }
    if (quote) {
        size_t trail = 0;
        while (trail < len && word[len - 1 - trail] == L'\\') trail++;
        for (size_t k = 0; k < trail; k++) *p++ = L'\\';
        *p++ = L'"';
    }
    *p = 0;
    return out;
}

wchar_t *win_join_words(char *const *words) {
    size_t cap = 64, len = 0;
    wchar_t *out = (wchar_t *)malloc(cap * sizeof *out);
    if (!out) return NULL;
    out[0] = 0;
    for (size_t i = 0; words[i]; i++) {
        wchar_t *w = win_wide((const uint8_t *)words[i], (size_t)-1);
        wchar_t *q = w ? win_quote(w) : NULL;
        free(w);
        if (!q) { free(out); return NULL; }
        size_t ql = wcslen(q);
        size_t need = len + (i ? 1 : 0) + ql + 1;
        if (need > cap) {
            while (cap < need) cap *= 2;
            wchar_t *more = (wchar_t *)realloc(out, cap * sizeof *out);
            if (!more) { free(q); free(out); return NULL; }
            out = more;
        }
        if (i) out[len++] = L' ';
        wcscpy(out + len, q);
        len += ql;
        free(q);
    }
    return out;
}

HANDLE win_nul_handle(int writable) {
    SECURITY_ATTRIBUTES sa = {sizeof sa, NULL, TRUE};
    return CreateFileW(L"NUL", writable ? GENERIC_WRITE : GENERIC_READ,
                       FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
}

int win_build_env(char *const *entries, wchar_t **block) {
    size_t total = 2;
    for (size_t i = 0; entries[i]; i++) total += strlen(entries[i]) + 8;
    wchar_t *out = (wchar_t *)malloc(total * sizeof *out * 2);
    if (!out) return -1;
    wchar_t *p = out;
    for (size_t i = 0; entries[i]; i++) {
        wchar_t *w = win_wide((const uint8_t *)entries[i], (size_t)-1);
        if (!w) { free(out); return -1; }
        size_t l = wcslen(w);
        // the buffer was doubled above, so room is never the question
        wcscpy(p, w);
        p += l;
        *p++ = 0;
        free(w);
    }
    *p++ = 0;
    *block = out;
    return 0;
}

// ---- pthread over Win32
int pthread_mutex_init(pthread_mutex_t *m, const void *attr) { (void)attr; InitializeSRWLock(&m->lock); return 0; }
int pthread_mutex_lock(pthread_mutex_t *m) { AcquireSRWLockExclusive(&m->lock); return 0; }
int pthread_mutex_unlock(pthread_mutex_t *m) { ReleaseSRWLockExclusive(&m->lock); return 0; }
int pthread_mutex_destroy(pthread_mutex_t *m) { (void)m; return 0; }
int pthread_cond_init(pthread_cond_t *c, const void *attr) { (void)attr; InitializeConditionVariable(&c->cv); return 0; }
int pthread_cond_wait(pthread_cond_t *c, pthread_mutex_t *m) { return SleepConditionVariableSRW(&c->cv, &m->lock, INFINITE, 0) ? 0 : -1; }
int pthread_cond_signal(pthread_cond_t *c) { WakeConditionVariable(&c->cv); return 0; }
int pthread_cond_broadcast(pthread_cond_t *c) { WakeAllConditionVariable(&c->cv); return 0; }
int pthread_cond_destroy(pthread_cond_t *c) { (void)c; return 0; }
int pthread_attr_init(pthread_attr_t *a) { a->stacksize = 0; a->detached = 0; return 0; }
int pthread_attr_destroy(pthread_attr_t *a) { (void)a; return 0; }
int pthread_attr_setstacksize(pthread_attr_t *a, size_t size) { a->stacksize = size; return 0; }
int pthread_attr_setdetachstate(pthread_attr_t *a, int state) { a->detached = state; return 0; }
int pthread_attr_setguardsize(pthread_attr_t *a, size_t size) { (void)a; (void)size; return 0; }

typedef struct { void *(*start)(void *); void *arg; } WinThread;
static DWORD WINAPI thread_main(void *vp) {
    WinThread *t = (WinThread *)vp;
    void *(*start)(void *) = t->start;
    void *arg = t->arg;
    free(t);
    start(arg);
    return 0;
}
int pthread_create(pthread_t *tid, const pthread_attr_t *attr, void *(*start)(void *), void *arg) {
    WinThread *t = (WinThread *)malloc(sizeof *t);
    if (!t) return -1;
    t->start = start;
    t->arg = arg;
    HANDLE h = CreateThread(NULL, attr ? attr->stacksize : 0, thread_main, t, 0, NULL);
    if (!h) { free(t); return -1; }
    *tid = h;
    if (attr && attr->detached) CloseHandle(h);
    return 0;
}
int pthread_join(pthread_t tid, void **ret) {
    if (WaitForSingleObject(tid, INFINITE) != WAIT_OBJECT_0) return -1;
    if (ret) { DWORD code = 0; GetExitCodeThread(tid, &code); *ret = (void *)(uintptr_t)code; }
    CloseHandle(tid);
    return 0;
}
int pthread_detach(pthread_t tid) { return CloseHandle(tid) ? 0 : -1; }
int pthread_sigmask(int how, const void *set, void *oldset) { (void)how; (void)set; (void)oldset; return 0; }

void win_sigemptyset(void *set) { *(unsigned long long *)set = 0; }
void win_sigfillset(void *set) { *(unsigned long long *)set = ~0ull; }
void win_sigaddset(void *set, int sig) { *(unsigned long long *)set |= 1ull << (sig & 63); }
void win_sigdelset(void *set, int sig) { *(unsigned long long *)set &= ~(1ull << (sig & 63)); }
int win_sigismember(const void *set, int sig) { return (int)((*(const unsigned long long *)set >> (sig & 63)) & 1ull); }

// Ctrl events reach the handler registered here; term.c registers its own too, and both run.
static void (*g_handlers[64])(int);
static BOOL WINAPI win_ctrl(DWORD type) {
    int sig = (type == CTRL_C_EVENT || type == CTRL_BREAK_EVENT) ? SIGINT : SIGTERM;
    void (*fn)(int) = (sig >= 0 && sig < 64) ? g_handlers[sig] : NULL;
    if (fn == SIG_IGN) return TRUE;
    if (fn) { fn(sig); return TRUE; }
    return FALSE;
}
void *win_signal(int sig, void (*fn)(int)) {
    if (sig < 0 || sig >= 64) return SIG_DFL;
    void *prev = (void *)g_handlers[sig];
    g_handlers[sig] = fn;
    if (sig == SIGINT || sig == SIGTERM) SetConsoleCtrlHandler(win_ctrl, TRUE);
    return prev ? prev : (void *)SIG_DFL;
}
int win_raise(int sig) {
    void (*fn)(int) = (sig >= 0 && sig < 64) ? g_handlers[sig] : NULL;
    if (fn && fn != SIG_IGN && fn != SIG_DFL) fn(sig);
    return 0;
}
int win_kill(int pid, int sig) {
    if (pid <= 0) { _set_errno(EINVAL); return -1; }
    HANDLE h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE | SYNCHRONIZE, FALSE, (DWORD)pid);
    if (!h) return win_set_errno_from(GetLastError());
    DWORD code = 0;
    int alive = GetExitCodeProcess(h, &code) && code == STILL_ACTIVE;
    if (!alive) { CloseHandle(h); _set_errno(ESRCH); return -1; }
    if (sig == 0) { CloseHandle(h); return 0; }
    BOOL ok = TerminateProcess(h, 1);
    CloseHandle(h);
    return ok ? 0 : win_set_errno_from(GetLastError());
}
int win_getentropy(void *buf, size_t len) {
    unsigned char *p = (unsigned char *)buf;
    while (len > 0) {
        unsigned int v = 0;
        if (rand_s(&v) != 0) return -1;
        size_t take = len < sizeof v ? len : sizeof v;
        memcpy(p, &v, take);
        p += take;
        len -= take;
    }
    return 0;
}
void *win_dlopen(const char *name, int flags) {
    (void)flags;
    HMODULE h = LoadLibraryA(name);
    return h ? (void *)h : NULL;
}
void *win_dlsym(void *handle, const char *name) {
    return (void *)GetProcAddress((HMODULE)handle, name);
}
char *win_dlerror(void) {
    static char buf[512];
    DWORD err = GetLastError();
    DWORD n = FormatMessageA(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, NULL, err, 0, buf, sizeof buf, NULL);
    if (n == 0) snprintf(buf, sizeof buf, "error %lu", (unsigned long)err);
    while (n > 0 && (buf[n - 1] == '\r' || buf[n - 1] == '\n')) buf[--n] = 0;
    return buf;
}
int win_access(const char *path, int mode) {
    wchar_t *w = win_wide((const uint8_t *)path, (size_t)-1);
    if (!w) { _set_errno(EINVAL); return -1; }
    DWORD a = GetFileAttributesW(w);
    free(w);
    if (a == INVALID_FILE_ATTRIBUTES) return win_set_errno_from(GetLastError());
    if (mode == F_OK) return 0;
    if (mode & X_OK) {
        if (a & FILE_ATTRIBUTE_DIRECTORY) return 0;
        const wchar_t *base = w;
        for (const wchar_t *p = w; *p; p++) if (*p == L'\\' || *p == L'/') base = p + 1;
        const wchar_t *exts[] = {L".exe", L".cmd", L".bat", L".com", L".ps1", L".msi"};
        const wchar_t *dot = wcsrchr(base, L'.');
        if (!dot) { _set_errno(EACCES); return -1; }
        for (size_t i = 0; i < sizeof exts / sizeof *exts; i++)
            if (_wcsicmp(dot, exts[i]) == 0) return 0;
        _set_errno(EACCES);
        return -1;
    }
    if ((mode & W_OK) && (a & FILE_ATTRIBUTE_READONLY)) { _set_errno(EACCES); return -1; }
    return 0;
}




void *win_memmem(const void *hay, size_t hay_len, const void *needle, size_t needle_len) {
    const unsigned char *h = (const unsigned char *)hay;
    const unsigned char *n = (const unsigned char *)needle;
    if (needle_len == 0) return (void *)hay;
    if (needle_len > hay_len) return NULL;
    for (size_t i = 0; i + needle_len <= hay_len; i++)
        if (memcmp(h + i, n, needle_len) == 0) return (void *)(h + i);
    return NULL;
}
