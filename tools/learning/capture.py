import contextlib
import os
import sqlite3
import stat
import time
from pathlib import Path

from tools.factory.protocol import _id


class Capture:
    def __init__(self, path, project_id, authorize):
        self.path = Path(path)
        self.project_id = project_id
        self.authorize = authorize

    def _need(self, ok):
        if not ok:
            raise PermissionError("denied")

    def _validate(self, require_file=True):
        self._need(
            _id(self.project_id)
            and callable(self.authorize)
            and self.path.is_absolute()
        )
        p = self.path
        try:
            st = os.lstat(str(p.parent))
            self._need(
                not stat.S_ISLNK(st.st_mode) and stat.S_ISDIR(st.st_mode)
            )
            self._need(
                st.st_uid == os.geteuid() and not (st.st_mode & 0o077)
            )
            if os.path.lexists(str(p)):
                fst = os.lstat(str(p))
                self._need(
                    not stat.S_ISLNK(fst.st_mode)
                    and stat.S_ISREG(fst.st_mode)
                )
                self._need(
                    fst.st_uid == os.geteuid()
                    and not (fst.st_mode & 0o077)
                    and fst.st_nlink == 1
                )
            else:
                self._need(not require_file)
        except PermissionError:
            raise
        except OSError:
            raise PermissionError("denied")

    def _connect(self):
        self._validate(True)
        con = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)
        con.execute("PRAGMA secure_delete=ON")
        con.execute("PRAGMA temp_store=MEMORY")
        con.isolation_level = None
        return con

    @contextlib.contextmanager
    def _tx(self, write=True):
        con = self._connect()
        try:
            if write:
                con.execute("BEGIN IMMEDIATE")
            else:
                con.execute("PRAGMA query_only=ON")
                con.execute("BEGIN")
            row = con.execute(
                "SELECT v FROM meta WHERE k='project'"
            ).fetchone()
            self._need(row is not None and row[0] == self.project_id)
            yield con
            con.execute("COMMIT")
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def _auth(self, purpose, oid, actor, exp):
        try:
            ok = self.authorize(purpose, oid, actor, exp)
        except Exception:
            raise PermissionError("denied")
        if ok is not True:
            raise PermissionError("denied")

    def _future(self, exp):
        now = time.time()
        self._need(
            not isinstance(exp, bool)
            and isinstance(exp, (int, float))
            and exp == exp
            and exp != float("inf")
            and exp > now
        )
        return now

    def _bfs(self, con, root, extra=None):
        self._need(_id(root))
        seen, queue = {root}, []

        def add(p):
            self._need(_id(p) and p != root)
            if p not in seen:
                seen.add(p)
                self._need(len(seen) <= 256)
                queue.append(p)

        if extra is None:
            rows = con.execute(
                "SELECT parent FROM edges WHERE child=?", (root,)
            ).fetchall()
            self._need(len(rows) <= 16)
            for (p,) in rows:
                add(p)
        else:
            self._need(len(extra) <= 16)
            for p in extra:
                add(p)
        while queue:
            cur = queue.pop()
            rows = con.execute(
                "SELECT parent FROM edges WHERE child=?", (cur,)
            ).fetchall()
            self._need(len(rows) <= 16)
            for (p,) in rows:
                add(p)
        return seen

    def _check_anc(self, con, oid, actor, now, cap):
        self._need(
            con.execute(
                "SELECT 1 FROM tomb WHERE id=?", (oid,)
            ).fetchone()
            is None
        )
        row = con.execute(
            "SELECT actor, expires_at, kind FROM facts WHERE id=?", (oid,)
        ).fetchone()
        self._need(row is not None and row[0] == actor and row[1] > now)
        if cap is not None:
            self._need(cap <= row[1])
        for purpose in ("observe", "persist"):
            self._auth(purpose, oid, actor, row[1])
        return row[2]

    def initialize(self):
        self._validate(False)
        fd = os.open(
            str(self.path), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600
        )
        os.close(fd)
        con = self._connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            con.execute(
                "CREATE TABLE meta("
                "k TEXT PRIMARY KEY, v TEXT NOT NULL)"
            )
            con.execute(
                "CREATE TABLE facts("
                "id TEXT PRIMARY KEY, actor TEXT NOT NULL, "
                "expires_at REAL NOT NULL, kind TEXT NOT NULL, "
                "change_id TEXT, revision INTEGER, fragment_id TEXT)"
            )
            con.execute(
                "CREATE TABLE edges("
                "parent TEXT NOT NULL, child TEXT NOT NULL, "
                "PRIMARY KEY(parent, child))"
            )
            con.execute(
                "CREATE TABLE tomb(id TEXT PRIMARY KEY)"
            )
            con.execute(
                "CREATE UNIQUE INDEX facts_sample "
                "ON facts(change_id, revision, fragment_id) "
                "WHERE change_id IS NOT NULL"
            )
            con.execute(
                "CREATE INDEX edges_child_parent ON edges(child, parent)"
            )
            con.execute(
                "INSERT INTO meta(k, v) VALUES('project', ?)",
                (self.project_id,),
            )
            row = con.execute(
                "SELECT v FROM meta WHERE k='project'"
            ).fetchone()
            self._need(row is not None and row[0] == self.project_id)
            con.execute("COMMIT")
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def _purge(self, con, ids):
        ids = list(ids)
        self._need(all(_id(x) for x in ids))
        if not ids:
            return
        con.execute(
            "CREATE TEMP TABLE _roots(id TEXT PRIMARY KEY)"
        )
        con.execute(
            "CREATE TEMP TABLE _purge(id TEXT PRIMARY KEY)"
        )
        con.executemany(
            "INSERT OR IGNORE INTO _roots VALUES(?)", [(x,) for x in ids]
        )
        con.execute(
            "WITH RECURSIVE d(id) AS ("
            "SELECT id FROM _roots "
            "UNION "
            "SELECT e.child FROM edges e JOIN d ON e.parent = d.id"
            ") INSERT OR IGNORE INTO _purge(id) SELECT id FROM d"
        )
        con.execute(
            "INSERT OR IGNORE INTO tomb(id) SELECT id FROM _purge"
        )
        con.execute(
            "DELETE FROM edges WHERE parent IN (SELECT id FROM _purge) "
            "OR child IN (SELECT id FROM _purge)"
        )
        con.execute(
            "DELETE FROM facts WHERE id IN (SELECT id FROM _purge)"
        )

    def remember(self, effect, actor, exp):
        from tools.factory.product import Effect

        self._need(type(effect) is Effect)
        if effect.withdrawn:
            self.withdraw(effect.withdrawn)
        if effect.kind not in ("corrected", "accepted"):
            return False
        self._need(_id(actor))
        self._need(_id(effect.fact_id))
        if effect.kind == "accepted":
            s = effect.sample
            self._need(
                type(s) is tuple
                and len(s) == 4
                and s[0] == self.project_id
            )
            self._need(
                _id(s[1]) and type(s[2]) is int and s[2] > 0 and _id(s[3])
            )
            change, revision, frag = s[1], s[2], s[3]
        else:
            self._need(effect.sample is None)
            change = revision = frag = None
        with self._tx() as con:
            self._future(exp)
            self._need(
                con.execute(
                    "SELECT 1 FROM tomb WHERE id=?", (effect.fact_id,)
                ).fetchone()
                is None
            )
            self._auth("observe", effect.fact_id, actor, exp)
            self._auth("persist", effect.fact_id, actor, exp)
            self._future(exp)
            row = con.execute(
                "SELECT actor, expires_at, kind, change_id, revision, "
                "fragment_id FROM facts WHERE id=?",
                (effect.fact_id,),
            ).fetchone()
            if row is not None:
                self._need(
                    row == (actor, exp, effect.kind, change, revision, frag)
                )
                return True
            con.execute(
                "INSERT INTO facts VALUES(?, ?, ?, ?, ?, ?, ?)",
                (
                    effect.fact_id,
                    actor,
                    exp,
                    effect.kind,
                    change,
                    revision,
                    frag,
                ),
            )
        return True

    def derive(self, oid, parents, kind, actor, exp):
        self._need(_id(oid) and _id(actor) and kind in ("alert", "operation"))
        plist = list(parents)
        self._need(len(plist) >= 1)
        self._need(len(plist) <= 16 and len(plist) == len(set(plist)))
        with self._tx() as con:
            now = self._future(exp)
            self._need(
                con.execute(
                    "SELECT 1 FROM tomb WHERE id=?", (oid,)
                ).fetchone()
                is None
            )
            seen = self._bfs(con, oid, plist)
            self._auth("observe", oid, actor, exp)
            self._auth("persist", oid, actor, exp)
            row = con.execute(
                "SELECT actor, expires_at, kind, change_id, revision, "
                "fragment_id FROM facts WHERE id=?",
                (oid,),
            ).fetchone()
            old = {
                r[0]
                for r in con.execute(
                    "SELECT parent FROM edges WHERE child=?", (oid,)
                )
            }
            kinds = []
            for aid in seen:
                if aid != oid:
                    kinds.append(
                        self._check_anc(con, aid, actor, now, exp)
                    )
            self._future(exp)
            if kind == "operation":
                self._need("accepted" in kinds)
                self._need("corrected" not in kinds)
                self._need("alert" not in kinds)
            if row is not None:
                self._need(row == (actor, exp, kind, None, None, None))
                self._need(old == set(plist))
                return True
            con.execute(
                "INSERT INTO facts VALUES(?, ?, ?, ?, ?, ?, ?)",
                (oid, actor, exp, kind, None, None, None),
            )
            for p in plist:
                con.execute(
                    "INSERT INTO edges VALUES(?, ?)", (p, oid)
                )
        return True

    def get(self, oid, actor):
        self._need(_id(oid) and _id(actor))
        with self._tx() as con:
            now = time.time()
            seen = self._bfs(con, oid)
            row = con.execute(
                "SELECT kind, actor, expires_at, change_id, revision, "
                "fragment_id FROM facts WHERE id=?",
                (oid,),
            ).fetchone()
            self._need(row is not None)
            for aid in seen:
                self._check_anc(con, aid, actor, now, row[2])
            self._need(row[2] > time.time())
            parents = [
                r[0]
                for r in con.execute(
                    "SELECT parent FROM edges WHERE child=? ORDER BY parent",
                    (oid,),
                )
            ]
            sample = (
                (self.project_id, row[3], row[4], row[5])
                if row[0] == "accepted"
                else None
            )
            return {
                "id": oid,
                "kind": row[0],
                "actor": row[1],
                "expires_at": row[2],
                "parents": parents,
                "sample": sample,
            }

    def withdraw(self, ids):
        with self._tx() as con:
            self._purge(con, ids)

    def expire(self):
        with self._tx() as con:
            now = time.time()
            ids = [
                r[0]
                for r in con.execute(
                    "SELECT id FROM facts WHERE expires_at <= ?", (now,)
                )
            ]
            self._purge(con, ids)
