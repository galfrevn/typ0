"""Local terminal commands for supplied Versions and Capture.

Host interface
--------------
Memory(versions, capture, actor, authorize, resolve)
  versions: supplied Versions instance for the same project.
  capture: supplied Capture instance for the same project.
  actor: trusted allowed id string.
  authorize(action, project, actor, reference, digest) -> True exactly.
  resolve(kind, reference) -> trusted immutable evidence.

authorize actions and bindings:
  memory_status: reference "status", digest of ("status", active_id,
    generation, state) or ("status", None).
  memory_list: reference "list" or after, digest of ("list", total, displayed
    (version_id, state) pairs) or ("list_after", after, has_more, displayed pairs).
  memory_remember: reference EFFECT, digest of effect kind, fact_id,
    withdrawn and sample.
  memory_forget: reference FACT, digest of ("forget", project, actor, FACT).
  memory_shadow, memory_revoke, memory_pause: reference VERSION, digest of
    the exact version mapping.
  memory_promote: reference DECISION, digest of the exact proposal mapping.
  memory_copy: reference DECISION, digest of the exact copy mapping.
  memory_observe binds REF to the digest of ("observe", observation, version).
  memory_rollback: reference VERSION, digest of the exact generation mapping.
Canonical digest is SHA-256 over sorted compact ASCII JSON.

resolve kinds:
  The "observe" resolver kind returns immutable host evidence.
  "effect": tools.factory.product.Effect, the consented capture effect.
  "version": mapping with version_id, digest, schema_ref, author,
    policy_ref, epoch, cutoff, expires.
  "proposal": mapping with decision_id, version_id, version_digest,
    decision_digest, reviewer, grantee, expires_at, control_ref,
    predecessor_ref, candidate_cost, control_cost, predecessor_cost,
    preserved (True). It is an independently attested propose proposal.
  "copy": mapping with decision_id, version_id, version_digest,
    decision_digest, reviewer, grantee, expires_at. It is a separate
    execute_copy approval.
  "generation": reference is the target version id. Mapping with version_id,
    generation, version_digest, decision_digest. generation is the expected
    current active generation for rollback. Digests bind the target version
    and its stored propose decision.

Commands: list [CURSOR], status, remember EFFECT, forget FACT, shadow VERSION, observe REF,
promote DECISION, copy DECISION, revoke VERSION, pause VERSION,
rollback VERSION GENERATION. copy only authorizes a separate private copy.
"""

import hashlib
import json
import re
import time
from collections.abc import Mapping

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_HEX = re.compile(r"[0-9a-f]{64}")
_GEN = re.compile(r"[1-9][0-9]*")
_STATES = {
    "shadow",
    "eligible",
    "active",
    "inactive",
    "suspended",
    "paused",
    "revoked",
}
_LIMIT = 8
_TTL = 60
_VCOLS = (
    "version_id,project_id,digest,schema_ref,author,policy_ref,epoch,"
    "cutoff,expires,created_at,state,state_epoch,decision_id"
)
_DCOLS = (
    "decision_id,version_id,version_epoch,reviewer,grantee,purpose,"
    "expires_at,evidence_digest,generation,control_ref,control_cost,"
    "predecessor_ref,predecessor_cost,candidate_cost,preserved,digest"
)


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


def _canon(value):
    if value is None or type(value) in (str, int, bool, float):
        return value
    if type(value) in (list, tuple):
        return [_canon(item) for item in value]
    if type(value) in (set, frozenset):
        return sorted(_canon(item) for item in value)
    raise PermissionError("denied")


def _effect_digest(effect):
    return _digest({
        "kind": _canon(effect.kind),
        "fact_id": _canon(effect.fact_id),
        "withdrawn": _canon(effect.withdrawn),
        "sample": _canon(effect.sample),
    })


def _parse_generation(text):
    if type(text) is not str or _GEN.fullmatch(text) is None:
        raise PermissionError("denied")
    value = int(text)
    if not _uint(value) or value < 1:
        raise PermissionError("denied")
    return value


def _observation(e):
    import base64
    from tools.learning.commands import _valid_token, _valid_desc

    keys = {
        "version_id",
        "before",
        "after",
        "protected_before",
        "protected_after",
        "name",
        "category",
        "description",
        "visibility",
        "position",
    }
    if not isinstance(e, Mapping) or set(e.keys()) != keys or not _id(e["version_id"]):
        raise ValueError
    if not _hex(e["protected_before"]) or not _hex(e["protected_after"]):
        raise ValueError
    if not _valid_token(e["name"]) or not _valid_desc(e["description"]):
        raise ValueError
    if type(e["category"]) is not str or e["category"] not in ("basic", "advanced"):
        raise ValueError
    if type(e["visibility"]) is not str or e["visibility"] not in ("public", "internal"):
        raise ValueError
    if type(e["position"]) is not int or not 0 <= e["position"] <= 255:
        raise ValueError

    def decode(value):
        if type(value) is not str or not 4 <= len(value) <= 87384 or len(value) % 4:
            raise ValueError
        try:
            raw = base64.b64decode(value, validate=True)
        except Exception:
            raise ValueError from None
        if not 1 <= len(raw) <= 65536 or base64.b64encode(raw).decode("ascii") != value:
            raise ValueError
        return raw

    return decode(e["before"]), decode(e["after"])


def _preview(e):
    from tools.learning.commands import register
    from tools.factory.scenarios import check

    before, after = _observation(e)
    fields = (e["name"], e["category"], e["description"], e["visibility"], e["position"])
    if e["protected_before"] != e["protected_after"]:
        raise PermissionError("denied")
    result = register(before, *fields)
    if type(result) is not tuple or len(result) != 2:
        raise PermissionError("denied")
    status, value = result
    if status == "abstain" and value is None:
        return "Shadow abstained. No edits."
    if status == "unchanged" and value is None:
        return "Shadow unchanged. No edits." if before == after else "Shadow mismatch. No edits."
    if status != "proposed" or type(value) is not bytes:
        raise PermissionError("denied")
    if value != after:
        return "Shadow mismatch. No edits."
    if check(
        before,
        after,
        *fields,
        protected_before=bytes.fromhex(e["protected_before"]),
        protected_after=bytes.fromhex(e["protected_after"]),
    ) is not True:
        return "Shadow mismatch. No edits."
    if register(value, *fields) != ("unchanged", None):
        return "Shadow mismatch. No edits."
    return "Shadow match. No edits."


class Memory:
    def __init__(self, versions, capture, actor, authorize, resolve):
        self.versions = versions
        self.capture = capture
        self.actor = actor
        self.authorize = authorize
        self.resolve = resolve

    @staticmethod
    def _need(ok):
        if not ok:
            raise PermissionError("denied")

    def _base(self):
        self._need(_id(self.actor))
        self._need(callable(self.authorize) and callable(self.resolve))
        self._need(self.versions is not None and self.capture is not None)
        project = getattr(self.versions, "project_id", None)
        self._need(_id(project))
        self._need(getattr(self.capture, "project_id", None) == project)
        for name in (
            "_tx",
            "freeze",
            "decide",
            "promote",
            "execute_copy",
            "rollback",
            "pause",
            "revoke",
        ):
            self._need(callable(getattr(self.versions, name, None)))
        for name in ("remember", "withdraw"):
            self._need(callable(getattr(self.capture, name, None)))

    def _resolve(self, kind, reference):
        try:
            return self.resolve(kind, reference)
        except Exception:
            raise PermissionError("denied")

    def _auth(self, action, reference, digest):
        try:
            ok = self.authorize(
                action,
                self.versions.project_id,
                self.actor,
                reference,
                digest,
            )
        except Exception:
            raise PermissionError("denied")
        self._need(ok is True)

    def _exp(self):
        return int(time.time()) + _TTL

    def _fields(self, kind, reference, keys):
        value = self._resolve(kind, reference)
        self._need(isinstance(value, Mapping))
        out = {}
        for key in keys:
            try:
                out[key] = value[key]
            except Exception:
                raise PermissionError("denied")
        return out

    def _ev_version(self, reference):
        e = self._fields(
            "version",
            reference,
            (
                "version_id",
                "digest",
                "schema_ref",
                "author",
                "policy_ref",
                "epoch",
                "cutoff",
                "expires",
            ),
        )
        self._need(
            e["version_id"] == reference
            and _id(e["version_id"])
            and _hex(e["digest"])
            and _id(e["schema_ref"])
            and _id(e["author"])
            and _id(e["policy_ref"])
            and _uint(e["epoch"])
            and e["epoch"] >= 1
            and _uint(e["cutoff"])
            and _uint(e["expires"])
        )
        return e

    def _ev_proposal(self, reference):
        e = self._fields(
            "proposal",
            reference,
            (
                "decision_id",
                "version_id",
                "version_digest",
                "decision_digest",
                "reviewer",
                "grantee",
                "expires_at",
                "control_ref",
                "predecessor_ref",
                "candidate_cost",
                "control_cost",
                "predecessor_cost",
                "preserved",
            ),
        )
        self._need(
            e["decision_id"] == reference
            and _id(e["decision_id"])
            and _id(e["version_id"])
            and _hex(e["version_digest"])
            and _hex(e["decision_digest"])
            and _id(e["reviewer"])
            and _id(e["grantee"])
            and _uint(e["expires_at"])
            and _id(e["control_ref"])
            and _id(e["predecessor_ref"])
            and _uint(e["candidate_cost"])
            and _uint(e["control_cost"])
            and _uint(e["predecessor_cost"])
            and e["preserved"] is True
        )
        return e

    def _ev_copy(self, reference):
        e = self._fields(
            "copy",
            reference,
            (
                "decision_id",
                "version_id",
                "version_digest",
                "decision_digest",
                "reviewer",
                "grantee",
                "expires_at",
            ),
        )
        self._need(
            e["decision_id"] == reference
            and _id(e["decision_id"])
            and _id(e["version_id"])
            and _hex(e["version_digest"])
            and _hex(e["decision_digest"])
            and _id(e["reviewer"])
            and _id(e["grantee"])
            and _uint(e["expires_at"])
        )
        return e

    def _ev_generation(self, reference):
        e = self._fields(
            "generation",
            reference,
            (
                "version_id",
                "generation",
                "version_digest",
                "decision_digest",
            ),
        )
        self._need(
            e["version_id"] == reference
            and _id(e["version_id"])
            and _uint(e["generation"])
            and e["generation"] >= 1
            and _hex(e["version_digest"])
            and _hex(e["decision_digest"])
        )
        return e

    def _ev_effect(self, reference):
        from tools.factory.product import Effect
        effect = self._resolve("effect", reference)
        self._need(type(effect) is Effect)
        return effect, _effect_digest(effect)

    def _lookup_version(self, con, version_id):
        project = self.versions.project_id
        return con.execute(
            "SELECT "
            + _VCOLS
            + " FROM versions WHERE version_id=? AND project_id=?",
            (version_id, project),
        ).fetchone()

    def _find_version(self, version_id):
        self._need(_id(version_id))
        try:
            with self.versions._tx(read=True) as con:
                return self._lookup_version(con, version_id)
        except PermissionError:
            raise
        except Exception:
            raise PermissionError("denied")

    def _read_version(self, version_id):
        row = self._find_version(version_id)
        self._need(row is not None)
        return row

    def _read_decision(self, decision_id):
        self._need(_id(decision_id))
        project = self.versions.project_id
        try:
            with self.versions._tx(read=True) as con:
                row = con.execute(
                    "SELECT "
                    + _DCOLS
                    + " FROM decisions WHERE decision_id=? AND version_id IN "
                    "(SELECT version_id FROM versions WHERE project_id=?)",
                    (decision_id, project),
                ).fetchone()
        except PermissionError:
            raise
        except Exception:
            raise PermissionError("denied")
        self._need(row is not None)
        return row

    @staticmethod
    def _version_matches(row, evidence):
        return (
            row[0] == evidence["version_id"]
            and row[2] == evidence["digest"]
            and row[3] == evidence["schema_ref"]
            and row[4] == evidence["author"]
            and row[5] == evidence["policy_ref"]
            and row[6] == evidence["epoch"]
            and row[7] == evidence["cutoff"]
            and row[8] == evidence["expires"]
        )

    def _cmd_observe(self, reference):
        self._need(_id(reference))
        source = self._resolve("observe", reference)
        self._need(isinstance(source, Mapping))
        e = dict(source)
        self._need(_id(e["version_id"]))
        v = self._ev_version(e["version_id"])
        self._need(v["schema_ref"] == "registry-v1")
        row0 = self._read_version(v["version_id"])
        self._need(self._version_matches(row0, v))
        self._need(row0[10] == "shadow")
        self._need(row0[8] > int(time.time()))
        digest = _digest(("observe", e, v))
        self._auth("memory_observe", reference, digest)
        row1 = self._read_version(v["version_id"])
        self._need(row1 == row0)
        self._need(row1[8] > int(time.time()))
        result = _preview(e)
        row2 = self._read_version(v["version_id"])
        self._need(row2 == row0)
        self._need(row2[8] > int(time.time()))
        self._observed = row0
        return result

    def _cmd_remember(self, reference):
        self._need(_id(reference))
        effect, digest = self._ev_effect(reference)
        self._auth("memory_remember", reference, digest)
        result = self.capture.remember(effect, self.actor, self._exp())
        self._need(type(result) is bool)
        if result:
            if effect.withdrawn:
                return "Remembered and withdrawn."
            return "Remembered."
        if effect.withdrawn:
            return "Withdrawn."
        return "No memory change."

    def _cmd_forget(self, reference):
        self._need(_id(reference))
        digest = _digest(
            ("forget", self.versions.project_id, self.actor, reference)
        )
        self._auth("memory_forget", reference, digest)

        def guard():
            self._auth("memory_forget", reference, digest)
            return True

        self.capture.withdraw([reference], guard=guard)
        return "Forgotten."

    def _cmd_shadow(self, reference):
        self._need(_id(reference))
        evidence = self._ev_version(reference)

        def reader(con):
            row = self._lookup_version(con, reference)
            if row is None:
                return (evidence, None, None, None)
            self._need(self._version_matches(row, evidence))
            if row[10] != "active":
                return (evidence, row, None, None)
            active = self.versions._active(con)
            self._need(active is not None and active[0] == reference)
            binding = self._snapshot_active(con, active)
            return (evidence, row, binding[1], binding)

        evidence, row, deadline, binding = self._auth_snapshot(
            "memory_shadow", reference, reader
        )
        if row is not None:
            self._need(self._version_matches(row, evidence))
            state = row[10] if row[10] in _STATES else "unknown"
            return "Version already recorded as %s." % state

        result = self.versions.freeze(
            reference,
            evidence["digest"],
            evidence["schema_ref"],
            evidence["author"],
            evidence["policy_ref"],
            evidence["epoch"],
            evidence["cutoff"],
            evidence["expires"],
            self.actor,
            self._exp(),
        )
        self._need(result is True)
        row = self._read_version(reference)
        self._need(self._version_matches(row, evidence))
        return "Shadowed."

    def _cmd_promote(self, reference):
        self._need(_id(reference))
        evidence = self._ev_proposal(reference)
        self._need(evidence["grantee"] == self.actor)
        digest = _digest(evidence)
        self._auth("memory_promote", reference, digest)
        version = self._read_version(evidence["version_id"])
        self._need(version[2] == evidence["version_digest"])
        result = self.versions.decide(
            reference,
            evidence["version_id"],
            evidence["reviewer"],
            evidence["grantee"],
            "propose",
            evidence["expires_at"],
            self.actor,
            self._exp(),
            control_ref=evidence["control_ref"],
            predecessor_ref=evidence["predecessor_ref"],
            candidate_cost=evidence["candidate_cost"],
            control_cost=evidence["control_cost"],
            predecessor_cost=evidence["predecessor_cost"],
            preserved=evidence["preserved"],
        )
        self._need(result is True)
        decision = self._read_decision(reference)
        self._need(
            decision[0] == reference
            and decision[1] == evidence["version_id"]
            and decision[2] == version[6]
            and decision[3] == evidence["reviewer"]
            and decision[4] == evidence["grantee"]
            and decision[5] == "propose"
            and decision[6] == evidence["expires_at"]
            and decision[9] == evidence["control_ref"]
            and decision[10] == evidence["control_cost"]
            and decision[11] == evidence["predecessor_ref"]
            and decision[12] == evidence["predecessor_cost"]
            and decision[13] == evidence["candidate_cost"]
            and decision[14] == 1
            and decision[15] == evidence["decision_digest"]
        )
        self._auth("memory_promote", reference, digest)
        generation = self.versions.promote(
            evidence["version_id"], reference, self.actor, self._exp()
        )
        self._need(_uint(generation) and generation >= 1)
        return "Promoted version %s, generation %d." % (
            evidence["version_id"],
            generation,
        )

    def _cmd_copy(self, reference):
        self._need(_id(reference))
        evidence = self._ev_copy(reference)
        self._need(evidence["grantee"] == self.actor)
        digest = _digest(evidence)
        self._auth("memory_copy", reference, digest)
        version = self._read_version(evidence["version_id"])
        self._need(version[2] == evidence["version_digest"])
        result = self.versions.decide(
            reference,
            evidence["version_id"],
            evidence["reviewer"],
            evidence["grantee"],
            "execute_copy",
            evidence["expires_at"],
            self.actor,
            self._exp(),
        )
        self._need(result is True)
        decision = self._read_decision(reference)
        self._need(
            decision[0] == reference
            and decision[1] == evidence["version_id"]
            and decision[2] == version[6]
            and decision[3] == evidence["reviewer"]
            and decision[4] == evidence["grantee"]
            and decision[5] == "execute_copy"
            and decision[6] == evidence["expires_at"]
            and decision[9] is None
            and decision[10] is None
            and decision[11] is None
            and decision[12] is None
            and decision[13] is None
            and decision[14] == 0
            and decision[15] == evidence["decision_digest"]
        )
        self._auth("memory_copy", reference, digest)
        generation = self.versions.execute_copy(
            evidence["version_id"], reference, self.actor, self._exp()
        )
        self._need(_uint(generation) and generation >= 1)
        return "Copy authorized for version %s, generation %d." % (
            evidence["version_id"],
            generation,
        )

    def _cmd_rollback(self, reference, generation_text):
        self._need(_id(reference))
        generation = _parse_generation(generation_text)
        evidence = self._ev_generation(reference)
        self._need(evidence["generation"] == generation)
        version = self._read_version(reference)
        self._need(version[2] == evidence["version_digest"])
        self._need(version[12] is not None)
        decision = self._read_decision(version[12])
        self._need(
            decision[1] == reference
            and decision[2] == version[6]
            and decision[5] == "propose"
            and decision[15] == evidence["decision_digest"]
        )
        self._auth("memory_rollback", reference, _digest(evidence))
        new_generation = self.versions.rollback(
            reference, generation, self.actor, self._exp()
        )
        self._need(_uint(new_generation) and new_generation >= 1)
        return "Rolled back to version %s, generation %d." % (
            reference,
            new_generation,
        )

    def _cmd_revoke(self, reference):
        self._need(_id(reference))
        evidence = self._ev_version(reference)
        row = self._read_version(reference)
        self._need(self._version_matches(row, evidence))
        self._auth("memory_revoke", reference, _digest(evidence))
        if row[10] == "revoked":
            return "Already revoked."
        result = self.versions.revoke(reference, self.actor, self._exp())
        self._need(result is True)
        return "Revoked version %s." % reference

    def _cmd_pause(self, reference):
        self._need(_id(reference))
        evidence = self._ev_version(reference)
        row = self._read_version(reference)
        self._need(self._version_matches(row, evidence))
        self._auth("memory_pause", reference, _digest(evidence))
        if row[10] == "paused":
            return "Already paused."
        result = self.versions.pause(reference, self.actor, self._exp())
        self._need(result is True)
        return "Paused version %s." % reference

    def _snapshot_active(self, con, active):
        self._need(active is not None)
        vid, generation = active
        self._need(_id(vid) and _uint(generation) and generation >= 1)
        project = self.versions.project_id
        row = con.execute(
            "SELECT version_id,generation FROM history "
            "WHERE project_id=? ORDER BY seq DESC LIMIT 1", (project,)
        ).fetchone()
        self._need(row == active)
        dec, ver = self.versions._live_proposal(
            con, vid, generation, int(time.time())
        )
        v_expires, d_expires = ver[8], dec[6]
        decision_id = dec[0]
        self._need(_uint(v_expires) and _uint(d_expires) and _id(decision_id))
        deadline = min(v_expires, d_expires)
        return active, deadline, (ver, dec)

    def _auth_snapshot(self, name, label, reader):
        with self.versions._tx(read=True) as con:
            snap = reader(con)
        deadline = snap[2]
        if deadline is not None:
            self._need(deadline > int(time.time()))
        digest_input = snap[0]
        self._auth(name, label, _digest(digest_input))
        with self.versions._tx(read=True) as con:
            again = reader(con)
        self._need(again == snap)
        deadline = again[2]
        if deadline is not None:
            self._need(deadline > int(time.time()))
        return again

    def _cmd_status(self):
        def read(con):
            active = self.versions._active(con)
            if active is None:
                return (("status", None), None, None, None)
            active2, deadline, binding = self._snapshot_active(con, active)
            return (("status", active[0], active[1], "active"),
                    active2, deadline, binding)
        snap = self._auth_snapshot("memory_status", "status", read)
        active = snap[1]
        if active is None:
            return "No active version."
        vid, generation = active
        return "Active version %s, generation %d, state active." % (
            vid, generation)

    def _cmd_list(self, after=None):
        project = self.versions.project_id
        if after is not None:
            self._need(_id(after))

        def read(con):
            has_more = False
            if after is None:
                total = con.execute(
                    "SELECT COUNT(*) FROM versions WHERE project_id=?", (project,)
                ).fetchone()[0]
                self._need(_uint(total))
                rows = con.execute(
                    "SELECT version_id,state FROM versions WHERE project_id=? "
                    "ORDER BY version_id LIMIT ?", (project, _LIMIT)
                ).fetchall()
            else:
                self._need(con.execute(
                    "SELECT 1 FROM versions WHERE project_id=? AND version_id=?",
                    (project, after)
                ).fetchone() is not None)
                rows = con.execute(
                    "SELECT version_id,state FROM versions WHERE project_id=? AND version_id>? "
                    "ORDER BY version_id LIMIT ?", (project, after, _LIMIT + 1)
                ).fetchall()
                has_more = len(rows) > _LIMIT
                if has_more:
                    rows.pop()
            shown = []
            for version_id, state in rows:
                self._need(_id(version_id))
                shown.append((version_id, state if state in _STATES else "unknown"))
            if after is None:
                self._need(len(shown) <= total)
                digest = ("list", total, shown)
            else:
                self._need(len(shown) <= _LIMIT)
                digest = ("list_after", after, has_more, shown)
            act = [v for v, s in shown if s == "active"]
            self._need(len(act) <= 1)
            snap_active = deadline = binding = None
            if act:
                disp_vid = act[0]
                active = self.versions._active(con)
                self._need(active is not None and active[0] == disp_vid)
                snap_active, deadline, binding = self._snapshot_active(con, active)
            return (digest, snap_active, deadline, binding)

        value = self._auth_snapshot(
            "memory_list", "list" if after is None else after, read
        )[0]
        shown = value[-1]
        if not shown:
            return "No versions." if after is None else "No more versions."
        parts = ["%s=%s" % (v, s) for v, s in shown]
        if after is None:
            total = value[1]
            more = total - len(shown)
            if more > 0:
                parts.append("more=%d" % more)
            result = "Versions %d: %s." % (total, ", ".join(parts))
        else:
            more = value[2]
            result = "Versions: %s." % ", ".join(parts)
        if more:
            result += " Next: /control:memory list %s" % shown[-1][0]
        return result

    @staticmethod
    def _display(text):
        if type(text) is not str or not text or len(text) > 2048:
            return "Unavailable."
        for char in text:
            code = ord(char)
            if (
                code < 32
                or code == 127
                or 0x80 <= code <= 0x9F
                or 0x202A <= code <= 0x202E
                or 0x2066 <= code <= 0x2069
            ):
                return "Unavailable."
        return text

    def __call__(self, args):
        try:
            self._base()
            if type(args) is not str or len(args) > 512:
                return "Denied."
            for char in args:
                if ord(char) < 32 or ord(char) == 127:
                    return "Denied."
            text = args.strip()
            if not text:
                return "Unknown command."
            parts = text.split()
            command = parts[0]
            if command in ("list", "status"):
                if command == "status":
                    self._need(len(parts) == 1)
                    result = self._cmd_status()
                else:
                    self._need(len(parts) <= 2)
                    result = self._cmd_list(parts[1] if len(parts) == 2 else None)
            elif command in (
                "remember",
                "forget",
                "shadow",
                "promote",
                "copy",
                "revoke",
                "pause",
                "observe",
            ):
                self._need(len(parts) == 2)
                method = getattr(self, "_cmd_" + command)
                result = method(parts[1])
            elif command == "rollback":
                self._need(len(parts) == 3)
                result = self._cmd_rollback(parts[1], parts[2])
            else:
                result = "Unknown command."
        except PermissionError:
            result = "Denied."
        except Exception:
            result = "Denied."
        return self._display(result)
