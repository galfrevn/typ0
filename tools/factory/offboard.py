"""Offline audited offboarding: tombstone, retire, purge, verify.

Host must keep the service offline for the entire operation.
"""
import contextlib
from . import recovery as _r
from .recovery import Recovery, RecoveryError, _valid_id, _scope_digest

__all__ = ["Offboard", "OffboardError", "offboard"]
_VERSION = 1
_INBOX_RETIRED_STATE = 2


class OffboardError(Exception):
    pass


def _require(condition, reason="fail"):
    if not condition:
        raise OffboardError(reason)


class Offboard:
    def __init__(self, service, checkpoint_store, audit, region, host_quiesced):
        self._rec = Recovery(service, checkpoint_store, audit, region, host_quiesced)
        self._service = service
        self._region = region
        self._hq = host_quiesced

    def _audit(self, event):
        try:
            self._rec._audit(event)
        except RecoveryError:
            raise OffboardError("audit") from None

    def _check_admin(self, credential, tenant, project):
        try:
            _r._require_admin(self._service, credential, tenant, project)
        except RecoveryError:
            raise OffboardError("check") from None

    def _check(self, credential, tenant, project):
        try:
            _r._require_admin(self._service, credential, tenant, project)
            self._rec._require_quiesced(tenant, project)
            _r._require_admin(self._service, credential, tenant, project)
        except RecoveryError:
            raise OffboardError("check") from None

    def _hq_cb(self, tenant, project):
        try:
            return self._hq(tenant, project) is True
        except Exception:
            return False

    def _require_marker(self, tenant, project):
        try:
            marked = self._service._retired_status(tenant, project)
        except Exception:
            raise OffboardError("marker") from None
        _require(marked is True, "marker")

    def _tomb(self, rec, scope, seq):
        _require(type(rec) is dict and len(rec) == 6, "evidence")
        region = rec.get("region")
        rec_scope = rec.get("scope")
        state = rec.get("state")
        version = rec.get("v")
        tombstone = rec.get("tombstone")
        checkpoint_seq = rec.get("checkpoint_seq")
        _require(type(region) is str and region == self._region, "evidence")
        _require(type(rec_scope) is str and rec_scope == scope, "evidence")
        _require(type(state) is str and state == "retired", "evidence")
        _require(type(version) is int and version == _VERSION, "evidence")
        _require(tombstone is True, "evidence")
        _require(
            type(checkpoint_seq) is int and 0 < checkpoint_seq < seq,
            "evidence",
        )

    def _verify_erased(self, tenant, project):
        pdir = _r._project_dir_existing(self._service, tenant, project)
        with contextlib.closing(_r._ro_connect(pdir / "inbox.sqlite")) as db:
            rows = db.execute(
                "SELECT tenant, project, state FROM meta LIMIT 2"
            ).fetchall()
            _require(len(rows) == 1
                     and rows[0][:2] == (tenant, project)
                     and rows[0][2] == _INBOX_RETIRED_STATE, "inbox")
            _require(int(db.execute(
                "SELECT COUNT(*) FROM commands").fetchone()[0]) == 0, "commands")
        with contextlib.closing(_r._ro_connect(pdir / "queue.sqlite")) as db:
            rows = db.execute(
                "SELECT tenant, project, quota_microusd, next_cursor FROM meta LIMIT 2"
            ).fetchall()
            _require(len(rows) == 1
                     and rows[0][:2] == (tenant, project)
                     and type(rows[0][2]) is int
                     and rows[0][2] >= 0
                     and rows[0][3] == 0, "queue")
            _require(int(db.execute(
                "SELECT COUNT(*) FROM jobs").fetchone()[0]) == 0, "jobs")
        with contextlib.closing(_r._ro_connect(pdir / "journal.sqlite")) as db:
            rows = db.execute("SELECT project FROM meta LIMIT 2").fetchall()
            _require(len(rows) == 1 and rows[0][0] == project, "journal")
            _require(int(db.execute(
                "SELECT COUNT(*) FROM events").fetchone()[0]) == 0, "events")
            _require(int(db.execute(
                "SELECT COUNT(*) FROM intents").fetchone()[0]) == 0, "intents")
        return True

    def offboard(self, credential, tenant, project):
        try:
            return self._run(credential, tenant, project)
        except OffboardError:
            raise
        except RecoveryError as exc:
            raise OffboardError(str(exc)) from None
        except Exception:
            raise OffboardError("fail") from None

    def _run(self, credential, tenant, project):
        _require(_valid_id(tenant) and _valid_id(project), "id")
        self._check(credential, tenant, project)
        scope = _scope_digest(self._region, tenant, project)
        try:
            with self._rec._store_lock(scope):
                base_seq, base_rec = self._rec._store_latest(scope)
        except RecoveryError as exc:
            raise OffboardError(str(exc)) from None
        is_retry = (base_rec.get("tombstone") is True
                    and base_rec.get("state") == "retired")
        if is_retry:
            self._require_marker(tenant, project)
            self._tomb(base_rec, scope, base_seq)
        else:
            try:
                self._rec.verify_restore(credential, tenant, project)
            except RecoveryError as exc:
                raise OffboardError(str(exc)) from None
        self._audit({"action": "offboard.verified", "scope": scope, "seq": base_seq})
        try:
            retired = self._service.admin_retire(
                credential, tenant, project, self._hq_cb
            )
        except Exception:
            raise OffboardError("retire") from None
        _require(retired is True, "retire")
        self._require_marker(tenant, project)
        checkpoint_seq = base_seq if not is_retry else base_rec["checkpoint_seq"]
        tombstone_seq = None
        with self._rec._store_lock(scope):
            with self._service._coordinator_lock(tenant, project):
                self._check(credential, tenant, project)
                seq, latest = self._rec._store_latest(scope)
                _require(seq == base_seq and latest == base_rec, "concurrent")
                if is_retry:
                    self._tomb(latest, scope, seq)
                    _require(latest.get("checkpoint_seq") == checkpoint_seq,
                             "evidence")
                    tombstone_seq = seq
                else:
                    for key, value in (("v", _VERSION),
                                       ("region", self._region),
                                       ("scope", scope)):
                        _require(latest.get(key) == value, "evidence")
                    _require(all(isinstance(latest.get(k), t) for k, t in
                                 (("files", list), ("queue", dict),
                                  ("inbox", dict), ("journal", dict))),
                             "checkpoint")
                    tomb = {"v": _VERSION, "region": self._region, "scope": scope,
                            "tombstone": True, "state": "retired",
                            "checkpoint_seq": checkpoint_seq}
                    self._check_admin(credential, tenant, project)
                    saved = self._rec._store_save(scope, tomb)
                    _require(saved > seq, "evidence")
                    sseq, srec = self._rec._store_latest(scope)
                    _require(sseq == saved, "evidence")
                    self._tomb(srec, scope, saved)
                    _require(srec.get("checkpoint_seq") == checkpoint_seq, "evidence")
                    tombstone_seq = saved
        self._audit({"action": "offboard.tombstone", "scope": scope,
                     "seq": tombstone_seq})
        with self._rec._store_lock(scope):
            with self._service._coordinator_lock(tenant, project):
                self._check(credential, tenant, project)
                self._require_marker(tenant, project)
                fseq, frec = self._rec._store_latest(scope)
                _require(fseq == tombstone_seq, "evidence")
                self._tomb(frec, scope, tombstone_seq)
                _require(frec.get("checkpoint_seq") == checkpoint_seq, "evidence")
            try:
                purged = self._service.admin_purge(
                    credential, tenant, project, host_quiesced=self._hq_cb
                )
            except Exception:
                raise OffboardError("purge") from None
            _require(purged is True, "purge")
            _require(self._verify_erased(tenant, project) is True, "verify")
            with self._service._coordinator_lock(tenant, project):
                self._check(credential, tenant, project)
                fseq, frec = self._rec._store_latest(scope)
                _require(fseq == tombstone_seq, "evidence")
                self._tomb(frec, scope, tombstone_seq)
                _require(frec.get("checkpoint_seq") == checkpoint_seq, "evidence")
                self._audit({"action": "offboard.done", "scope": scope,
                             "seq": tombstone_seq, "managed_service": "purged",
                             "physical_files": "retained",
                             "external_backups": "not_erased",
                             "authority_accounting": "persists"})
        self._check_admin(credential, tenant, project)
        return {"scope": scope, "checkpoint_seq": checkpoint_seq,
                "tombstone_seq": tombstone_seq, "state": "retired",
                "managed_service": "purged", "physical_files": "retained",
                "external_backups": "not_erased",
                "authority_accounting": "persists"}


def offboard(service, checkpoint_store, audit, region, host_quiesced,
             credential, tenant, project):
    return Offboard(service, checkpoint_store, audit, region,
                    host_quiesced).offboard(credential, tenant, project)
