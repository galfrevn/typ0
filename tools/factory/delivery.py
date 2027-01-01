# delivery.py
import contextlib
import json
import os
import pathlib
import sqlite3
import stat
from dataclasses import dataclass
from hashlib import sha256

from . import protocol, trees
from .snapshot import apply
from .verdict import Result

VERSION = 2
SCHEMA = (
    "CREATE TABLE meta (project TEXT NOT NULL)",
    "CREATE TABLE artifacts ("
    "approval_id TEXT PRIMARY KEY, actor TEXT NOT NULL, destination TEXT NOT NULL, "
    "identity TEXT NOT NULL, evidence_id TEXT NOT NULL, verification TEXT NOT NULL, "
    "artifact_hash TEXT NOT NULL)",
    "CREATE TABLE files ("
    "approval_id TEXT NOT NULL, path TEXT NOT NULL, content BLOB NOT NULL, "
    "PRIMARY KEY (approval_id, path))",
    "CREATE TABLE patches ("
    "approval_id TEXT NOT NULL, seq INTEGER NOT NULL, path TEXT NOT NULL, "
    "old_sha TEXT NOT NULL, "
    "PRIMARY KEY (approval_id, seq), UNIQUE (approval_id, path))",
    "CREATE TABLE reviews ("
    "approval_id TEXT NOT NULL, ref TEXT NOT NULL, actor TEXT NOT NULL, "
    "PRIMARY KEY (approval_id, ref))",
)

_PATCH_BASE = (
    (0, "approval_id", "TEXT", 1, None, 1, 0),
    (1, "seq", "INTEGER", 1, None, 2, 0),
    (2, "path", "TEXT", 1, None, 0, 0),
    (3, "old_sha", "TEXT", 1, None, 0, 0),
)
_PATCH_COLUMNS = {
    1: _PATCH_BASE + ((4, "replacement", "BLOB", 1, None, 0, 0),),
    2: _PATCH_BASE,
}


def _check_schema(db):
    row = db.execute("PRAGMA user_version").fetchone()
    if row is None or type(row[0]) is not int:
        raise ValueError("unsupported schema version")
    version = row[0]
    expected = _PATCH_COLUMNS.get(version)
    if expected is None:
        raise ValueError("unsupported schema version")
    actual = tuple(db.execute("PRAGMA table_xinfo(patches)").fetchall())
    if actual != expected:
        raise ValueError("unsupported schema")
    return version


def _valid_id(value):
    return type(value) is str and protocol._id(value)


def release_ref(
    project,
    actor,
    approval_id,
    identity,
    evidence_id,
    receipt_id,
    original_ref,
):
    """Deterministic local release digest binding the release context.

    The digest binds project, actor, approval, identity, evidence, receipt,
    and the caller's original intent second component so that replay after a
    crash or with a changed approval produces a different intent and is
    rejected by the journal.
    """
    if not _valid_id(project):
        raise ValueError("project")
    if not _valid_id(actor):
        raise ValueError("actor")
    if not _valid_id(approval_id):
        raise ValueError("approval")
    if type(identity) is not tuple or len(identity) != 10:
        raise ValueError("identity")
    if not all(type(x) is str for x in identity):
        raise ValueError("identity")
    if not _valid_id(evidence_id):
        raise ValueError("evidence")
    if not _valid_id(receipt_id):
        raise ValueError("receipt")
    if not _valid_id(original_ref):
        raise ValueError("original ref")
    return trees._digest(
        "release",
        (
            project,
            actor,
            approval_id,
            identity,
            evidence_id,
            receipt_id,
            original_ref,
        ),
    )


def _enc_identity(identity):
    if type(identity) is not tuple or len(identity) != 10:
        raise ValueError("identity")
    if not all(type(x) is str for x in identity):
        raise ValueError("identity")
    return json.dumps(list(identity), ensure_ascii=True, separators=(",", ":"))


def _dec_identity(text):
    if type(text) is not str:
        raise ValueError("identity")
    value = json.loads(text)
    if type(value) is not list or len(value) != 10:
        raise ValueError("identity")
    if not all(type(x) is str for x in value):
        raise ValueError("identity")
    return tuple(value)


def _tree(snapshot):
    if type(snapshot) is not tuple:
        raise ValueError("tree")
    out = {}
    for item in snapshot:
        if type(item) is not tuple or len(item) != 2:
            raise ValueError("tree")
        path, content = item
        if type(path) is not str or type(content) is not bytes:
            raise ValueError("tree")
        if path in out:
            raise ValueError("tree")
        out[path] = content
    if tuple(sorted(out.items())) != snapshot:
        raise ValueError("tree canonical")
    if apply(snapshot, (), writable=frozenset()) != snapshot:
        raise ValueError("tree invalid")
    return out


def _make_patches(base_map, delivery_map, paths):
    if type(paths) is not frozenset:
        raise ValueError("paths")
    if not all(type(p) is str for p in paths):
        raise ValueError("paths")
    if set(delivery_map) != set(base_map):
        raise ValueError("tree paths")
    for path, content in delivery_map.items():
        if path not in paths and content != base_map[path]:
            raise ValueError("change outside release")
    patches = []
    for path in sorted(paths):
        if path not in base_map:
            raise ValueError("unknown path")
        old = base_map[path]
        new = delivery_map[path]
        if old != new:
            patches.append((path, sha256(old).hexdigest(), new))
    result = tuple(patches)
    writable = frozenset(p for p, _, _ in result)
    if apply(tuple(sorted(base_map.items())), result, writable=writable) != tuple(sorted(delivery_map.items())):
        raise ValueError("patch reconstruct")
    return result


def _artifact_hash(
    project_id,
    actor,
    approval_id,
    identity,
    delivery,
    patches,
    evidence_id,
    verification,
):
    return trees._digest(
        "artifact",
        (
            project_id,
            actor,
            approval_id,
            identity,
            delivery,
            patches,
            evidence_id,
            verification,
        ),
    )


def _check_result(base, build, result):
    if not isinstance(build, trees.Build):
        raise ValueError("build")
    if not isinstance(result, Result):
        raise ValueError("result")
    if result.outcome != "success" or result.identity is None:
        raise ValueError("result")
    if type(result.identity) is not tuple or result.identity != build.identity:
        raise ValueError("result identity")
    if trees.check(build, build.identity, result.identity) is not True:
        raise ValueError("identity")
    if trees.reproduce(base, build) is not True:
        raise ValueError("base mismatch")


@dataclass(frozen=True)
class Revision:
    approval_id: str
    project_id: str
    actor: str
    destination: str
    identity: tuple
    delivery: tuple
    patches: tuple
    evidence_id: str
    verification_identity: tuple
    artifact_hash: str


class DeliveryStore:
    def __init__(self, path, project_id):
        self.path = pathlib.Path(path)
        self.project_id = project_id if protocol._id(project_id) else None

    def _check(self):
        if not self.project_id:
            raise ValueError("invalid project id")
        if not self.path.is_absolute():
            raise ValueError("path must be absolute")
        parent = self.path.parent
        if parent.is_symlink() or not parent.is_dir() or parent.stat().st_uid != os.geteuid():
            raise PermissionError("unsafe directory")
        if (parent.stat().st_mode & 0o077) != 0:
            raise PermissionError("directory not private")
        try:
            st = os.lstat(self.path)
        except FileNotFoundError:
            raise FileNotFoundError("database missing")
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or st.st_nlink != 1:
            raise PermissionError("unsafe database file")
        if (st.st_mode & 0o077) != 0:
            raise PermissionError("database not private")

    def initialize(self):
        if not self.project_id:
            raise ValueError("invalid project id")
        if not self.path.is_absolute():
            raise ValueError("path must be absolute")
        parent = self.path.parent
        if parent.is_symlink() or not parent.is_dir() or parent.stat().st_uid != os.geteuid():
            raise PermissionError("unsafe directory")
        if (parent.stat().st_mode & 0o077) != 0:
            raise PermissionError("directory not private")
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        uri = self.path.as_uri() + "?mode=rw"
        db = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            for stmt in SCHEMA:
                db.execute(stmt)
            db.execute("INSERT INTO meta (project) VALUES (?)", (self.project_id,))
            db.execute("PRAGMA user_version=%d" % VERSION)
            db.execute("COMMIT")
        except BaseException:
            with contextlib.suppress(sqlite3.Error):
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def _open(self):
        self._check()
        uri = self.path.as_uri() + "?mode=rw"
        return sqlite3.connect(uri, uri=True, isolation_level=None)

    @contextlib.contextmanager
    def _tx(self):
        db = self._open()
        with contextlib.closing(db):
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                _check_schema(db)
                project = db.execute("SELECT project FROM meta").fetchone()
                if project is None or project[0] != self.project_id:
                    raise ValueError("project mismatch")
                yield db
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise
            else:
                db.execute("COMMIT")

    def _read(self, db, approval_id, *, expected_actor=None, expected_identity=None):
        row = db.execute(
            "SELECT actor, destination, identity, evidence_id, verification, "
            "artifact_hash FROM artifacts WHERE approval_id=?",
            (approval_id,),
        ).fetchone()
        if row is None:
            return None
        actor, destination, ident_text, evidence_id, ver_text, artifact_hash = row
        if not all(type(x) is str for x in row):
            raise ValueError("artifact")
        identity = _dec_identity(ident_text)
        verification = _dec_identity(ver_text)
        if expected_actor is not None and actor != expected_actor:
            raise PermissionError("approval actor")
        if expected_identity is not None and identity != expected_identity:
            return None

        file_map = {}
        for path, content in db.execute(
            "SELECT path, content FROM files WHERE approval_id=?", (approval_id,)
        ):
            if type(path) is not str or type(content) is not bytes:
                raise ValueError("files")
            if path in file_map:
                raise ValueError("files")
            file_map[path] = content
        delivery = tuple(sorted(file_map.items()))

        patches = []
        seen_paths = set()
        for index, row in enumerate(db.execute(
            "SELECT * FROM patches WHERE approval_id=? ORDER BY seq",
            (approval_id,),
        )):
            if type(row) is not tuple:
                raise ValueError("patches")
            width = len(row)
            if width == 5:
                stored_approval, seq, path, old_sha, replacement = row
            else:
                stored_approval, seq, path, old_sha = row
                replacement = None
            if stored_approval != approval_id:
                raise ValueError("patches")
            if type(seq) is not int or seq != index:
                raise ValueError("patches")
            if type(path) is not str or type(old_sha) is not str:
                raise ValueError("patches")
            if path in seen_paths or path not in file_map:
                raise ValueError("patches")
            seen_paths.add(path)
            if width == 5:
                if type(replacement) is not bytes:
                    raise ValueError("patches")
            else:
                replacement = file_map[path]
            patches.append((path, old_sha, replacement))

        return Revision(
            approval_id=approval_id,
            project_id=self.project_id,
            actor=actor,
            destination=destination,
            identity=identity,
            delivery=delivery,
            patches=tuple(patches),
            evidence_id=evidence_id,
            verification_identity=verification,
            artifact_hash=artifact_hash,
        )

    def _verify(self, revision, base):
        if not _valid_id(revision.approval_id):
            raise ValueError("approval id")
        if not _valid_id(revision.project_id):
            raise ValueError("project")
        if not _valid_id(revision.actor):
            raise ValueError("actor")
        if not _valid_id(revision.destination):
            raise ValueError("destination")
        if not _valid_id(revision.evidence_id):
            raise ValueError("evidence")
        if type(revision.identity) is not tuple or len(revision.identity) != 10:
            raise ValueError("identity")
        if not all(type(x) is str for x in revision.identity):
            raise ValueError("identity")
        if not all(_valid_id(x) for x in revision.identity[:4]):
            raise ValueError("identity")
        if revision.destination != revision.identity[1]:
            raise ValueError("destination binding")
        if revision.verification_identity != revision.identity:
            raise ValueError("verification identity")

        base_map = _tree(base)
        delivery_map = _tree(revision.delivery)
        if trees._digest("base", base) != revision.identity[4]:
            raise ValueError("base mismatch")
        if trees._digest("delivery", revision.delivery) != revision.identity[9]:
            raise ValueError("delivery identity")

        if type(revision.patches) is not tuple:
            raise ValueError("patches")
        patch_paths = []
        for item in revision.patches:
            if type(item) is not tuple or len(item) != 3:
                raise ValueError("patch")
            path, old_sha, replacement = item
            if type(path) is not str or type(old_sha) is not str:
                raise ValueError("patch")
            if type(replacement) is not bytes:
                raise ValueError("patch")
            patch_paths.append(path)

        expected = _make_patches(base_map, delivery_map, frozenset(patch_paths))
        if expected != revision.patches:
            raise ValueError("patch integrity")
        writable = frozenset(patch_paths)
        if apply(base, revision.patches, writable=writable) != revision.delivery:
            raise ValueError("diff reconstruct")

        expected_hash = _artifact_hash(
            revision.project_id,
            revision.actor,
            revision.approval_id,
            revision.identity,
            revision.delivery,
            revision.patches,
            revision.evidence_id,
            revision.verification_identity,
        )
        if expected_hash != revision.artifact_hash:
            raise ValueError("artifact hash")

    def _matches(self, revision, actor, identity, delivery, patches, evidence_id, verification):
        return (
            revision.project_id == self.project_id
            and revision.actor == actor
            and revision.destination == identity[1]
            and revision.identity == identity
            and revision.delivery == delivery
            and revision.patches == patches
            and revision.evidence_id == evidence_id
            and revision.verification_identity == verification
        )

    def release(
        self,
        base,
        build,
        result,
        *,
        approval_id,
        evidence_id,
        guard,
        journal,
        event,
        expected,
        intent,
        receipt_id,
        records=None,
    ):
        if not _valid_id(approval_id) or not _valid_id(evidence_id):
            raise ValueError("identifier")
        if not _valid_id(receipt_id):
            raise ValueError("receipt id")
        if not (
            type(intent) is tuple
            and len(intent) == 2
            and all(_valid_id(x) for x in intent)
        ):
            raise ValueError("intent")
        if getattr(journal, "project_id", None) != self.project_id:
            raise ValueError("journal project")
        if getattr(journal, "path", None) == self.path:
            raise ValueError("separate database required")

        with guard as actor:
            if not _valid_id(actor):
                raise PermissionError("guard actor")
            if type(event) is not dict or event.get("actor") != actor:
                raise PermissionError("event actor")
            if event.get("payload_ref") != intent[1]:
                raise ValueError("event payload ref")
            _check_result(base, build, result)
            release_paths = build.paths
            if type(release_paths) is not frozenset:
                raise ValueError("paths")
            base_map = _tree(base)
            delivery_map = _tree(build.delivery)
            patches = _make_patches(base_map, delivery_map, release_paths)
            identity = tuple(build.identity)
            verification = tuple(result.identity)
            delivery = tuple(build.delivery)
            artifact_hash = _artifact_hash(
                self.project_id,
                actor,
                approval_id,
                identity,
                delivery,
                patches,
                evidence_id,
                verification,
            )

            with self._tx() as db:
                existing = self._read(db, approval_id)
            if existing is not None:
                self._verify(existing, base)
                if not self._matches(
                    existing, actor, identity, delivery, patches, evidence_id, verification
                ):
                    raise ValueError("approval conflict")

            release_digest = release_ref(
                self.project_id,
                actor,
                approval_id,
                identity,
                evidence_id,
                receipt_id,
                intent[1],
            )
            journal.append(
                event,
                expected=expected,
                records=records,
                intent=(intent[0], release_digest),
            )

            with self._tx() as db:
                row = db.execute(
                    "SELECT 1 FROM artifacts WHERE approval_id=?", (approval_id,)
                ).fetchone()
                if row is not None:
                    current = self._read(db, approval_id)
                    self._verify(current, base)
                    if not self._matches(
                        current, actor, identity, delivery, patches, evidence_id, verification
                    ):
                        raise ValueError("approval conflict")
                else:
                    db.execute(
                        "INSERT INTO artifacts "
                        "(approval_id, actor, destination, identity, evidence_id, "
                        "verification, artifact_hash) VALUES (?,?,?,?,?,?,?)",
                        (
                            approval_id,
                            actor,
                            identity[1],
                            _enc_identity(identity),
                            evidence_id,
                            _enc_identity(verification),
                            artifact_hash,
                        ),
                    )
                    for path, content in delivery:
                        db.execute(
                            "INSERT INTO files (approval_id, path, content) VALUES (?,?,?)",
                            (approval_id, path, content),
                        )
                    version = db.execute("PRAGMA user_version").fetchone()[0]
                    for seq, (path, old_sha, replacement) in enumerate(patches):
                        if version == 1:
                            db.execute(
                                "INSERT INTO patches "
                                "(approval_id, seq, path, old_sha, replacement) "
                                "VALUES (?,?,?,?,?)",
                                (approval_id, seq, path, old_sha, replacement),
                            )
                        elif version == 2:
                            db.execute(
                                "INSERT INTO patches "
                                "(approval_id, seq, path, old_sha) "
                                "VALUES (?,?,?,?)",
                                (approval_id, seq, path, old_sha),
                            )
                        else:
                            raise ValueError("unsupported schema version")

            journal.reconcile(intent[0], receipt_id)

            with self._tx() as db:
                revision = self._read(db, approval_id)
            if revision is None:
                raise ValueError("missing artifact")
            self._verify(revision, base)
            if not self._matches(
                revision, actor, identity, delivery, patches, evidence_id, verification
            ):
                raise ValueError("artifact mismatch")
            return revision

    def load(self, base, *, approval_id, identity, guard):
        if not _valid_id(approval_id):
            raise ValueError("approval id")
        if type(identity) is not tuple or len(identity) != 10:
            raise ValueError("identity")
        if not all(type(x) is str for x in identity):
            raise ValueError("identity")
        with guard as actor:
            if not _valid_id(actor):
                raise PermissionError("guard actor")
            with self._tx() as db:
                revision = self._read(db, approval_id, expected_actor=actor, expected_identity=identity)
            if revision is None:
                return None
            self._verify(revision, base)
            return revision

    def inspect_change(
        self, base, *, approval_id, identity, guard, index,
        offset=0, limit=128, expected_artifact_hash=None,
    ):
        if type(index) is not int or index < 0:
            raise ValueError("index")
        if type(offset) is not int or offset < 0:
            raise ValueError("offset")
        if type(limit) is not int or not 1 <= limit <= 256:
            raise ValueError("limit")
        if expected_artifact_hash is not None and type(expected_artifact_hash) is not str:
            raise ValueError("artifact hash")
        if (index > 0 or offset > 0) and expected_artifact_hash is None:
            raise ValueError("expected artifact hash")
        revision = self.load(base, approval_id=approval_id, identity=identity, guard=guard)
        if revision is None:
            return None
        if expected_artifact_hash is not None and revision.artifact_hash != expected_artifact_hash:
            raise ValueError("artifact hash mismatch")
        count = len(revision.patches)
        if index >= count:
            raise ValueError("index")
        path, _, after = revision.patches[index]
        if len(path) > 1024:
            raise ValueError("path")
        before = next((c for p, c in base if p == path), None)
        if before is None:
            raise ValueError("base path")
        bsize, asize = len(before), len(after)
        longest = max(bsize, asize)
        if offset >= longest:
            raise ValueError("offset")
        va = memoryview(after)
        n, first = min(bsize, asize), 0
        for block in (16384, 256, 16, 1):
            while first + block <= n and before.startswith(va[first:first + block], first):
                first += block
        rem, suffix = min(bsize - first, asize - first), 0
        for block in (16384, 256, 16, 1):
            while suffix + block <= rem and before.startswith(
                va[asize - suffix - block:asize - suffix], bsize - suffix - block
            ):
                suffix += block
        end = offset + limit
        return {
            "artifact_hash": revision.artifact_hash,
            "index": index,
            "count": count,
            "path": ascii(path),
            "before_size": bsize,
            "after_size": asize,
            "offset": offset,
            "before": repr(before[offset:end]),
            "after": repr(after[offset:end]),
            "next_offset": end if end < longest else None,
            "first_changed": first,
            "before_end": bsize - suffix,
            "after_end": asize - suffix,
        }

    def add_review(self, approval_id, review_ref, *, guard):
        if not _valid_id(approval_id) or not _valid_id(review_ref):
            raise ValueError("identifier")
        with guard as actor:
            if not _valid_id(actor):
                raise PermissionError("guard actor")
            with self._tx() as db:
                if db.execute(
                    "SELECT 1 FROM artifacts WHERE approval_id=?", (approval_id,)
                ).fetchone() is None:
                    raise ValueError("unknown approval")
                row = db.execute(
                    "SELECT actor FROM reviews WHERE approval_id=? AND ref=?",
                    (approval_id, review_ref),
                ).fetchone()
                if row is not None:
                    if row[0] == actor:
                        return False
                    raise ValueError("review conflict")
                db.execute(
                    "INSERT INTO reviews (approval_id, ref, actor) VALUES (?,?,?)",
                    (approval_id, review_ref, actor),
                )
                return True

    def reviews(self, approval_id, *, guard):
        if not _valid_id(approval_id):
            raise ValueError("approval id")
        with guard as actor:
            if not _valid_id(actor):
                raise PermissionError("guard actor")
            with self._tx() as db:
                if db.execute(
                    "SELECT 1 FROM artifacts WHERE approval_id=?", (approval_id,)
                ).fetchone() is None:
                    raise ValueError("unknown approval")
                rows = db.execute(
                    "SELECT ref FROM reviews WHERE approval_id=? ORDER BY ref",
                    (approval_id,),
                )
                result = tuple(row[0] for row in rows)
        return result


Store = DeliveryStore
Artifact = Revision
