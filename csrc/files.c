#if defined(_WIN32)
// Files by their real path. Nothing here follows a reparse point, not even in the middle of a path, so the file that was checked is the
// file that is used. Also one short child process with a time limit, for git.
#include "sys.h"
#include "winport.h"
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { CHANGED = -1 };  // beside the errno values: the stamp is another one

extern char **environ;

static wchar_t g_wpath[32768];

static int win_errno_of(DWORD err) {
    win_set_errno_from(err);
    return errno;
}

// The wide path of an absolute byte path, with its folders checked one by one. With `make`, missing folders are made.
// Returns 0, or an errno. The leaf is not checked here.
static int win_folder_of(const uint8_t *path, size_t len, int make) {
    if (len < 3 || len >= sizeof(g_wpath) / sizeof(g_wpath[0]) || memchr(path, 0, len)) return EINVAL;
    wchar_t *w = win_wide(path, len);
    if (!w) return EINVAL;
    wcscpy(g_wpath, w);
    free(w);
    wchar_t *s = g_wpath;
    int rooted = ((s[0] >= L'A' && s[0] <= L'Z') || (s[0] >= L'a' && s[0] <= L'z')) && s[1] == L':'
        || (s[0] == L'\\' && s[1] == L'\\') || s[0] == L'\\' || s[0] == L'/';
    if (!rooted) return EINVAL;
    // The last separator starts the leaf; every folder before it must be a real folder.
    size_t total = wcslen(s);
    if (s[total - 1] == L'\\' || s[total - 1] == L'/') return EINVAL;
    for (size_t i = 1; i < total; i++) {
        if (s[i] != L'\\' && s[i] != L'/') continue;
        s[i] = 0;
        DWORD a = GetFileAttributesW(s);
        int why = 0;
        if (a == INVALID_FILE_ATTRIBUTES) {
            why = make && CreateDirectoryW(s, NULL) ? 0 : win_errno_of(GetLastError());
            if (make && why == ENOENT) why = EINVAL;
        } else if (a & FILE_ATTRIBUTE_REPARSE_POINT) {
            why = ELOOP;
        } else if (!(a & FILE_ATTRIBUTE_DIRECTORY)) {
            why = ENOTDIR;
        }
        s[i] = L'\\';
        if (why) return why;
    }
    return 0;
}

static uint64_t win_stamp_of(const BY_HANDLE_FILE_INFORMATION *info, DWORD attrs) {
    const uint64_t EPOCH = 116444736000000000ull;
    uint64_t parts[6];
    parts[0] = info->dwVolumeSerialNumber;
    parts[1] = ((uint64_t)info->nFileIndexHigh << 32) | info->nFileIndexLow;
    parts[2] = ((uint64_t)info->nFileSizeHigh << 32) | info->nFileSizeLow;
    uint64_t mt = ((uint64_t)info->ftLastWriteTime.dwHighDateTime << 32) | info->ftLastWriteTime.dwLowDateTime;
    uint64_t ct = ((uint64_t)info->ftCreationTime.dwHighDateTime << 32) | info->ftCreationTime.dwLowDateTime;
    parts[3] = mt > EPOCH ? (mt - EPOCH) * 100u : 0;
    parts[4] = ct > EPOCH ? (ct - EPOCH) * 100u : 0;
    parts[5] = attrs;
    uint64_t h = 1469598103934665603u;
    for (size_t i = 0; i < 6; i++) h = (h ^ parts[i]) * 1099511628211u, h ^= h >> 29;
    return h | 1;
}

static uint32_t win_mode_of(DWORD attrs) {
    uint32_t mode = (attrs & FILE_ATTRIBUTE_READONLY) ? 0444 : 0666;
    return mode;
}

static int win_exec_ext(const wchar_t *w) {
    const wchar_t *base = w;
    for (const wchar_t *p = w; *p; p++) if (*p == L'\\' || *p == L'/') base = p + 1;
    const wchar_t *dot = wcsrchr(base, L'.');
    if (!dot) return 0;
    const wchar_t *exts[] = {L".exe", L".cmd", L".bat", L".com", L".ps1", L".msi"};
    for (size_t i = 0; i < sizeof exts / sizeof *exts; i++)
        if (_wcsicmp(dot, exts[i]) == 0) return 1;
    return 0;
}

// Stamp and facts of the leaf itself, following no link. 0 ok (out filled as far as `cap` goes), else an errno.
static int win_look_leaf(uint64_t *out, size_t cap, BY_HANDLE_FILE_INFORMATION *info_out, DWORD *attrs_out) {
    HANDLE h = CreateFileW(g_wpath, FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           NULL, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS, NULL);
    if (h == INVALID_HANDLE_VALUE) return win_errno_of(GetLastError());
    BY_HANDLE_FILE_INFORMATION info;
    DWORD attrs = GetFileAttributesW(g_wpath);
    int ok = GetFileInformationByHandle(h, &info);
    DWORD err = ok ? ERROR_SUCCESS : GetLastError();
    CloseHandle(h);
    if (!ok) return win_errno_of(err);
    if (attrs == INVALID_FILE_ATTRIBUTES) attrs = info.dwFileAttributes;
    if (info_out) *info_out = info;
    if (attrs_out) *attrs_out = attrs;
    uint64_t stamp = win_stamp_of(&info, attrs);
    if (cap > 0) out[0] = stamp;
    if (cap >= 6) {
        const uint64_t EPOCH = 116444736000000000ull;
        uint64_t mt = ((uint64_t)info.ftLastWriteTime.dwHighDateTime << 32) | info.ftLastWriteTime.dwLowDateTime;
        uint64_t ct = ((uint64_t)info.ftCreationTime.dwHighDateTime << 32) | info.ftCreationTime.dwLowDateTime;
        out[1] = ((uint64_t)info.nFileSizeHigh << 32) | info.nFileSizeLow;
        out[2] = win_mode_of(attrs) | (win_exec_ext(g_wpath) ? 0111u : 0);
        out[3] = (attrs & FILE_ATTRIBUTE_REPARSE_POINT) ? 3 : (attrs & FILE_ATTRIBUTE_DIRECTORY) ? 2 : 1;
        out[4] = mt > EPOCH ? (mt - EPOCH) * 100u : 0;
        out[5] = ct > EPOCH ? (ct - EPOCH) * 100u : 0;
    }
    return 0;
}

int32_t sys_file_look(const uint8_t *path, size_t len, uint64_t *out, size_t cap) {
    memset(out, 0, cap * sizeof *out);
    int why = win_folder_of(path, len, 0);
    if (why) return why;
    return win_look_leaf(out, cap, NULL, NULL);
}

int64_t sys_file_read(const uint8_t *path, size_t len, uint8_t *buf, size_t cap) {
    int why = win_folder_of(path, len, 0);
    if (why) return -why;
    DWORD attrs = GetFileAttributesW(g_wpath);
    if (attrs == INVALID_FILE_ATTRIBUTES) return -win_errno_of(GetLastError());
    if (attrs & FILE_ATTRIBUTE_REPARSE_POINT) return -ELOOP;
    if (attrs & FILE_ATTRIBUTE_DIRECTORY) return -EISDIR;
    HANDLE h = CreateFileW(g_wpath, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return -win_errno_of(GetLastError());
    size_t got = 0;
    DWORD err = ERROR_SUCCESS;
    while (got < cap) {
        DWORD want = (DWORD)(cap - got > 0x10000000u ? 0x10000000u : cap - got);
        DWORD n = 0;
        if (!ReadFile(h, buf + got, want, &n, NULL)) { err = GetLastError(); break; }
        if (n == 0) break;
        got += n;
    }
    CloseHandle(h);
    return err == ERROR_SUCCESS ? (int64_t)got : -(int64_t)win_errno_of(err);
}

int32_t sys_file_save(const uint8_t *path, size_t len, const uint8_t *data, size_t size, uint32_t mode, uint64_t stamp) {
    static unsigned count;
    int why = win_folder_of(path, len, 1);
    if (why) return why;
    // The leaf name, and the folder made into a wide prefix.
    wchar_t leaf_name[1024];
    const wchar_t *leaf = g_wpath;
    for (const wchar_t *p = g_wpath; *p; p++) if (*p == L'\\' || *p == L'/') leaf = p + 1;
    if (wcslen(leaf) >= sizeof leaf_name / sizeof leaf_name[0]) return EINVAL;
    wcscpy(leaf_name, leaf);
    wchar_t temp[MAX_PATH];
    size_t dirlen = (size_t)(leaf - g_wpath);
    if (dirlen + 48 >= sizeof temp / sizeof temp[0]) return EINVAL;
    wcsncpy(temp, g_wpath, dirlen);
    temp[dirlen] = 0;
    wsprintfW(temp + dirlen, L".tmp-%lu-%u", (unsigned long)GetCurrentProcessId(), count++);
    HANDLE h = CreateFileW(temp, GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return win_errno_of(GetLastError());
    why = 0;
    for (size_t at = 0; at < size && !why;) {
        DWORD want = (DWORD)(size - at > 0x10000000u ? 0x10000000u : size - at);
        DWORD put = 0;
        if (!WriteFile(h, data + at, want, &put, NULL)) why = win_errno_of(GetLastError());
        else if (put == 0) why = EIO;
        else at += put;
    }
    if (!why && stamp) {
        uint64_t now_stamp = 0;
        if (win_look_leaf(&now_stamp, 1, NULL, NULL) != 0 || now_stamp != stamp) why = CHANGED;
    }
    if (!why && mode && !(mode & 0200)) SetFileAttributesW(temp, FILE_ATTRIBUTE_READONLY);
    if (CloseHandle(h) == 0 && !why) why = win_errno_of(GetLastError());
    if (!why) {
        DWORD attrs = GetFileAttributesW(g_wpath);
        if (attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_READONLY))
            SetFileAttributesW(g_wpath, attrs & ~FILE_ATTRIBUTE_READONLY);
        if (!MoveFileExW(temp, g_wpath, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH))
            why = win_errno_of(GetLastError());
    }
    if (why) DeleteFileW(temp);
    return why;
}

int32_t sys_file_remove(const uint8_t *path, size_t len, uint64_t stamp, size_t keep) {
    int why = win_folder_of(path, len, 0);
    if (why) return why;
    if (stamp) {
        uint64_t now_stamp = 0;
        if (win_look_leaf(&now_stamp, 1, NULL, NULL) != 0 || now_stamp != stamp) return CHANGED;
    }
    DWORD attrs = GetFileAttributesW(g_wpath);
    if (attrs == INVALID_FILE_ATTRIBUTES) return win_errno_of(GetLastError());
    if (attrs & FILE_ATTRIBUTE_DIRECTORY) return EISDIR;
    if ((attrs & FILE_ATTRIBUTE_READONLY) && !DeleteFileW(g_wpath)) {
        SetFileAttributesW(g_wpath, attrs & ~FILE_ATTRIBUTE_READONLY);
    }
    if (!DeleteFileW(g_wpath)) return win_errno_of(GetLastError());
    // Then the folders above it that are empty now, but none whose path has `keep` bytes or fewer.
    wchar_t *w = win_wide(path, len);
    if (!w) return 0;
    size_t at = wcslen(w);
    while (at > 2) {
        while (at > 0 && w[at - 1] != L'\\' && w[at - 1] != L'/') at--;
        if (at < 2) break;
        at--;  // drop the separator: the folder itself
        // compare against keep in bytes of the UTF-8 path
        char *u = win_utf8(w);
        size_t ulen = u ? strlen(u) : 0;
        free(u);
        if (at <= keep || ulen <= keep) break;
        w[at] = 0;
        if (!RemoveDirectoryW(w)) break;
    }
    free(w);
    return why;
}

int32_t sys_file_date(const uint8_t *path, size_t len, uint64_t ns) {
    int why = win_folder_of(path, len, 0);
    if (why) return why;
    HANDLE h = CreateFileW(g_wpath, FILE_WRITE_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           NULL, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    if (h == INVALID_HANDLE_VALUE) return win_errno_of(GetLastError());
    const uint64_t EPOCH = 116444736000000000ull;
    uint64_t v = EPOCH + ns / 100u;
    FILETIME ft;
    ft.dwLowDateTime = (DWORD)v;
    ft.dwHighDateTime = (DWORD)(v >> 32);
    int ok = SetFileTime(h, &ft, &ft, &ft);
    DWORD err = ok ? ERROR_SUCCESS : GetLastError();
    CloseHandle(h);
    return ok ? 0 : win_errno_of(err);
}

int32_t sys_file_cut(int32_t fd, uint64_t size) {
    (void)fd; (void)size;
    return -1;  // the fd is Blood std's, on a path this program only takes when a write already failed
}

typedef struct {
    int fd;
    const uint8_t *data;
    size_t len;
    volatile LONG done;
} RunFeed;
typedef struct {
    int fd;
    uint8_t *out;
    size_t cap, got;
    volatile LONG stop, overflow;
} RunRead;

static DWORD WINAPI run_feed(void *vp) {
    RunFeed *t = (RunFeed *)vp;
    size_t at = 0;
    while (at < t->len) {
        ssize_t n = win_write(t->fd, t->data + at, t->len - at);
        if (n <= 0) break;
        at += (size_t)n;
    }
    t->done = 1;
    return 0;
}

static DWORD WINAPI run_read(void *vp) {
    RunRead *t = (RunRead *)vp;
    while (!t->stop) {
        if (win_read_ready(t->fd) == 1) {
            if (t->got == t->cap) { t->overflow = 1; break; }
            ssize_t n = win_read(t->fd, t->out + t->got, t->cap - t->got);
            if (n > 0) { t->got += (size_t)n; continue; }
            if (n == 0) break;
            if (errno != EAGAIN && errno != EINTR) break;
        } else {
            Sleep(1);
        }
    }
    return 0;
}

int64_t sys_run(const uint8_t *argv, size_t argv_len, const uint8_t *env, size_t env_len, const uint8_t *input, size_t input_len,
                uint8_t *out, size_t cap, uint32_t ms) {
    char words[16384], *args[64], *vars[512];
    size_t na = 0, nv = 0, got = 0;
    if (argv_len + env_len + 2 > sizeof words) return -E2BIG;
    memcpy(words, argv, argv_len);
    words[argv_len] = 0;
    memcpy(words + argv_len + 1, env, env_len);
    words[argv_len + 1 + env_len] = 0;
    for (char *p = words; p < words + argv_len && na < 63; p += strlen(p) + 1) args[na++] = p;
    char *own = words + argv_len + 1;
    for (char *p = own; p < own + env_len && nv < 32; p += strlen(p) + 1) vars[nv++] = p;
    size_t ours = nv;
    for (char **e = environ; e && *e && nv < 511; e++) {
        size_t i = 0, n = strcspn(*e, "=");
        while (i < ours && (strncmp(*e, vars[i], n) != 0 || vars[i][n] != '=')) i++;
        if (i == ours) vars[nv++] = *e;
    }
    args[na] = vars[nv] = NULL;
    if (!na) return -EIO;

    wchar_t *name_w = win_wide((const uint8_t *)args[0], (size_t)-1);
    wchar_t exe[MAX_PATH];
    const wchar_t *exe_path = NULL;
    int via_cmd = 0;
    if (name_w && (wcschr(name_w, L'\\') || wcschr(name_w, L'/'))) {
        wcscpy(exe, name_w);
        exe_path = exe;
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
        if (!found) {
            wcscpy(exe, name_w);
            exe_path = exe;
        }
    }
    wchar_t *cmdline = NULL;
    wchar_t comspec[MAX_PATH];
    if (via_cmd) {
        if (!GetEnvironmentVariableW(L"ComSpec", comspec, MAX_PATH)) wcscpy(comspec, L"cmd.exe");
        wchar_t *joined = win_join_words(args);
        if (joined) {
            size_t need = wcslen(comspec) + 5 + wcslen(joined) + 1;
            cmdline = (wchar_t *)malloc(need * sizeof *cmdline);
            if (cmdline) { wcscpy(cmdline, comspec); wcscat(cmdline, L" /c "); wcscat(cmdline, joined); }
            free(joined);
        }
    } else {
        cmdline = win_join_words(args);
    }
    wchar_t *envb = NULL;
    int have_env = win_build_env(vars, &envb) == 0;
    int in_p[2] = {-1, -1}, out_p[2] = {-1, -1};
    HANDLE err = win_nul_handle(1);
    int pipes_ok = win_pipe_ex(in_p, 1, 0) == 0 && win_pipe_ex(out_p, 0, 1) == 0;
    STARTUPINFOW si = {sizeof si};
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = pipes_ok ? win_handle_of(in_p[0]) : NULL;
    si.hStdOutput = pipes_ok ? win_handle_of(out_p[1]) : NULL;
    si.hStdError = err;
    PROCESS_INFORMATION pi;
    BOOL made = cmdline && have_env && pipes_ok && err
        && CreateProcessW(via_cmd ? NULL : exe_path, cmdline, NULL, NULL, TRUE,
                          CREATE_UNICODE_ENVIRONMENT, envb, NULL, &si, &pi);
    free(name_w);
    free(cmdline);
    free(envb);
    if (err) CloseHandle(err);
    int why = made ? 0 : EIO;
    HANDLE feed_t = NULL, read_t = NULL;
    RunFeed feed;
    RunRead reader;
    if (made) {
        if (in_p[0] >= 0) win_close(in_p[0]);
        if (out_p[1] >= 0) win_close(out_p[1]);
        feed = (RunFeed){in_p[1], input, input_len, 0};
        reader = (RunRead){out_p[0], out, cap, 0, 0, 0};
        read_t = CreateThread(NULL, 0, run_read, &reader, 0, NULL);
        feed_t = CreateThread(NULL, 0, run_feed, &feed, 0, NULL);
        DWORD wr = WaitForSingleObject(pi.hProcess, ms);
        if (wr == WAIT_TIMEOUT) {
            TerminateProcess(pi.hProcess, 1);
            why = ETIMEDOUT;
        }
        if (feed_t) { WaitForSingleObject(feed_t, INFINITE); CloseHandle(feed_t); }
        if (in_p[1] >= 0) win_close(in_p[1]);
        // Let the reader take what the pipe still holds, to its end; only a grandchild holding it open outwaits this.
        if (read_t && WaitForSingleObject(read_t, 1000) == WAIT_TIMEOUT) reader.stop = 1;
        if (read_t) {
            WaitForSingleObject(read_t, 200);
            CloseHandle(read_t);
        }
        if (out_p[0] >= 0) win_close(out_p[0]);
        DWORD code = 0;
        GetExitCodeProcess(pi.hProcess, &code);
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
        got = reader.got;
        if (!why && reader.overflow) why = EFBIG;
        if (!why && code != 0) why = ECANCELED;
    } else {
        if (in_p[0] >= 0) win_close(in_p[0]);
        if (in_p[1] >= 0) win_close(in_p[1]);
        if (out_p[0] >= 0) win_close(out_p[0]);
        if (out_p[1] >= 0) win_close(out_p[1]);
    }
    return why ? -(int64_t)why : (int64_t)got;
}
#else
// Files by their real path. Nothing here follows a symbolic link, not even in the middle of a path, so the file that was checked is the
// file that is used. Also one short child process with a time limit, for git.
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

#if defined(__APPLE__)
#include <copyfile.h>
#endif
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#if defined(__linux__)
#include <sys/syscall.h>
#endif
#include <sys/wait.h>
#include <unistd.h>

#if defined(__APPLE__)
#define FOLDER O_SEARCH
#define TIME(st, what) ((uint64_t)(st).st_##what##timespec.tv_sec * 1000000000u + (uint64_t)(st).st_##what##timespec.tv_nsec)
#else
#define FOLDER (O_PATH | O_DIRECTORY)
#define TIME(st, what) ((uint64_t)(st).st_##what##tim.tv_sec * 1000000000u + (uint64_t)(st).st_##what##tim.tv_nsec)
#endif

enum { CHANGED = -1 };  // beside the errno values: the stamp is another one

extern char **environ;
static char g_path[4096];

// Opens the folder of an absolute path, and makes the missing ones when `make` is set. `leaf` becomes the last part of the path.
static int folder_of(const uint8_t *path, size_t len, int make, char **leaf) {
    if (len < 2 || len >= sizeof g_path || path[0] != '/' || path[len - 1] == '/' || memchr(path, 0, len)) return errno = EINVAL, -1;
    memcpy(g_path, path, len);
    g_path[len] = 0;
    int at = open("/", FOLDER | O_CLOEXEC);
    char *part = g_path + 1;
    for (char *end; at >= 0 && (end = strchr(part, '/')); part = end + 1) {
        *end = 0;
        int next = openat(at, part, FOLDER | O_NOFOLLOW | O_CLOEXEC);
        if (next < 0 && errno == ENOENT && make && (mkdirat(at, part, 0777) == 0 || errno == EEXIST))
            next = openat(at, part, FOLDER | O_NOFOLLOW | O_CLOEXEC);
        int why = errno;
        close(at);
        errno = why;
        at = next;
    }
    *leaf = part;
    return at;
}

static uint64_t stamp_of(const struct stat *st) {
    const uint64_t parts[] = {(uint64_t)st->st_dev, st->st_ino, (uint64_t)st->st_size, TIME(*st, m), TIME(*st, c), st->st_mode};
    uint64_t h = 1469598103934665603u;
    for (size_t i = 0; i < sizeof parts / sizeof *parts; i++) h = (h ^ parts[i]) * 1099511628211u, h ^= h >> 29;
    return h | 1;
}

static uint64_t stamp_at(int dir, const char *leaf, struct stat *st) {
    return fstatat(dir, leaf, st, AT_SYMLINK_NOFOLLOW) == 0 ? stamp_of(st) : 0;
}

int32_t sys_file_look(const uint8_t *path, size_t len, uint64_t *out, size_t cap) {
    char *leaf;
    struct stat st;
    memset(out, 0, cap * sizeof *out);
    int dir = folder_of(path, len, 0, &leaf);
    if (dir < 0) return errno;
    out[0] = stamp_at(dir, leaf, &st);
    int why = out[0] ? 0 : errno;
    close(dir);
    if (why || cap < 6) return why;
    out[1] = (uint64_t)st.st_size;
    out[2] = st.st_mode & 07777;
    out[3] = S_ISREG(st.st_mode) ? 1 : S_ISDIR(st.st_mode) ? 2 : S_ISLNK(st.st_mode) ? 3 : 4;
    out[4] = TIME(st, m);
    out[5] = TIME(st, c);
    return 0;
}

// One system call where the kernel can refuse links by itself: searches open many files.
static int open_file(const uint8_t *path, size_t len) {
    static char name[sizeof g_path];
    if (len >= sizeof name || memchr(path, 0, len)) return errno = EINVAL, -1;
    memcpy(name, path, len);
    name[len] = 0;
#if defined(__APPLE__)
    return open(name, O_RDONLY | O_NOFOLLOW_ANY | O_NONBLOCK | O_CLOEXEC);
#else
    const struct { uint64_t flags, mode, resolve; } how = {O_RDONLY | O_NONBLOCK | O_CLOEXEC, 0, 4};  // RESOLVE_NO_SYMLINKS
    int fd = (int)syscall(437, AT_FDCWD, name, &how, sizeof how);  // openat2, since Linux 5.6
    if (fd >= 0 || (errno != ENOSYS && errno != EPERM)) return fd;
    char *leaf;
    int dir = folder_of(path, len, 0, &leaf);
    if (dir < 0) return -1;
    fd = openat(dir, leaf, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    int why = errno;
    close(dir);
    errno = why;
    return fd;
#endif
}

int64_t sys_file_read(const uint8_t *path, size_t len, uint8_t *buf, size_t cap) {
    struct stat st;
    int fd = open_file(path, len), why;
    if (fd < 0) return -errno;
    size_t got = 0;
    ssize_t n = fstat(fd, &st) == 0 && S_ISREG(st.st_mode) ? 1 : (errno = EINVAL, -1);
    while (n > 0 && got < cap) {
        n = read(fd, buf + got, cap - got);
        if (n > 0) got += (size_t)n;
        else if (n < 0 && errno == EINTR) n = 1;
    }
    why = errno;
    close(fd);
    return n < 0 ? -why : (int64_t)got;
}

// Finder's tags and comments, and the access list.
__attribute__((noinline)) static void take_tags(int dir, const char *leaf, int fd) {
#if defined(__APPLE__)
    int old = openat(dir, leaf, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (old >= 0) fcopyfile(old, fd, NULL, COPYFILE_XATTR | COPYFILE_ACL), close(old);
#else
    (void)dir; (void)leaf; (void)fd;
#endif
}

int32_t sys_file_save(const uint8_t *path, size_t len, const uint8_t *data, size_t size, uint32_t mode, uint64_t stamp) {
    static unsigned count;
    char *leaf, temp[48];
    struct stat st;
    int dir = folder_of(path, len, 1, &leaf);
    if (dir < 0) return errno;
    snprintf(temp, sizeof temp, ".tmp-%d-%u", (int)getpid(), count++);
    int fd = openat(dir, temp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, mode ? 0600 : 0666), why = fd < 0 ? errno : 0;
    if (fd >= 0) {
        for (size_t at = 0; at < size && !why;) {
            ssize_t n = write(fd, data + at, size - at);
            if (n > 0) at += (size_t)n;
            else if (n == 0 || errno != EINTR) why = n ? errno : EIO;
        }
        if (!why && stamp) take_tags(dir, leaf, fd);
        // Last of all: is the file still the one that was read? Its owner stays, as far as we may set it.
        if (!why && stamp_at(dir, leaf, &st) != stamp) why = CHANGED;
        if (!why && stamp && st.st_uid != geteuid() && fchown(fd, st.st_uid, st.st_gid) != 0) errno = 0;
        if (!why && mode && fchmod(fd, (mode_t)mode) != 0) why = errno;
        if (close(fd) != 0 && !why) why = errno;
        if (!why && renameat(dir, temp, dir, leaf) != 0) why = errno;
        if (why) unlinkat(dir, temp, 0);
    }
    close(dir);
    return why;
}

int32_t sys_file_remove(const uint8_t *path, size_t len, uint64_t stamp, size_t keep) {
    char *leaf;
    struct stat st;
    int dir = folder_of(path, len, 0, &leaf);
    if (dir < 0) return errno;
    int why = stamp && stamp_at(dir, leaf, &st) != stamp ? CHANGED : unlinkat(dir, leaf, 0) ? errno : 0;
    close(dir);
    // Then the folders above it that are empty now, but none whose path has `keep` bytes or fewer.
    while (!why) {
        while (len && path[len - 1] != '/') len--;
        if (len < 2 || --len <= keep || (dir = folder_of(path, len, 0, &leaf)) < 0) break;
        int full = unlinkat(dir, leaf, AT_REMOVEDIR);
        close(dir);
        if (full) break;
    }
    return why;
}

int32_t sys_file_date(const uint8_t *path, size_t len, uint64_t ns) {
    char *leaf;
    int dir = folder_of(path, len, 0, &leaf);
    if (dir < 0) return errno;
    const struct timespec at = {(time_t)(ns / 1000000000u), (long)(ns % 1000000000u)};
    int why = utimensat(dir, leaf, (const struct timespec[]){at, at}, AT_SYMLINK_NOFOLLOW) ? errno : 0;
    close(dir);
    return why;
}

int32_t sys_file_cut(int32_t fd, uint64_t size) { return ftruncate(fd, (off_t)size); }

int64_t sys_run(const uint8_t *argv, size_t argv_len, const uint8_t *env, size_t env_len, const uint8_t *input, size_t input_len,
                uint8_t *out, size_t cap, uint32_t ms) {
    char words[16384], *args[64], *vars[512];
    size_t na = 0, nv = 0, got = 0;
    int in[2], back[2], status = 0;
    pid_t pid = -1;
    if (argv_len + env_len + 2 > sizeof words) return -E2BIG;
    memcpy(words, argv, argv_len);
    words[argv_len] = 0;
    memcpy(words + argv_len + 1, env, env_len);
    words[argv_len + 1 + env_len] = 0;
    for (char *p = words; p < words + argv_len && na < 63; p += strlen(p) + 1) args[na++] = p;
    char *own = words + argv_len + 1;
    for (char *p = own; p < own + env_len && nv < 32; p += strlen(p) + 1) vars[nv++] = p;
    size_t ours = nv;
    for (char **e = environ; e && *e && nv < 511; e++) {
        size_t i = 0, n = strcspn(*e, "=");
        while (i < ours && (strncmp(*e, vars[i], n) != 0 || vars[i][n] != '=')) i++;
        if (i == ours) vars[nv++] = *e;
    }
    args[na] = vars[nv] = NULL;
    if (!na || pipe(in) != 0) return -EIO;
    if (pipe(back) != 0) return close(in[0]), close(in[1]), -EIO;
    int fds[] = {in[0], in[1], back[0], back[1]};
    for (int i = 0; i < 4; i++) fcntl(fds[i], F_SETFD, FD_CLOEXEC);
    fcntl(in[1], F_SETFL, O_NONBLOCK);
    fcntl(back[0], F_SETFL, O_NONBLOCK);
    posix_spawn_file_actions_t fa;
    posix_spawnattr_t attr;
    sigset_t plain;
    sigemptyset(&plain);
    posix_spawn_file_actions_init(&fa);
    posix_spawnattr_init(&attr);
    posix_spawn_file_actions_adddup2(&fa, in[0], 0);
    posix_spawn_file_actions_adddup2(&fa, back[1], 1);
    posix_spawn_file_actions_addopen(&fa, 2, "/dev/null", O_WRONLY, 0);
    posix_spawnattr_setsigmask(&attr, &plain);
    sigaddset(&plain, SIGPIPE);
    posix_spawnattr_setsigdefault(&attr, &plain);
    posix_spawnattr_setpgroup(&attr, 0);
    posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETPGROUP);
    int why = posix_spawnp(&pid, args[0], &fa, &attr, args, vars);
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&attr);
    close(in[0]);
    close(back[1]);
    uint64_t end = sys_now_ms() + ms;
    void (*pipe_signal)(int) = signal(SIGPIPE, SIG_IGN);  // a child that stops reading gives EPIPE
    while (!why) {
        uint64_t now = sys_now_ms();
        struct pollfd p[] = {{back[0], POLLIN, 0}, {input_len ? in[1] : -1, POLLOUT, 0}};
        if (!input_len && in[1] >= 0) close(in[1]), in[1] = -1;
        if (now >= end) { why = ETIMEDOUT; break; }
        if (poll(p, 2, (int)(end - now)) <= 0) continue;
        if (p[1].revents) {
            ssize_t n = write(in[1], input, input_len);
            if (n > 0) input += n, input_len -= (size_t)n;
            else if (errno != EAGAIN && errno != EINTR) input_len = 0;
        }
        if (p[0].revents) {
            if (got == cap) { why = EFBIG; break; }
            ssize_t n = read(back[0], out + got, cap - got);
            if (n > 0) got += (size_t)n;
            else if (n == 0) break;
            else if (errno != EAGAIN && errno != EINTR) { why = errno; break; }
        }
    }
    if (in[1] >= 0) close(in[1]);
    close(back[0]);
    signal(SIGPIPE, pipe_signal);
    if (pid > 0 && why) kill(-pid, SIGKILL);
    while (pid > 0 && waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
    if (!why && !(WIFEXITED(status) && WEXITSTATUS(status) == 0)) why = ECANCELED;
    return why ? -(int64_t)why : (int64_t)got;
}
#endif

