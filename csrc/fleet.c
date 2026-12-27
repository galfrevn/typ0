#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#elif !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#include "sys.h"
#if defined(_WIN32)
#include "winport.h"
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#else
#include <errno.h>
#include <fcntl.h>
#include <spawn.h>
#include <stdio.h>
#include <string.h>
#include <sys/file.h>
#include <sys/resource.h>
#include <termios.h>
#include <unistd.h>
#if defined(__APPLE__)
#include <sys/clonefile.h>
#endif
#endif

void sys_fleet_room(int32_t agents) {
#if defined(_WIN32)
    (void)agents;
    return;  // handles are not a per-process table here
#else
    struct rlimit r;
    // Those below 1024 are for libcurl, see sys_spare_low.
    rlim_t need = (agents > 20 ? 1024 : 128) + (rlim_t)agents * 6;
    if (getrlimit(RLIMIT_NOFILE, &r) != 0 || r.rlim_cur >= need) return;
    r.rlim_cur = r.rlim_max < need ? r.rlim_max : need;
    (void)setrlimit(RLIMIT_NOFILE, &r);
#endif
}

static int path_of(char out[1024], const uint8_t *path, size_t len) {
    if (len == 0 || len >= 1024) return 0;
    memcpy(out, path, len);
    out[len] = '\0';
    return 1;
}

#if defined(_WIN32)
static int copy_tree_w(const wchar_t *src, const wchar_t *dst);

static int copy_file_w(const wchar_t *src, const wchar_t *dst) {
    DWORD attrs = GetFileAttributesW(src);
    if (attrs == INVALID_FILE_ATTRIBUTES) return -1;
    if (attrs & FILE_ATTRIBUTE_REPARSE_POINT) {
        // A link becomes a link to where it points (without the \"?\ prefix GetFinalPathNameByHandle adds).
        HANDLE h = CreateFileW(src, 0, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, NULL);
        if (h == INVALID_HANDLE_VALUE) return -1;
        wchar_t target[MAX_PATH];
        DWORD n = GetFinalPathNameByHandleW(h, target, MAX_PATH, 0);
        CloseHandle(h);
        if (n == 0 || n >= MAX_PATH) return -1;
        const wchar_t *t = target;
        if (t[0] == L'\\' && t[1] == L'?' && t[2] == L'\\') t += 4;
        else if (t[0] == L'\\' && t[1] == L'?' && t[2] == L'?' && t[3] == L'\\') t += 4;
        return CreateSymbolicLinkW(dst, t, (attrs & FILE_ATTRIBUTE_DIRECTORY) ? SYMBOLIC_LINK_FLAG_DIRECTORY : 0) ? 0 : -1;
    }
    HANDLE in = CreateFileW(src, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (in == INVALID_HANDLE_VALUE) return -1;
    HANDLE out = CreateFileW(dst, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, attrs & FILE_ATTRIBUTE_READONLY ? FILE_ATTRIBUTE_READONLY : FILE_ATTRIBUTE_NORMAL, NULL);
    if (out == INVALID_HANDLE_VALUE) { CloseHandle(in); return -1; }
    uint8_t buf[65536];
    int bad = 0;
    for (;;) {
        DWORD n = 0;
        if (!ReadFile(in, buf, sizeof buf, &n, NULL)) { bad = 1; break; }
        if (n == 0) break;
        DWORD put = 0;
        if (!WriteFile(out, buf, n, &put, NULL) || put != n) { bad = 1; break; }
    }
    CloseHandle(in);
    if (CloseHandle(out) == 0) bad = 1;
    if (bad) DeleteFileW(dst);
    return bad ? -1 : 0;
}

static int copy_tree_w(const wchar_t *src, const wchar_t *dst) {
    if (!CreateDirectoryW(dst, NULL) && GetLastError() != ERROR_ALREADY_EXISTS) return -1;
    wchar_t pat[MAX_PATH];
    size_t sl = wcslen(src), dl = wcslen(dst);
    if (sl + 2 >= MAX_PATH) return -1;
    wcscpy(pat, src);
    wcscat(pat, L"\\*");
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat, &fd);
    if (h == INVALID_HANDLE_VALUE) return -1;
    int bad = 0;
    do {
        if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
        wchar_t child_s[MAX_PATH], child_d[MAX_PATH];
        if (sl + 1 + wcslen(fd.cFileName) >= MAX_PATH || dl + 1 + wcslen(fd.cFileName) >= MAX_PATH) { bad = 1; break; }
        wcscpy(child_s, src); wcscat(child_s, L"\\"); wcscat(child_s, fd.cFileName);
        wcscpy(child_d, dst); wcscat(child_d, L"\\"); wcscat(child_d, fd.cFileName);
        if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) && !(fd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)) {
            if (copy_tree_w(child_s, child_d) != 0) bad = 1;
        } else if (copy_file_w(child_s, child_d) != 0) {
            bad = 1;
        }
    } while (!bad && FindNextFileW(h, &fd));
    FindClose(h);
    return bad ? -1 : 0;
}
#endif

int32_t sys_clone(const uint8_t *from, size_t from_len, const uint8_t *to, size_t to_len) {
#if defined(_WIN32)
    wchar_t *a = win_wide(from, from_len), *b = win_wide(to, to_len);
    int r = a && b ? copy_tree_w(a, b) : -1;
    free(a);
    free(b);
    return r;
#elif defined(__APPLE__)
    char a[1024], b[1024];
    return path_of(a, from, from_len) && path_of(b, to, to_len) && clonefile(a, b, CLONE_NOFOLLOW) == 0 ? 0 : -1;
#else
    (void)from; (void)from_len; (void)to; (void)to_len;
    return -1;
#endif
}

#if defined(_WIN32)
static HANDLE g_locks[64];

int32_t sys_hold(const uint8_t *path, size_t len) {
    wchar_t *w = win_wide(path, len);
    if (!w) return -1;
    HANDLE h = CreateFileW(w, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    free(w);
    if (h == INVALID_HANDLE_VALUE) return -1;
    OVERLAPPED ov;
    memset(&ov, 0, sizeof ov);
    if (!LockFileEx(h, LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY, 0, 1, 0, &ov)) {
        CloseHandle(h);
        return -1;
    }
    for (int i = 0; i < 64; i++)
        if (!g_locks[i]) { g_locks[i] = h; return i + 1; }
    UnlockFileEx(h, 0, 1, 0, &ov);
    CloseHandle(h);
    return -1;
}

void sys_let_go(int32_t lock) {
    if (lock < 1 || lock > 64 || !g_locks[lock - 1]) return;
    HANDLE h = g_locks[lock - 1];
    g_locks[lock - 1] = NULL;
    OVERLAPPED ov;
    memset(&ov, 0, sizeof ov);
    UnlockFileEx(h, 0, 1, 0, &ov);
    CloseHandle(h);
}
#else
int32_t sys_hold(const uint8_t *path, size_t len) {
    char name[1024];
    int fd = path_of(name, path, len) ? open(name, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600) : -1;
    if (fd < 0) return -1;
    if (flock(fd, LOCK_EX | LOCK_NB) == 0) return fd;
    close(fd);
    return -1;
}

void sys_let_go(int32_t lock) { close(lock); }
#endif

#if defined(_WIN32)
static int delete_tree_w(const wchar_t *root) {
    wchar_t pat[MAX_PATH];
    if (wcslen(root) + 2 >= MAX_PATH) return -1;
    wcscpy(pat, root);
    wcscat(pat, L"\\*");
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
            wchar_t child[MAX_PATH];
            if (wcslen(root) + 1 + wcslen(fd.cFileName) >= MAX_PATH) continue;
            wcscpy(child, root);
            wcscat(child, L"\\");
            wcscat(child, fd.cFileName);
            if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) && !(fd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)) {
                delete_tree_w(child);
            } else {
                DWORD a = fd.dwFileAttributes;
                if (a & FILE_ATTRIBUTE_READONLY) SetFileAttributesW(child, a & ~FILE_ATTRIBUTE_READONLY);
                DeleteFileW(child);
            }
        } while (FindNextFileW(h, &fd));
        FindClose(h);
    }
    DWORD a = GetFileAttributesW(root);
    if (a != INVALID_FILE_ATTRIBUTES && (a & FILE_ATTRIBUTE_READONLY)) SetFileAttributesW(root, a & ~FILE_ATTRIBUTE_READONLY);
    return RemoveDirectoryW(root) ? 0 : -1;
}

static DWORD WINAPI delete_run_thread(void *vp) {
    wchar_t *dir = (wchar_t *)vp;
    delete_tree_w(dir);
    free(dir);
    return 0;
}

void sys_remove_run(const uint8_t *runs, size_t runs_len, const uint8_t *name, size_t name_len) {
    char dir[1024], path[1100];
    // Whatever goes wrong before, this only deletes what the program itself puts there: letters and digits below .typ0/state/<program>/runs.
    if (!path_of(dir, runs, runs_len)) return;
    // A Windows path here may spell every separator '\', and the clone paths built in Blood mix the two, so the checks below spell them '/' only.
    for (char *p = dir; *p; p++) if (*p == '\\') *p = '/';
    if ((!strstr(dir, "/.local/state/") && !strstr(dir, "/.typ0/")) || !strstr(dir, "/runs") || strstr(dir, "/..")) return;
    if (name_len == 0 || name_len > 32) return;
    for (size_t i = 0; i < name_len; i++) {
        uint8_t c = name[i];
        if (!((c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z'))) return;
    }
    snprintf(path, sizeof path, "%s/%.*s", dir, (int)name_len, (const char *)name);
    wchar_t *w = win_wide((const uint8_t *)path, (size_t)-1);
    if (!w) return;
    HANDLE t = CreateThread(NULL, 0, delete_run_thread, w, 0, NULL);
    if (t) CloseHandle(t);
    else free(w);
}
#else
void sys_remove_run(const uint8_t *runs, size_t runs_len, const uint8_t *name, size_t name_len) {
    char dir[1024], path[1100];
    // Whatever goes wrong before, this only deletes what the program itself puts there: letters and digits below .local/state/<program>/runs.
    if (!path_of(dir, runs, runs_len) || dir[0] != '/' || !strstr(dir, "/.local/state/") || !strstr(dir, "/runs") || strstr(dir, "/..")) return;
    if (name_len == 0 || name_len > 32) return;
    for (size_t i = 0; i < name_len; i++) {
        uint8_t c = name[i];
        if (!((c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z'))) return;
    }
    snprintf(path, sizeof path, "%s/%.*s", dir, (int)name_len, (const char *)name);
    char *argv[] = {"rm", "-rf", "--", path, NULL}, *envp[] = {NULL};
    pid_t pid;
    posix_spawnattr_t attr;
    posix_spawn_file_actions_t fa;
    if (posix_spawnattr_init(&attr) != 0 || posix_spawn_file_actions_init(&fa) != 0) return;
#if defined(__ANDROID__)
    const char *program = "/system/bin/rm";
#else
    const char *program = "/bin/rm";
#endif
    // In a session of its own it goes on when this program ends first.
    if (posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSID) == 0 && posix_spawn_file_actions_addopen(&fa, 2, "/dev/null", O_WRONLY, 0) == 0)
        (void)posix_spawn(&pid, program, &fa, &attr, argv, envp);
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&attr);
}

#endif

void sys_question(int32_t open) {
#if defined(_WIN32)
    // A line of cooked console input ends at Return, and Ctrl+D ends it empty: only a typed yes counts, as on unix.
    win_console_line_mode(open != 0);
    return;
#else
    static struct termios before;
    static int known;
    if (open) known = tcgetattr(STDIN_FILENO, &before) == 0;
    if (!known) return;
    struct termios now = before;
    if (open) now.c_cc[VEOL] = 27;  // Esc ends the line, as Return does
    (void)tcsetattr(STDIN_FILENO, TCSAFLUSH, &now);
#endif
}
