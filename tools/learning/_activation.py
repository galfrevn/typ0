import re
from tools.learning.memory import _digest, _hex, _id, _uint

_GEN = re.compile(r"[1-9][0-9]*")
_DCOLS = (
    "decision_id,version_id,version_epoch,reviewer,grantee,purpose,"
    "expires_at,evidence_digest,generation,control_ref,control_cost,"
    "predecessor_ref,predecessor_cost,candidate_cost,preserved,digest"
)


def _parse_generation(text):
    if type(text) is not str or _GEN.fullmatch(text) is None:
        raise PermissionError("denied")
    value = int(text)
    if not _uint(value) or value < 1:
        raise PermissionError("denied")
    return value


def _cmd_promote(self, reference):
    self._need(_id(reference))
    evidence = _ev_proposal(self, reference)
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
    decision = _read_decision(self, reference)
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
    evidence = _ev_copy(self, reference)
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
    decision = _read_decision(self, reference)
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
    evidence = _ev_generation(self, reference)
    self._need(evidence["generation"] == generation)
    version = self._read_version(reference)
    self._need(version[2] == evidence["version_digest"])
    self._need(version[12] is not None)
    decision = _read_decision(self, version[12])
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


class _Activation:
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
            if command in ("promote", "copy", "rollback"):
                result = "Denied."
            elif command in ("list", "status"):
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
                "revoke",
                "pause",
                "observe",
            ):
                self._need(len(parts) == 2)
                method = getattr(self, "_cmd_" + command)
                result = method(parts[1])
            else:
                result = "Unknown command."
        except PermissionError:
            result = "Denied."
        except Exception:
            result = "Denied."
        return self._display(result)
