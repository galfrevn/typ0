import os
import sqlite3
import stat


def _path(path):
    s = os.fspath(path)
    if not isinstance(s, str):
        raise TypeError("path must be str")
    s = str.__str__(s)
    if "\x00" in s:
        raise ValueError("path must not contain NUL")
    if s and s != "/" and (s.endswith("/") or "//" in s or "/./" in s
                           or s.endswith("/.") or s.startswith("./")):
        import pathlib
        s = str(pathlib.Path(s))
    return s


def _uri(p):
    if (not p.startswith("//") and p.isascii() and p.isprintable()
            and "?" not in p and "#" not in p and "%" not in p):
        return "file://" + p + "?mode=rw"
    import pathlib
    return pathlib.Path(p).as_uri() + "?mode=rw"


class _PrivateStore:
    def __init__(self, path, project_id, authorize):
        self._path = _path(path)
        self.project_id = project_id
        self.authorize = authorize

    @property
    def path(self):
        import pathlib
        return pathlib.Path(self._path)

    def _validate(self, require_file=True):
        self._need(self._valid_project(self.project_id)
                   and callable(self.authorize)
                   and os.path.isabs(self._path))
        parent = os.path.dirname(self._path)
        try:
            st = os.lstat(parent)
            self._need(not stat.S_ISLNK(st.st_mode) and stat.S_ISDIR(st.st_mode))
            self._need(st.st_uid == os.geteuid() and not (st.st_mode & 0o077))
            try:
                fst = os.lstat(self._path)
            except FileNotFoundError:
                self._need(not require_file)
            else:
                self._need(not stat.S_ISLNK(fst.st_mode)
                           and stat.S_ISREG(fst.st_mode)
                           and fst.st_uid == os.geteuid()
                           and not (fst.st_mode & 0o077)
                           and fst.st_nlink == 1)
        except PermissionError:
            raise
        except OSError:
            raise PermissionError("denied")

    def _connect(self):
        self._validate(True)
        con = sqlite3.connect(_uri(self._path), uri=True)
        con.execute("PRAGMA secure_delete=ON")
        con.execute("PRAGMA temp_store=MEMORY")
        con.isolation_level = None
        return con
