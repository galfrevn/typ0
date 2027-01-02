"""Local notices backend for the optional alerts component.

Notices(root, capture, actor, authorize, resolve) returns a callable that
accepts the trimmed terminal arguments string. It stores only fact state and
evidence digests. Evidence bytes are never stored.
"""

import contextlib
import hashlib
import os
import sqlite3
import stat
import time

from tools.factory.protocol import _id
from tools.learning._store import _path, _uri
from tools.learning.warnings import Rule, build

MAX_DISPLAY = 1800


def _out(text: str) -> str:
    if not isinstance(text, str):
        return "Unavailable."
    text = text.strip()
    if not text:
        return "Unavailable."
    try:
        text.encode("ascii")
    except Exception:
        return "Unavailable."
    for ch in text:
        code = ord(ch)
        if code < 32 or code == 127:
            return "Unavailable."
    if len(text) > MAX_DISPLAY:
        text = text[: MAX_DISPLAY - 3] + "..."
    return text


def _id_ok(value) -> bool:
    if not isinstance(value, str) or not value or not value.isascii():
        return False
    try:
        return bool(_id(value))
    except Exception:
        return False


def _ensure_private_dir(path: str, create: bool) -> None:
    try:
        if not os.path.isabs(path):
            raise PermissionError("denied")
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            if not create:
                raise PermissionError("denied")
            os.mkdir(path, 0o700)
            st = os.lstat(path)
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.geteuid()
            or (st.st_mode & 0o077)
        ):
            raise PermissionError("denied")
    except PermissionError:
        raise
    except OSError:
        raise PermissionError("denied")


class Notices:
    def __init__(self, root, capture, actor, authorize, resolve):
        try:
            root_path = _path(root)
        except Exception:
            raise PermissionError("denied")

        self.project = getattr(capture, "project_id", None)
        if not _id_ok(self.project) or not _id_ok(actor):
            raise PermissionError("denied")
        if not callable(authorize) or not callable(resolve):
            raise PermissionError("denied")
        if not hasattr(capture, "withdraw") or not callable(capture.withdraw):
            raise PermissionError("denied")

        self._root = root_path
        self.capture = capture
        self.actor = actor
        self.authorize = authorize
        self.resolve = resolve
        self._init_storage()

    @property
    def root(self):
        from pathlib import Path
        return Path(self._root)

    @property
    def db_path(self):
        from pathlib import Path
        return Path(self._db_path)

    def _ensure_root(self, create: bool) -> None:
        if not os.path.isabs(self._root):
            raise PermissionError("denied")
        try:
            parent_mode = os.lstat(os.path.dirname(self._root)).st_mode
        except OSError as exc:
            raise PermissionError("denied") from exc
        if not stat.S_ISDIR(parent_mode):
            raise PermissionError("denied")
        _ensure_private_dir(self._root, create)

    def _init_storage(self) -> None:
        self._ensure_root(True)
        project_name = hashlib.sha256(
            ("project:" + self.project).encode("ascii")
        ).hexdigest()
        actor_name = hashlib.sha256(
            ("actor:" + self.actor).encode("ascii")
        ).hexdigest()
        project_dir = os.path.join(self._root, project_name)
        actor_dir = os.path.join(project_dir, actor_name)
        _ensure_private_dir(project_dir, True)
        _ensure_private_dir(actor_dir, True)
        self._project_dir = project_dir
        self._actor_dir = actor_dir
        self._db_path = os.path.join(actor_dir, "notices.sqlite3")

        if os.path.lexists(self._db_path):
            self._validate_db_file()
        else:
            try:
                fd = os.open(
                    self._db_path,
                    os.O_CREAT | os.O_EXCL | os.O_RDWR,
                    0o600,
                )
            except OSError:
                raise PermissionError("denied")
            os.close(fd)
            self._validate_db_file()

        con = sqlite3.connect(_uri(self._db_path), uri=True)
        con.execute("PRAGMA secure_delete=ON")
        con.execute("PRAGMA temp_store=MEMORY")
        con.isolation_level = None
        try:
            con.execute("BEGIN IMMEDIATE")
            con.execute(
                "CREATE TABLE IF NOT EXISTS meta("
                "k TEXT PRIMARY KEY, v TEXT NOT NULL)"
            )
            con.execute(
                "CREATE TABLE IF NOT EXISTS notices("
                "fact_id TEXT PRIMARY KEY, "
                "status TEXT NOT NULL, "
                "digest TEXT NOT NULL, "
                "updated_at REAL NOT NULL, "
                "CHECK(status IN ('reviewed','enabled','revoked')))"
            )
            for key, value in (
                ("project", self.project),
                ("actor", self.actor),
            ):
                row = con.execute(
                    "SELECT v FROM meta WHERE k=?", (key,)
                ).fetchone()
                if row is None:
                    con.execute(
                        "INSERT INTO meta(k, v) VALUES(?, ?)",
                        (key, value),
                    )
                elif row[0] != value:
                    raise PermissionError("denied")
            con.execute("COMMIT")
        except Exception:
            try:
                con.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            con.close()

    def _validate_db_file(self) -> None:
        try:
            st = os.lstat(self._db_path)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise PermissionError("denied")
            if (
                st.st_uid != os.geteuid()
                or (st.st_mode & 0o077)
                or st.st_nlink != 1
            ):
                raise PermissionError("denied")
        except PermissionError:
            raise
        except OSError:
            raise PermissionError("denied")

    @contextlib.contextmanager
    def _tx(self, write: bool):
        self._ensure_root(False)
        _ensure_private_dir(self._project_dir, False)
        _ensure_private_dir(self._actor_dir, False)
        self._validate_db_file()
        con = sqlite3.connect(_uri(self._db_path), uri=True)
        con.execute("PRAGMA secure_delete=ON")
        con.execute("PRAGMA temp_store=MEMORY")
        con.isolation_level = None
        try:
            con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            p = con.execute(
                "SELECT v FROM meta WHERE k='project'"
            ).fetchone()
            a = con.execute(
                "SELECT v FROM meta WHERE k='actor'"
            ).fetchone()
            if (
                p is None
                or a is None
                or p[0] != self.project
                or a[0] != self.actor
            ):
                raise PermissionError("denied")
            yield con
            con.execute("COMMIT")
        except Exception:
            try:
                con.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            con.close()

    def _auth(self, action, fact, digest) -> bool:
        if not isinstance(action, str) or not action:
            return False
        if not _id_ok(fact) or not isinstance(digest, str):
            return False
        try:
            return (
                self.authorize(
                    action,
                    self.project,
                    self.actor,
                    fact,
                    digest,
                )
                is True
            )
        except Exception:
            return False

    def _resolve_evidence(self, oid):
        if not _id_ok(oid):
            return None
        try:
            ev = self.resolve(oid)
        except Exception:
            return None
        if type(ev) is not tuple or len(ev) != 4:
            return None
        before, after, visibility, contract_version = ev
        if type(before) is not bytes or type(after) is not bytes:
            return None
        if type(visibility) is bytes:
            vis = visibility
        elif type(visibility) is str:
            try:
                vis = visibility.encode("ascii")
            except Exception:
                return None
        else:
            return None
        if type(contract_version) is not str:
            return None
        if not _id_ok(contract_version):
            return None
        ev = (
            before,
            after,
            visibility,
            contract_version,
            vis,
            contract_version.encode("ascii"),
        )
        if (
            oid.startswith("corr-")
            and len(oid) == 69
            and oid != "corr-" + self._digest("correction", ev)
        ):
            return None
        return ev

    def _digest(self, oid, ev) -> str:
        before, after, _, _, vis, cv = ev
        h = hashlib.sha256()

        def add(data: bytes) -> None:
            h.update(len(data).to_bytes(8, "big"))
            h.update(data)

        add(b"notices-evidence-v1")
        add(self.project.encode("ascii"))
        add(self.actor.encode("ascii"))
        add(oid.encode("ascii"))
        add(before)
        add(after)
        add(vis)
        add(cv)
        return h.hexdigest()

    def _build_rule(self, fact, ev):
        before, after, visibility, contract_version, _, _ = ev
        try:
            rule = build(
                self.capture,
                fact,
                self.actor,
                before,
                after,
                visibility,
                contract_version,
            )
        except Exception:
            return None
        if not isinstance(rule, Rule):
            return None
        if (
            rule.fact_id != fact
            or rule.actor != self.actor
            or rule.project != self.project
            or rule.contract_version != contract_version
        ):
            return None
        return rule

    def _review(self, fact) -> str:
        if not _id_ok(fact):
            return "Invalid fact."
        ev = self._resolve_evidence(fact)
        if ev is None:
            return "Invalid fact."
        digest = self._digest(fact, ev)
        with self._tx(False) as con:
            prev = con.execute(
                "SELECT status, digest, updated_at FROM notices WHERE fact_id=?",
                (fact,),
            ).fetchone()
        if not self._auth("review", fact, digest):
            return "Denied."
        ev2 = self._resolve_evidence(fact)
        if ev2 is None or ev2 != ev:
            return "Denied."
        rule = self._build_rule(fact, ev)
        with self._tx(True) as con:
            cur = con.execute(
                "SELECT status, digest, updated_at FROM notices WHERE fact_id=?",
                (fact,),
            ).fetchone()
            if cur != prev:
                return "Denied."
            if prev is not None and prev[0] == "enabled":
                if prev[1] == digest:
                    if rule is None:
                        return "Review required."
                    return "Already enabled " + fact + "."
                return "Revoke before review " + fact + "."
            if rule is None:
                return "No alert candidate for " + fact + "."
            con.execute(
                "INSERT OR REPLACE INTO notices("
                "fact_id, status, digest, updated_at"
                ") VALUES(?, ?, ?, ?)",
                (fact, "reviewed", digest, time.time()),
            )
        return (
            "Reviewed "
            + fact
            + " evidence "
            + digest[:12]
            + ". Not enabled. No execution. "
            + rule.review()
        )

    def _enable(self, fact) -> str:
        if not _id_ok(fact):
            return "Invalid fact."
        with self._tx(False) as con:
            prev = con.execute(
                "SELECT status, digest, updated_at FROM notices WHERE fact_id=?",
                (fact,),
            ).fetchone()
        if prev is None or prev[0] not in ("reviewed", "enabled"):
            return "Review required."
        status, old_digest = prev[0], prev[1]
        if not self._auth("enable", fact, old_digest):
            return "Denied."
        ev = self._resolve_evidence(fact)
        if ev is None:
            return "Review required."
        digest = self._digest(fact, ev)
        if digest != old_digest:
            return "Review required."
        rule = self._build_rule(fact, ev)
        if rule is None:
            return "Review required."
        with self._tx(True) as con:
            cur = con.execute(
                "SELECT status, digest, updated_at FROM notices WHERE fact_id=?",
                (fact,),
            ).fetchone()
            if cur != prev:
                return "Review required."
            if status == "enabled":
                return "Already enabled " + fact + "."
            updated = con.execute(
                "UPDATE notices SET status='enabled', updated_at=? "
                "WHERE fact_id=? AND status='reviewed' AND digest=?",
                (time.time(), fact, digest),
            )
            if updated.rowcount != 1:
                return "Review required."
        return (
            "Enabled "
            + fact
            + " evidence "
            + digest[:12]
            + ". Notice only. No execution."
        )

    def _check(self, fact, diff) -> str:
        if not _id_ok(fact) or not _id_ok(diff):
            return "Invalid request."
        with self._tx(False) as con:
            row = con.execute(
                "SELECT status, digest FROM notices WHERE fact_id=?",
                (fact,),
            ).fetchone()
        if row is None or row[0] != "enabled":
            return "No enabled alert."
        expected_digest = row[1]
        fact_ev = self._resolve_evidence(fact)
        if fact_ev is None:
            return "Review required."
        fact_digest = self._digest(fact, fact_ev)
        rule = self._build_rule(fact, fact_ev)
        if rule is None or fact_digest != expected_digest:
            return "Review required."
        diff_ev = self._resolve_evidence(diff)
        if diff_ev is None:
            return "Invalid diff."
        diff_digest = self._digest(diff, diff_ev)
        if not self._auth("check", fact, diff_digest):
            return "Denied."
        denied = [False]

        def rule_auth(action, f, a, p, cv):
            if (
                action != "warn"
                or f != fact
                or a != self.actor
                or p != self.project
            ):
                denied[0] = True
                return False
            if self._auth("warn", fact, diff_digest):
                return True
            denied[0] = True
            return False

        before, after, visibility, contract_version, _, _ = diff_ev
        try:
            result = rule.check(
                self.capture,
                contract_version,
                before,
                after,
                visibility,
                authorize=rule_auth,
            )
        except Exception:
            return "Unavailable."
        if result is None:
            if denied[0]:
                return "Denied."
            return "No matching alert for " + diff + ". No execution."
        if not isinstance(result, str) or not result:
            return "Unavailable."
        if not self._auth("check", fact, diff_digest):
            return "Denied."
        if self._resolve_evidence(fact) != fact_ev:
            return "Review required."
        if self._resolve_evidence(diff) != diff_ev:
            return "Invalid diff."
        try:
            got = self.capture.get(fact, self.actor)
        except Exception:
            return "Review required."
        if (
            not isinstance(got, dict)
            or got.get("id") != fact
            or got.get("actor") != self.actor
            or got.get("kind") != "corrected"
        ):
            return "Review required."
        with self._tx(False) as con:
            row = con.execute(
                "SELECT status, digest FROM notices WHERE fact_id=?",
                (fact,),
            ).fetchone()
        if row != ("enabled", expected_digest):
            return "No enabled alert."
        return (
            "Notice: "
            + fact
            + " against "
            + diff
            + ": "
            + result
            + " No execution."
        )

    def _revoke(self, fact) -> str:
        if not _id_ok(fact):
            return "Invalid fact."
        with self._tx(True) as con:
            row = con.execute(
                "SELECT status, digest FROM notices WHERE fact_id=?",
                (fact,),
            ).fetchone()
            digest = row[1] if row is not None else ""
            if not self._auth("revoke", fact, digest):
                return "Denied."
            if row is None:
                con.execute(
                    "INSERT INTO notices("
                    "fact_id, status, digest, updated_at"
                    ") VALUES(?, ?, ?, ?)",
                    (fact, "revoked", "", time.time()),
                )
            elif row[0] != "revoked":
                con.execute(
                    "UPDATE notices SET status='revoked', updated_at=? "
                    "WHERE fact_id=?",
                    (time.time(), fact),
                )
        return "Revoked " + fact + ". No execution."

    def _purge(self, fact) -> str:
        if not _id_ok(fact):
            return "Invalid fact."
        query = "SELECT status, digest, updated_at FROM notices WHERE fact_id=?"
        with self._tx(False) as con:
            row = con.execute(query, (fact,)).fetchone()
        digest = row[1] if row is not None else ""
        ev = None
        if row is None:
            ev = self._resolve_evidence(fact)
            if ev is not None:
                digest = self._digest(fact, ev)
        if not self._auth("purge", fact, digest):
            return "Denied."

        def guard():
            if row is None and self._resolve_evidence(fact) != ev:
                return False
            return self._auth("purge", fact, digest) is True

        try:
            with self._tx(True) as con:
                locked_row = con.execute(query, (fact,)).fetchone()
                if locked_row != row:
                    return "Denied."
                self.capture.withdraw([fact], guard=guard)
                con.execute(
                    "DELETE FROM notices WHERE fact_id=?", (fact,)
                )
        except PermissionError:
            return "Denied."
        except Exception:
            return "Purge failed."
        return "Purged " + fact + ". No execution."

    def _list_page(self, grants, page) -> str:
        start = (page - 1) * 8
        seen = set()
        selected = []
        if not grants:
            return self._list(selected)
        for i, g in enumerate(grants):
            if i >= 4096:
                break
            if not isinstance(g, dict):
                continue
            if g.get("scope") != "high" or g.get("purpose") != "list":
                continue
            if g.get("actor") != self.actor or g.get("project") != self.project:
                continue
            ref = g.get("reference")
            if not _id_ok(ref) or ref in seen:
                continue
            seen.add(ref)
            if len(seen) > start:
                selected.append(ref)
                if len(selected) >= 8:
                    break
        return self._list(selected)

    def _list(self, refs=None) -> str:
        if refs is not None and not refs:
            return "No alerts."
        with self._tx(False) as con:
            if refs is None:
                rows = con.execute(
                    "SELECT fact_id, status, digest FROM notices "
                    "ORDER BY fact_id LIMIT 128"
                ).fetchall()
            else:
                marks = ",".join("?" for _ in refs)
                rows = con.execute(
                    "SELECT fact_id, status, digest FROM notices "
                    "WHERE fact_id IN (" + marks + ") ORDER BY fact_id",
                    refs,
                ).fetchall()
        parts = []
        used = 0
        truncated = False
        for fact, status, digest in rows:
            if (
                not _id_ok(fact)
                or not isinstance(status, str)
                or not isinstance(digest, str)
            ):
                continue
            if not self._auth("list", fact, digest):
                continue
            label = status.upper()
            if label not in ("REVIEWED", "ENABLED", "REVOKED"):
                continue
            if label != "REVOKED":
                ev = self._resolve_evidence(fact)
                if ev is None or self._digest(fact, ev) != digest:
                    continue
                try:
                    got = self.capture.get(fact, self.actor)
                except Exception:
                    continue
                if (
                    not isinstance(got, dict)
                    or got.get("id") != fact
                    or got.get("actor") != self.actor
                    or got.get("kind") != "corrected"
                ):
                    continue
            line = label + " " + fact
            if digest:
                line += " " + digest[:12]
            if used + len(line) + 2 > 1500:
                truncated = True
                break
            parts.append(line)
            used += len(line) + 2
        if truncated and parts:
            parts.append("More omitted")
        if not parts:
            return "No alerts."
        return "; ".join(parts)

    def __call__(self, args: str) -> str:
        try:
            if not isinstance(args, str):
                return _out("Invalid request.")
            s = args.strip()
            if s == "" or s == "list":
                return _out(self._list())
            parts = s.split()
            if len(parts) == 2 and parts[0] == "review":
                return _out(self._review(parts[1]))
            if len(parts) == 2 and parts[0] == "enable":
                return _out(self._enable(parts[1]))
            if len(parts) == 3 and parts[0] == "check":
                return _out(self._check(parts[1], parts[2]))
            if len(parts) == 2 and parts[0] == "revoke":
                return _out(self._revoke(parts[1]))
            if len(parts) == 2 and parts[0] == "purge":
                return _out(self._purge(parts[1]))
            return _out(
                "Usage: /alerts | review FACT | enable FACT | note FACT | "
                "check FACT DIFF | revoke FACT | purge FACT"
            )
        except Exception:
            return _out("Unavailable.")

    def _note_expiry(self, fact, binding, grants, require_list=False):
        now = time.time()
        missing = {"note", "observe", "persist"}
        if require_list:
            missing.add("list")
        expiry = None
        for g in grants:
            if not isinstance(g, dict):
                continue
            scope = g.get("scope")
            purpose = g.get("purpose")
            if scope == "high":
                if purpose != "note" and not (require_list and purpose == "list"):
                    continue
                if (g.get("actor") != self.actor or g.get("project") != self.project
                        or g.get("reference") != fact or g.get("digest") != binding):
                    continue
            elif scope == "low":
                if purpose not in ("observe", "persist"):
                    continue
                if g.get("object") != fact or g.get("actor") != self.actor:
                    continue
                if "project" in g and g.get("project") != self.project:
                    continue
            else:
                continue
            exp = g.get("expires")
            if type(exp) not in (int, float):
                continue
            if not (now < exp < float("inf")):
                continue
            missing.discard(purpose)
            expiry = exp if expiry is None else min(expiry, exp)
        return expiry if not missing else None

    def _available(self, grants, page=None):
        if page is None:
            start = 0
            limit = 32
        else:
            start = (page - 1) * 12
            limit = 12
        seen = set()
        selected = {}
        for g in grants:
            if len(seen) >= start + limit:
                break
            if not isinstance(g, dict):
                continue
            if (g.get("scope") != "high" or g.get("purpose") != "list"
                    or g.get("project") != self.project
                    or g.get("actor") != self.actor):
                continue
            fact = g.get("reference")
            if (not isinstance(fact, str) or len(fact) != 69
                    or not fact.startswith("corr-")):
                continue
            if fact in seen:
                continue
            seen.add(fact)
            if len(seen) > start:
                selected[fact] = []
        if not selected:
            return "No available inputs."
        for g in grants:
            if not isinstance(g, dict):
                continue
            key = g.get("reference") if g.get("scope") == "high" else g.get("object")
            if key in selected:
                selected[key].append(g)
        ok = []
        for fact, bucket in selected.items():
            try:
                ev = self._resolve_evidence(fact)
                if ev is None:
                    continue
                binding = self._digest(fact, ev)
                expiry = self._note_expiry(fact, binding, bucket, True)
                if expiry is None:
                    continue
                if not (self._auth("list", fact, binding)
                        and self._auth("note", fact, binding)):
                    continue
                if any(self.capture.authorize(p, fact, self.actor, expiry)
                       is not True for p in ("observe", "persist")):
                    continue
                ok.append((fact, expiry))
            except Exception:
                continue
        if not ok:
            return "No available inputs."
        out = []
        try:
            with self.capture._tx(write=False) as con:
                for fact, expiry in ok:
                    row = con.execute(
                        "SELECT 1 FROM facts WHERE id=? UNION ALL SELECT 1 FROM tomb WHERE id=? LIMIT 1",
                        (fact, fact)).fetchone()
                    if row is None:
                        out.append((fact, expiry))
        except Exception:
            return "No available inputs."
        now = time.time()
        lines = []
        for fact, expiry in out:
            if expiry > now:
                lines.append("note " + fact)
                if len(lines) == 12:
                    break
        return " | ".join(lines) if lines else "No available inputs."

    def local_handler(self, grants):
        def handler(args):
            try:
                parts = args.split() if isinstance(args, str) else []
                if parts and parts[0] == "available":
                    if len(parts) == 1:
                        return self._available(grants)
                    if len(parts) == 2:
                        page = parts[1]
                        if (len(page) <= 3 and page.isascii() and page.isdigit()
                                and not page.startswith("0") and int(page) <= 342):
                            return self._available(grants, int(page))
                    return "Denied."
                if parts and parts[0] == "list" and len(parts) > 1:
                    if len(parts) != 2:
                        return "Denied."
                    page = parts[1]
                    if (len(page) <= 3 and page.isascii() and page.isdigit()
                            and not page.startswith("0")
                            and 1 <= int(page) <= 512):
                        return _out(self._list_page(grants, int(page)))
                    return "Denied."
                if len(parts) == 2 and parts[0] == "note":
                    fact = parts[1]
                    if (
                        not isinstance(fact, str)
                        or len(fact) != 69
                        or not fact.startswith("corr-")
                    ):
                        return "Denied."
                    ev = self._resolve_evidence(fact)
                    if (
                        ev is None
                        or fact != "corr-" + self._digest("correction", ev)
                    ):
                        return "Denied."
                    binding = self._digest(fact, ev)
                    expiry = self._note_expiry(fact, binding, grants)
                    if expiry is None:
                        return "Denied."

                    def guard(purpose, oid, actor, when):
                        try:
                            if not (
                                purpose in ("observe", "persist")
                                and oid == fact
                                and actor == self.actor
                                and when == expiry
                            ):
                                return False
                            high_ok = self._auth("note", fact, binding)
                            low_ok = (
                                self.capture.authorize(
                                    purpose, oid, actor, when
                                )
                                is True
                            )
                            return high_ok and low_ok
                        except Exception:
                            return False

                    from tools.factory.product import Effect
                    from tools.learning.capture import Capture
                    scoped = Capture(self.capture.path, self.project, guard)
                    if (
                        scoped.remember(
                            Effect("corrected", fact),
                            self.actor,
                            expiry,
                        )
                        is not True
                    ):
                        return "Denied."
                    return (
                        "Saved correction "
                        + fact
                        + ". No new alert or execution."
                    )
                return self(args)
            except Exception:
                return "Denied."

        return handler
