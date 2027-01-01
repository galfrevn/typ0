"""Durable local SQLite lifecycle for learned versions, isolated by project."""
import contextlib
import hashlib
import json
import os
import re
import sqlite3
import stat
import time
from pathlib import Path

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_HEX = re.compile(r"[0-9a-f]{64}")
_EVIDENCE = ("positive", "near_negative", "contradiction", "lost_opportunity")


def _id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _hex(value):
    return type(value) is str and _HEX.fullmatch(value) is not None


def _uint(value):
    return type(value) is int and 0 <= value < 2**53


def _digest(value):
    raw = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


class Versions:
    """Private project store for freeze, shadow evidence, decision and activation."""

    def __init__(self, path, project_id, authorize):
        self.path = Path(path)
        self.project_id = project_id
        self.authorize = authorize

    @staticmethod
    def _need(ok):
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
                not stat.S_ISLNK(st.st_mode)
                and stat.S_ISDIR(st.st_mode)
                and st.st_uid == os.geteuid()
                and not (st.st_mode & 0o077)
            )
            if os.path.lexists(str(p)):
                fst = os.lstat(str(p))
                self._need(
                    not stat.S_ISLNK(fst.st_mode)
                    and stat.S_ISREG(fst.st_mode)
                    and fst.st_uid == os.geteuid()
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
    def _tx(self):
        con = self._connect()
        try:
            con.execute("BEGIN IMMEDIATE")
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
        self._need(ok is True)
        return self._future(exp)

    def _future(self, value, now=None):
        if now is None:
            now = int(time.time())
        self._need(_uint(value) and value > now)
        return now

    def initialize(self, actor, exp):
        """Create the private project database after host authorization."""
        self._validate(False)
        now = int(time.time())
        self._future(exp, now)
        self._need(_id(actor))
        self._auth("administer", self.project_id, actor, exp)
        fd = os.open(
            str(self.path), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600
        )
        os.close(fd)
        con = self._connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            sqls = (
                "CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT NOT NULL)",
                "CREATE TABLE versions(version_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, digest TEXT NOT NULL, schema_ref TEXT NOT NULL, author TEXT NOT NULL, policy_ref TEXT NOT NULL, epoch INTEGER NOT NULL, cutoff INTEGER NOT NULL, expires INTEGER NOT NULL, created_at INTEGER NOT NULL, state TEXT NOT NULL, state_epoch INTEGER NOT NULL, decision_id TEXT)",
                "CREATE TABLE evidence(sample_id TEXT PRIMARY KEY, version_id TEXT NOT NULL, version_epoch INTEGER NOT NULL, kind TEXT NOT NULL, ticket_id TEXT NOT NULL, observed_at INTEGER NOT NULL, host_verified INTEGER NOT NULL, natural INTEGER NOT NULL, simulated INTEGER NOT NULL, tuning INTEGER NOT NULL, digest TEXT NOT NULL)",
                "CREATE TABLE decisions(decision_id TEXT PRIMARY KEY, version_id TEXT NOT NULL, version_epoch INTEGER NOT NULL, reviewer TEXT NOT NULL, grantee TEXT NOT NULL, purpose TEXT NOT NULL, expires_at INTEGER NOT NULL, evidence_digest TEXT NOT NULL, generation INTEGER NOT NULL, control_ref TEXT, control_cost INTEGER, predecessor_ref TEXT, predecessor_cost INTEGER, candidate_cost INTEGER, preserved INTEGER NOT NULL, digest TEXT NOT NULL)",
                "CREATE TABLE active(project_id TEXT PRIMARY KEY, version_id TEXT NOT NULL, generation INTEGER NOT NULL)",
                "CREATE TABLE history(seq INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL, version_id TEXT NOT NULL, generation INTEGER NOT NULL, activated_at INTEGER NOT NULL)",
                "CREATE TABLE tickets(ticket_id TEXT PRIMARY KEY, version_id TEXT NOT NULL, generation INTEGER NOT NULL, actor TEXT NOT NULL, expires_at INTEGER NOT NULL, state TEXT NOT NULL)",
                "CREATE INDEX evidence_version ON evidence(version_id)",
                "CREATE INDEX evidence_ticket ON evidence(version_id, ticket_id)",
                "CREATE INDEX decisions_version ON decisions(version_id)",
                "CREATE INDEX tickets_version ON tickets(version_id)",
            )
            for sql in sqls:
                con.execute(sql)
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

    def _version(self, con, vid):
        self._need(_id(vid))
        row = con.execute(
            "SELECT version_id,project_id,digest,schema_ref,author,"
            "policy_ref,epoch,cutoff,expires,created_at,state,state_epoch,"
            "decision_id FROM versions WHERE version_id=? AND project_id=?",
            (vid, self.project_id),
        ).fetchone()
        self._need(row is not None)
        return row

    def _active(self, con):
        return con.execute(
            "SELECT version_id, generation FROM active WHERE project_id=?",
            (self.project_id,),
        ).fetchone()

    def _last_generation(self, con):
        row = con.execute(
            "SELECT COALESCE(MAX(generation),0) FROM history "
            "WHERE project_id=?",
            (self.project_id,),
        ).fetchone()
        return row[0]

    def _evidence_root(self, con, vid):
        rows = con.execute(
            "SELECT sample_id,version_epoch,kind,ticket_id,observed_at,"
            "host_verified,natural,simulated,tuning,digest FROM evidence "
            "WHERE version_id=? ORDER BY sample_id",
            (vid,),
        ).fetchall()
        return _digest(rows)

    def _decision(self, con, did):
        self._need(_id(did))
        row = con.execute(
            "SELECT decision_id,version_id,version_epoch,reviewer,grantee,"
            "purpose,expires_at,evidence_digest,generation,control_ref,"
            "control_cost,predecessor_ref,predecessor_cost,candidate_cost,"
            "preserved,digest FROM decisions WHERE decision_id=?",
            (did,),
        ).fetchone()
        self._need(row is not None)
        return row

    def _ddig(self, decision_id, version_id, version_digest, version_epoch,
              reviewer, grantee, purpose, expires_at, root, generation,
              control_ref, control_cost, predecessor_ref, predecessor_cost,
              candidate_cost, preserved):
        return _digest((
            "decision", self.project_id, decision_id, version_id,
            version_digest, version_epoch, reviewer, grantee, purpose,
            expires_at, root, generation, control_ref, control_cost,
            predecessor_ref, predecessor_cost, candidate_cost, preserved,
        ))

    def _control_digest(self, decision_id, version_id, version_digest,
                        version_epoch, reviewer, control_ref, control_cost,
                        candidate_cost, expires_at):
        return _digest((
            "control", self.project_id, decision_id, version_id,
            version_digest, version_epoch, reviewer, control_ref,
            control_cost, candidate_cost, expires_at,
        ))

    def _valid_decision(self, con, dec, ver):
        return (
            dec[1] == ver[0]
            and dec[2] == ver[6]
            and self._ddig(
                dec[0], dec[1], ver[2], dec[2], dec[3], dec[4], dec[5],
                dec[6], dec[7], dec[8], dec[9], dec[10], dec[11], dec[12],
                dec[13], dec[14],
            ) == dec[15]
        )

    def _qualified(self, con, vid):
        rows = con.execute(
            "SELECT kind, COUNT(DISTINCT ticket_id) FROM evidence "
            "WHERE version_id=? AND host_verified=1 AND natural=1 "
            "AND simulated=0 AND tuning=0 AND kind IN "
            "('positive','near_negative','contradiction') "
            "GROUP BY kind",
            (vid,),
        ).fetchall()
        counts = {row[0]: row[1] for row in rows}
        return (
            counts.get("positive", 0) >= 5
            and counts.get("near_negative", 0) >= 10
            and counts.get("contradiction", 0) == 0
        )

    def _live_proposal(self, con, vid, generation, now, actor=None, host=False):
        ver = self._version(con, vid)
        self._need(ver[10] == "active" and ver[8] > now)
        act = self._active(con)
        self._need(act is not None and act[0] == vid and act[1] == generation)
        self._need(ver[12] is not None)
        dec = self._decision(con, ver[12])
        self._need(
            dec[1] == vid and dec[2] == ver[6] and dec[5] == "propose"
            and dec[6] > now and dec[14] == 1 and dec[3] != ver[4]
            and self._valid_decision(con, dec, ver)
        )
        self._need(dec[7] == self._evidence_root(con, vid))
        self._need(self._qualified(con, vid))
        if actor is not None:
            self._need(dec[4] == actor)
        if host:
            self._auth("decision", dec[15], dec[3], dec[6])
        return dec, ver

    def _invalidate(self, con, vid):
        con.execute(
            "UPDATE tickets SET state='invalid' WHERE version_id=? "
            "AND state='open'",
            (vid,),
        )

    def _drop(self, con, vid):
        con.execute(
            "DELETE FROM active WHERE project_id=? AND version_id=?",
            (self.project_id, vid),
        )

    def _suspend(self, con, vid):
        con.execute(
            "UPDATE versions SET state='suspended', "
            "state_epoch=state_epoch+1 WHERE version_id=? AND project_id=?",
            (vid, self.project_id),
        )
        self._invalidate(con, vid)
        self._drop(con, vid)

    def _activate(self, con, vid, did, base, now):
        act = self._active(con)
        if act is not None:
            old = act[0]
            con.execute(
                "UPDATE versions SET state='inactive', "
                "state_epoch=state_epoch+1 WHERE version_id=? "
                "AND project_id=?",
                (old, self.project_id),
            )
            self._invalidate(con, old)
            base = act[1]
        con.execute(
            "UPDATE versions SET state='active', state_epoch=state_epoch+1, "
            "decision_id=? WHERE version_id=? AND project_id=?",
            (did, vid, self.project_id),
        )
        generation = self._last_generation(con) + 1
        con.execute(
            "INSERT OR REPLACE INTO active(project_id,version_id,generation) "
            "VALUES(?,?,?)",
            (self.project_id, vid, generation),
        )
        con.execute(
            "INSERT INTO history(project_id,version_id,generation,activated_at) "
            "VALUES(?,?,?,?)",
            (self.project_id, vid, generation, now),
        )
        return generation

    def freeze(self, version_id, digest, schema_ref, author, policy_ref, epoch,
               cutoff, expires, actor, exp):
        """Freeze immutable version identity, policy epoch, cutoff and expiry."""
        self._need(
            _id(version_id) and _hex(digest) and _id(schema_ref)
            and _id(author) and _id(policy_ref) and _uint(epoch) and epoch >= 1
            and _uint(cutoff) and _uint(expires) and _id(actor)
        )
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            self._need(expires > now and cutoff <= now and cutoff < expires)
            exact = _digest((
                "freeze", self.project_id, version_id, digest, schema_ref,
                author, policy_ref, epoch, cutoff, expires,
            ))
            now = self._auth("freeze", exact, actor, exp)
            self._future(expires, now)
            old = con.execute(
                "SELECT project_id,digest,schema_ref,author,policy_ref,epoch,"
                "cutoff,expires FROM versions WHERE version_id=?",
                (version_id,),
            ).fetchone()
            if old is not None:
                self._need(old == (
                    self.project_id, digest, schema_ref, author, policy_ref,
                    epoch, cutoff, expires,
                ))
                return True
            con.execute(
                "INSERT INTO versions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (version_id, self.project_id, digest, schema_ref, author,
                 policy_ref, epoch, cutoff, expires, now, "shadow", 1, None),
            )
        return True

    def observe(self, version_id, sample_id, kind, ticket_id, observed_at,
                natural, simulated, tuning, actor, exp):
        """Record one host verified natural observation after freeze."""
        self._need(
            _id(version_id) and _id(sample_id) and _id(ticket_id)
            and _id(actor) and kind in _EVIDENCE
            and natural is True and simulated is False and tuning is False
            and _uint(observed_at)
        )
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            ver = self._version(con, version_id)
            self._need(
                ver[8] > now
                and ver[10] not in ("revoked", "suspended")
                and observed_at > ver[7]
                and observed_at > ver[9]
                and observed_at <= now
            )
            duties = (
                "source_independence",
                "preservation",
                "metric_capture",
                "cutoffs",
            )
            duty_digest = _digest((
                "shadow_duty", self.project_id, version_id, ver[2], ver[6],
                sample_id, kind, ticket_id, observed_at, actor,
            ))
            for duty in duties:
                self._auth(
                    "shadow_" + duty, duty_digest, actor, exp,
                )
            attested = _digest((
                "shadow_attestation", duty_digest, duties,
            ))
            d = _digest((
                "evidence", self.project_id, version_id, ver[2], ver[6],
                sample_id, kind, ticket_id, observed_at, True, False, False,
                attested,
            ))
            now = self._auth("shadow_" + kind, d, actor, exp)
            self._future(ver[8], now)
            old = con.execute(
                "SELECT version_id,version_epoch,kind,ticket_id,observed_at,"
                "host_verified,natural,simulated,tuning,digest FROM evidence "
                "WHERE sample_id=?",
                (sample_id,),
            ).fetchone()
            if old is not None:
                self._need(old == (
                    version_id, ver[6], kind, ticket_id, observed_at,
                    1, 1, 0, 0, d,
                ))
                if kind == "contradiction" and ver[10] != "suspended":
                    self._suspend(con, version_id)
                return True
            self._need(con.execute(
                "SELECT 1 FROM evidence WHERE version_id=? AND ticket_id=?",
                (version_id, ticket_id),
            ).fetchone() is None)
            con.execute(
                "INSERT INTO evidence VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (sample_id, version_id, ver[6], kind, ticket_id, observed_at,
                 1, 1, 0, 0, d),
            )
            if kind == "contradiction":
                self._suspend(con, version_id)
            elif ver[10] == "shadow" and self._qualified(con, version_id):
                con.execute(
                    "UPDATE versions SET state='eligible', "
                    "state_epoch=state_epoch+1 WHERE version_id=? "
                    "AND project_id=? AND state='shadow'",
                    (version_id, self.project_id),
                )
        return True

    def decide(self, decision_id, version_id, reviewer, grantee, purpose,
               expires_at, actor, exp, *, control_ref=None, predecessor_ref=None,
               candidate_cost=None, control_cost=None, predecessor_cost=None,
               preserved=None):
        """Record a host trusted decision for propose or execute_copy."""
        self._need(
            _id(decision_id) and _id(version_id) and _id(reviewer)
            and _id(grantee) and _id(actor)
            and purpose in ("propose", "execute_copy")
        )
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            self._future(expires_at, now)
            ver = self._version(con, version_id)
            self._need(ver[8] > now and ver[10] not in (
                "revoked", "suspended", "paused",
            ))
            self._need(reviewer != grantee)
            act = self._active(con)
            if purpose == "propose":
                self._need(
                    ver[10] == "eligible" and reviewer != ver[4]
                    and preserved is True and _id(control_ref)
                    and _id(predecessor_ref)
                    and _uint(candidate_cost) and _uint(control_cost)
                    and _uint(predecessor_cost)
                    and control_ref != version_id
                    and candidate_cost < control_cost
                )
                if act is None:
                    self._need(
                        predecessor_ref == "none" and predecessor_cost == 0
                    )
                    generation = self._last_generation(con)
                else:
                    self._need(
                        predecessor_ref == act[0]
                        and predecessor_ref != version_id
                        and candidate_cost < predecessor_cost
                    )
                    generation = act[1]
                self._need(self._qualified(con, version_id))
                pres = 1
                control_d = self._control_digest(
                    decision_id, version_id, ver[2], ver[6], reviewer,
                    control_ref, control_cost, candidate_cost, expires_at,
                )
                self._auth("control", control_d, reviewer, expires_at)
                preserve_d = _digest((
                    "preserve", self.project_id, decision_id, version_id,
                    ver[2], ver[6], reviewer, grantee, preserved,
                ))
                self._auth("preserve", preserve_d, reviewer, expires_at)
                cost_d = _digest((
                    "cost", self.project_id, decision_id, version_id, ver[2],
                    ver[6], reviewer, actor, control_ref, control_cost,
                    predecessor_ref, predecessor_cost, candidate_cost,
                    expires_at,
                ))
                self._auth("cost", cost_d, actor, exp)
                opportunity_d = _digest((
                    "opportunity", self.project_id, decision_id, version_id,
                    ver[2], ver[6], reviewer, actor, preserved, expires_at,
                ))
                self._auth("opportunity", opportunity_d, actor, exp)
            else:
                self._need(
                    self._qualified(con, version_id)
                    and reviewer != ver[4]
                )
                self._need(act is not None and act[0] == version_id)
                generation = act[1]
                live_dec, _ = self._live_proposal(
                    con, version_id, generation, now, host=True
                )
                self._need(live_dec[4] == grantee)
                control_ref = None
                control_cost = None
                predecessor_ref = None
                predecessor_cost = None
                candidate_cost = None
                pres = 0
            root = self._evidence_root(con, version_id)
            d = self._ddig(
                decision_id, version_id, ver[2], ver[6], reviewer, grantee,
                purpose, expires_at, root, generation, control_ref,
                control_cost, predecessor_ref, predecessor_cost,
                candidate_cost, pres,
            )
            self._auth("decision", d, reviewer, expires_at)
            now = self._auth("decide_" + purpose, decision_id, actor, exp)
            if purpose == "propose":
                self._future(min(expires_at, ver[8]), now)
            else:
                self._future(min(expires_at, ver[8], live_dec[6]), now)
            old = con.execute(
                "SELECT decision_id,version_id,version_epoch,reviewer,grantee,"
                "purpose,expires_at,evidence_digest,generation,control_ref,"
                "control_cost,predecessor_ref,predecessor_cost,"
                "candidate_cost,preserved,digest FROM decisions "
                "WHERE decision_id=?",
                (decision_id,),
            ).fetchone()
            row = (
                decision_id, version_id, ver[6], reviewer, grantee, purpose,
                expires_at, root, generation, control_ref, control_cost,
                predecessor_ref, predecessor_cost, candidate_cost, pres, d,
            )
            if old is not None:
                self._need(old == row)
                return True
            con.execute(
                "INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                row,
            )
        return True

    def promote(self, version_id, decision_id, actor, exp):
        """Promote a version and atomically switch the project active pointer."""
        self._need(_id(version_id) and _id(decision_id) and _id(actor))
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            ver = self._version(con, version_id)
            self._need(ver[10] == "eligible" and ver[8] > now)
            dec = self._decision(con, decision_id)
            self._need(
                dec[1] == version_id and dec[2] == ver[6]
                and dec[5] == "propose" and dec[4] == actor
                and dec[6] > now and dec[14] == 1
                and dec[3] != ver[4]
                and self._valid_decision(con, dec, ver)
                and _id(dec[9]) and _uint(dec[10])
                and _uint(dec[12]) and _uint(dec[13])
                and dec[13] < dec[10]
            )
            root = self._evidence_root(con, version_id)
            self._need(
                dec[7] == root and self._qualified(con, version_id)
            )
            control_d = self._control_digest(
                dec[0], dec[1], ver[2], dec[2], dec[3], dec[9], dec[10],
                dec[13], dec[6],
            )
            self._auth("control", control_d, dec[3], dec[6])
            self._auth("decision", dec[15], dec[3], dec[6])
            act = self._active(con)
            expected = (
                act[1] if act is not None else self._last_generation(con)
            )
            self._need(dec[8] == expected)
            if dec[11] == "none":
                self._need(act is None and dec[12] == 0)
            else:
                self._need(
                    act is not None and dec[11] == act[0]
                    and dec[11] != version_id
                    and _uint(dec[12]) and dec[13] < dec[12]
                )
            exact = _digest((
                "promote", self.project_id, version_id, ver[2], ver[6],
                dec[15], root, expected,
            ))
            now = self._auth("promote", exact, actor, exp)
            self._future(min(ver[8], dec[6]), now)
            return self._activate(
                con, version_id, decision_id, expected, now
            )

    def rollback(self, target_version_id, expected_generation, actor, exp, *,
                 expected_active=None):
        """Rollback to a still live previously active version atomically."""
        self._need(
            _id(target_version_id) and _uint(expected_generation)
            and expected_generation >= 1 and _id(actor)
        )
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            act = self._active(con)
            self._need(act is not None and act[1] == expected_generation)
            if expected_active is not None:
                self._need(act[0] == expected_active)
            live_dec, live_ver = self._live_proposal(
                con, act[0], act[1], now, host=True
            )
            target = self._version(con, target_version_id)
            self._need(
                target[10] == "inactive" and target[8] > now
                and target[12] is not None
                and target_version_id != act[0]
            )
            self._need(con.execute(
                "SELECT 1 FROM history WHERE project_id=? AND version_id=?",
                (self.project_id, target_version_id),
            ).fetchone() is not None)
            dec = self._decision(con, target[12])
            self._need(
                dec[1] == target_version_id and dec[2] == target[6]
                and dec[5] == "propose" and dec[6] > now
                and dec[14] == 1 and dec[3] != target[4]
                and self._valid_decision(con, dec, target)
                and _id(dec[9]) and _uint(dec[10])
                and _uint(dec[12]) and _uint(dec[13])
                and dec[13] < dec[10]
            )
            root = self._evidence_root(con, target_version_id)
            self._need(
                dec[7] == root and self._qualified(con, target_version_id)
            )
            control_d = self._control_digest(
                dec[0], dec[1], target[2], dec[2], dec[3], dec[9], dec[10],
                dec[13], dec[6],
            )
            self._auth("control", control_d, dec[3], dec[6])
            self._auth("decision", dec[15], dec[3], dec[6])
            exact = _digest((
                "rollback", self.project_id, target_version_id, target[2],
                target[6], dec[15], root, expected_generation,
            ))
            now = self._auth("rollback", exact, actor, exp)
            self._future(min(live_ver[8], live_dec[6], target[8], dec[6]), now)
            return self._activate(
                con, target_version_id, target[12],
                expected_generation, now,
            )

    def execute_copy(self, version_id, decision_id, actor, exp):
        """Authorize execution in a copy through a separate live checked decision."""
        self._need(_id(version_id) and _id(decision_id) and _id(actor))
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            ver = self._version(con, version_id)
            self._need(
                ver[8] > now and ver[10] not in (
                    "revoked", "suspended", "paused",
                )
            )
            dec = self._decision(con, decision_id)
            self._need(
                dec[1] == version_id and dec[2] == ver[6]
                and dec[5] == "execute_copy" and dec[4] == actor
                and dec[6] > now and self._valid_decision(con, dec, ver)
            )
            root = self._evidence_root(con, version_id)
            self._need(
                dec[7] == root and self._qualified(con, version_id)
            )
            act = self._active(con)
            self._need(act is not None and act[0] == version_id)
            generation = act[1]
            self._need(dec[8] == generation)
            live_dec, _ = self._live_proposal(
                con, version_id, generation, now, actor=actor, host=True
            )
            self._auth("decision", dec[15], dec[3], dec[6])
            exact = _digest((
                "execute_copy", self.project_id, version_id, ver[2], ver[6],
                dec[15], root, generation,
            ))
            now = self._auth("execute_copy", exact, actor, exp)
            self._future(min(ver[8], dec[6], live_dec[6]), now)
            return generation

    def pause(self, version_id, actor, exp):
        """Pause a version, invalidate in-flight tickets and remove active pointer."""
        self._need(_id(version_id) and _id(actor))
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            ver = self._version(con, version_id)
            self._need(ver[10] not in ("revoked", "suspended"))
            exact = _digest((
                "pause", self.project_id, version_id, ver[2], ver[6],
                ver[10], ver[11], actor,
            ))
            self._auth("pause", exact, actor, exp)
            if ver[10] != "paused":
                con.execute(
                    "UPDATE versions SET state='paused', "
                    "state_epoch=state_epoch+1 WHERE version_id=? "
                    "AND project_id=?",
                    (version_id, self.project_id),
                )
            self._invalidate(con, version_id)
            self._drop(con, version_id)
        return True

    def revoke(self, version_id, actor, exp):
        """Permanently revoke a version and invalidate all its in-flight tickets."""
        self._need(_id(version_id) and _id(actor))
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            ver = self._version(con, version_id)
            exact = _digest((
                "revoke", self.project_id, version_id, ver[2], ver[6],
                ver[10], ver[11], actor,
            ))
            self._auth("revoke", exact, actor, exp)
            con.execute(
                "UPDATE versions SET state='revoked', "
                "state_epoch=state_epoch+1 WHERE version_id=? "
                "AND project_id=?",
                (version_id, self.project_id),
            )
            self._invalidate(con, version_id)
            self._drop(con, version_id)
        return True

    def suspend(self, version_id, actor, exp, *, expected_generation=None):
        """Suspend the currently active version with optional generation binding."""
        self._need(_id(version_id) and _id(actor))
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            ver = self._version(con, version_id)
            self._need(ver[10] not in ("suspended", "revoked"))
            act = self._active(con)
            self._need(act is not None and act[0] == version_id)
            if expected_generation is not None:
                self._need(
                    _uint(expected_generation)
                    and expected_generation >= 1
                    and act[1] == expected_generation
                )
            exact = _digest((
                "suspend", self.project_id, version_id, ver[2], ver[6],
                ver[10], ver[11], act[1], actor,
            ))
            self._auth("suspend", exact, actor, exp)
            self._suspend(con, version_id)
        return True

    def start_ticket(self, ticket_id, version_id, actor, expires_at, exp):
        """Start a generation ticket for the live active grantee."""
        self._need(
            _id(ticket_id) and _id(version_id) and _id(actor)
            and _uint(expires_at)
        )
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            self._future(expires_at, now)
            act = self._active(con)
            self._need(act is not None and act[0] == version_id)
            live_dec, ver = self._live_proposal(
                con, version_id, act[1], now, actor=actor, host=True
            )
            self._need(con.execute(
                "SELECT 1 FROM tickets WHERE ticket_id=?", (ticket_id,)
            ).fetchone() is None)
            d = _digest((
                "start", self.project_id, ticket_id, version_id, ver[2],
                ver[6], act[1], actor, expires_at, live_dec[15],
            ))
            now = self._auth("start", d, actor, exp)
            self._future(min(expires_at, ver[8], live_dec[6]), now)
            con.execute(
                "INSERT INTO tickets VALUES(?,?,?,?,?,?)",
                (ticket_id, version_id, act[1], actor, expires_at, "open"),
            )
            return act[1]

    def _ticket(self, con, ticket_id, actor, now):
        self._need(_id(ticket_id) and _id(actor))
        row = con.execute(
            "SELECT t.version_id,t.generation,t.actor,t.expires_at,t.state "
            "FROM tickets t JOIN versions v ON v.version_id=t.version_id "
            "WHERE t.ticket_id=? AND v.project_id=?",
            (ticket_id, self.project_id),
        ).fetchone()
        self._need(
            row is not None and row[2] == actor and row[4] == "open"
            and row[3] > now
        )
        dec, ver = self._live_proposal(
            con, row[0], row[1], now, actor=actor, host=True
        )
        return row, dec, ver

    def resume_ticket(self, ticket_id, actor, exp):
        """Verify a generation ticket on resume against live authority and active."""
        self._need(_id(ticket_id) and _id(actor))
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            row, dec, ver = self._ticket(con, ticket_id, actor, now)
            d = _digest((
                "resume", self.project_id, ticket_id, row[0], ver[2],
                ver[6], row[1], actor, dec[15],
            ))
            now = self._auth("resume", d, actor, exp)
            self._future(min(row[3], ver[8], dec[6]), now)
            return row[1]

    def apply_ticket(self, ticket_id, actor, exp):
        """Verify and consume a generation ticket against live authority and active."""
        self._need(_id(ticket_id) and _id(actor))
        with self._tx() as con:
            now = int(time.time())
            self._future(exp, now)
            row, dec, ver = self._ticket(con, ticket_id, actor, now)
            d = _digest((
                "apply", self.project_id, ticket_id, row[0], ver[2],
                ver[6], row[1], actor, dec[15],
            ))
            now = self._auth("apply", d, actor, exp)
            self._future(min(row[3], ver[8], dec[6]), now)
            con.execute(
                "UPDATE tickets SET state='applied' WHERE ticket_id=? "
                "AND state='open'",
                (ticket_id,),
            )
            return row[1]

    def contradict(self, version_id, sample_id, ticket_id, observed_at,
                   natural, simulated, tuning, actor, exp):
        """Record an explicit host verified contradiction, suspending even first."""
        return self.observe(
            version_id, sample_id, "contradiction", ticket_id, observed_at,
            natural, simulated, tuning, actor, exp,
        )
