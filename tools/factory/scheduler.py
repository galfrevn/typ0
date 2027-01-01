import json
import time

from . import protocol


_ATTEMPT_ORDER = {"preflight": 0, "running": 1, "verifying": 2}
_ACTIVE_STATES = frozenset({"queued", "preflight", "running", "verifying", "waiting_input", "paused"})


class Scheduler:
    def __init__(self, journal, owner, epoch, guard):
        if not protocol._id(owner):
            raise ValueError("invalid owner")
        if not protocol._positive(epoch):
            raise ValueError("invalid epoch")
        if not callable(guard):
            raise ValueError("invalid guard")
        self.journal = journal
        self.owner = owner
        self.epoch = epoch
        self.guard = guard

    @staticmethod
    def _latest_in(db, sid):
        row = db.execute(
            "SELECT projection FROM events "
            "WHERE kind='job' AND sid=? ORDER BY seq DESC LIMIT 1",
            (sid,),
        ).fetchone()
        return json.loads(row[0]) if row else None

    def _latest(self, sid):
        with self.journal._tx() as db:
            return self._latest_in(db, sid)

    def _stream(self, sid):
        with self.journal._tx() as db:
            rows = db.execute(
                "SELECT projection FROM events WHERE kind='job' AND sid=? ORDER BY seq",
                (sid,),
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def _current_seq(self, sid):
        with self.journal._tx() as db:
            row = db.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM events WHERE kind='job' AND sid=?",
                (sid,),
            ).fetchone()
        return row[0]

    def _event_projection(self, sid, event_id):
        with self.journal._tx() as db:
            row = db.execute(
                "SELECT projection FROM events "
                "WHERE kind='job' AND sid=? AND eid=?",
                (sid, event_id),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def _find_event_projection(self, sid, event):
        proj = self._event_projection(sid, event["event_id"])
        if proj is None:
            return None
        if proj["event"] == event:
            return proj
        raise ValueError("event conflict")

    def _attempt_scan(self, sid, attempt_id):
        max_generation = 0
        lease_count = 0
        with self.journal._tx() as db:
            cursor = db.execute(
                "SELECT sid, request FROM events "
                "WHERE kind='job' AND instr(request, 'attempt.leased') > 0 "
                "ORDER BY sid, seq"
            )
            for row_sid, raw in cursor:
                request = json.loads(raw)
                event = request.get("event")
                if not isinstance(event, dict) or event.get("type") != "attempt.leased":
                    continue
                records = request.get("records")
                attempt = records.get("attempt") if isinstance(records, dict) else None
                if not isinstance(attempt, dict):
                    raise ValueError("attempt.leased event missing attempt record")
                if attempt.get("attempt_id") == attempt_id:
                    raise ValueError("attempt id not fresh")
                if row_sid == sid:
                    lease_count += 1
                    generation = attempt.get("generation")
                    if isinstance(generation, int) and generation > max_generation:
                        max_generation = generation
        return max_generation, lease_count

    def _exhausted(self, sid):
        latest = self._latest(sid)
        records = latest.get("records") if isinstance(latest, dict) else None
        record = records.get("job") if isinstance(records, dict) else None
        if not isinstance(record, dict):
            raise ValueError("missing job record")
        limits = record.get("limits")
        attempts = limits.get("attempts") if isinstance(limits, dict) else None
        if not protocol._positive(attempts):
            raise ValueError("invalid attempt limit")
        count = 0
        with self.journal._tx() as db:
            cursor = db.execute(
                "SELECT request FROM events "
                "WHERE kind='job' AND sid=? "
                "AND instr(request, 'attempt.leased') > 0",
                (sid,),
            )
            for (raw,) in cursor:
                request = json.loads(raw)
                event = request.get("event") if isinstance(request, dict) else None
                if not isinstance(event, dict) or event.get("type") != "attempt.leased":
                    continue
                recs = request.get("records")
                attempt = recs.get("attempt") if isinstance(recs, dict) else None
                if not isinstance(attempt, dict):
                    raise ValueError("attempt.leased missing attempt record")
                count += 1
                if count >= attempts:
                    return True
        return False

    def _job_record_in(self, db, sid, proj=None):
        if proj is not None:
            record = proj.get("records", {}).get("job")
            if record is not None:
                return record
        cursor = db.execute(
            "SELECT projection FROM events "
            "WHERE kind='job' AND sid=? ORDER BY seq DESC",
            (sid,),
        )
        for (raw,) in cursor:
            record = json.loads(raw).get("records", {}).get("job")
            if record is not None:
                return record
        return None

    def _job_record(self, sid, proj=None):
        if proj is not None:
            record = proj.get("records", {}).get("job")
            if record is not None:
                return record
        with self.journal._tx() as db:
            return self._job_record_in(db, sid)

    def _has_pending_permit(self, attempt):
        ref = attempt.get("reservation_ref")
        if ref is None:
            return False
        with self.journal._tx() as db:
            row = db.execute(
                "SELECT 1 FROM intents WHERE receipt IS NULL AND ref=? LIMIT 1",
                (ref,),
            ).fetchone()
        return row is not None

    def _require_job_event(self, event, event_type=None, state=None):
        if event["stream_kind"] != "job":
            raise ValueError("job stream required")
        if event["project_id"] != self.journal.project_id:
            raise ValueError("project mismatch")
        if event_type is not None and event["type"] != event_type:
            raise ValueError("event type mismatch")
        if state is not None and event["state"] != state:
            raise ValueError("event state mismatch")

    def _has_cycle(self, graph):
        reverse = {}
        outdegree = {}
        for node, deps in graph.items():
            count = 0
            for dep in deps:
                if dep in graph:
                    count += 1
                    reverse.setdefault(dep, []).append(node)
            outdegree[node] = count
        ready = [node for node, count in outdegree.items() if count == 0]
        visited = 0
        while ready:
            node = ready.pop()
            visited += 1
            for parent in reverse.get(node, ()):
                outdegree[parent] -= 1
                if outdegree[parent] == 0:
                    ready.append(parent)
        return visited != len(graph)

    def _legal_transition(self, previous, event):
        pstate = previous["state"]
        event_type = event["type"]
        state = event["state"]

        if pstate not in ("preflight", "running"):
            return False

        if event_type == "attempt.progress":
            return (
                state in ("preflight", "running")
                and _ATTEMPT_ORDER[state] >= _ATTEMPT_ORDER[pstate]
            )

        if event_type == "operation.selected":
            return (
                state in ("preflight", "running")
                and _ATTEMPT_ORDER[state] >= _ATTEMPT_ORDER[pstate]
            )

        if event_type == "operation.abstained":
            if state == "waiting_input":
                return True
            return (
                state in ("preflight", "running")
                and _ATTEMPT_ORDER[state] >= _ATTEMPT_ORDER[pstate]
            )

        if event_type == "decision.required":
            return state == "waiting_input"

        if event_type == "candidate.ready":
            return pstate == "running" and state == "verifying"

        return False

    def submit(self, job, event):
        job = protocol.validate(job, "job")
        event = protocol.validate(event)
        self._require_job_event(event, "job.accepted", "queued")
        if event.get("job_id") != job["job_id"]:
            raise ValueError("job id mismatch")
        if event.get("job_revision") != job["job_revision"]:
            raise ValueError("revision mismatch")
        deps = job["depends_on"]
        if len(set(deps)) != len(deps):
            raise ValueError("duplicate dependency")

        with self.guard(self.owner, self.epoch):
            sid = job["job_id"]
            revision = job["job_revision"]
            refused_states = frozenset({
                "preflight", "running", "verifying",
                "waiting_input", "paused", "reviewable",
            })

            for proj in self._stream(sid):
                stored_event = proj["event"]
                if (stored_event["type"] == "job.accepted"
                        and stored_event.get("job_revision") == revision):
                    stored_job = proj.get("records", {}).get("job")
                    if stored_job == job and stored_event == event:
                        return False
                    raise ValueError("revision conflict")

            duplicate = self._find_event_projection(sid, event)
            if duplicate is not None:
                if duplicate.get("records", {}).get("job") == job:
                    return False
                raise ValueError("event conflict")

            latest_event = None
            graph = {}
            dependency_in_use = False

            with self.journal._tx() as db:
                cursor = db.execute(
                    "SELECT e.sid, e.projection FROM events e "
                    "WHERE e.kind='job' AND e.seq = ("
                    "SELECT MAX(x.seq) FROM events x "
                    "WHERE x.kind='job' AND x.sid=e.sid) "
                    "ORDER BY e.sid"
                )
                for row_sid, raw in cursor:
                    proj = json.loads(raw)
                    if row_sid == sid:
                        latest_event = proj["event"]
                        continue
                    record = self._job_record_in(db, row_sid, proj)
                    if record is None:
                        graph[row_sid] = None
                        continue
                    graph[row_sid] = record["depends_on"]
                    other_event = proj["event"]
                    if (sid in record["depends_on"]
                            and other_event.get("state") in refused_states):
                        dependency_in_use = True

            if latest_event is not None:
                if revision != latest_event["job_revision"] + 1:
                    raise ValueError("revision mismatch")
                if latest_event.get("state") in refused_states:
                    raise ValueError("revision while active")
            elif revision != 1:
                raise ValueError("revision mismatch")

            for dep in deps:
                if dep == sid:
                    if latest_event is None:
                        raise ValueError("unknown dependency")
                elif dep not in graph:
                    raise ValueError("unknown dependency")

            if None in graph.values():
                raise ValueError("missing job record")

            if latest_event is not None and dependency_in_use:
                raise ValueError("dependency in use")

            graph[sid] = deps
            if any(graph.values()) and self._has_cycle(graph):
                raise ValueError("dependency cycle")

            expected = self._current_seq(sid)
            return self.journal.append(event, expected=expected, records={"job": job})

    def lease(self, event, attempt):
        event = protocol.validate(event)
        attempt = protocol.validate(attempt, "attempt")
        self._require_job_event(event, "attempt.leased", "preflight")
        if not protocol._id(attempt["attempt_id"]):
            raise ValueError("invalid attempt id")
        if attempt["attempt_id"] != event.get("attempt_id"):
            raise ValueError("attempt id mismatch")
        if attempt.get("exit_reason") is not None:
            raise ValueError("exit reason not allowed at lease")
        if attempt["job_id"] != event.get("job_id"):
            raise ValueError("job id mismatch")
        if attempt["job_revision"] != event.get("job_revision"):
            raise ValueError("revision mismatch")
        if attempt["phase"] != "preflight":
            raise ValueError("attempt phase must be preflight")
        if attempt["owner"] != self.owner or attempt["epoch"] != self.epoch:
            raise ValueError("owner or epoch mismatch")

        with self.guard(self.owner, self.epoch):
            sid = attempt["job_id"]

            duplicate = self._find_event_projection(sid, event)
            if duplicate is not None:
                stored_attempt = duplicate.get("records", {}).get("attempt")
                if stored_attempt == attempt:
                    return False
                raise ValueError("attempt conflict")

            max_generation, lease_count = self._attempt_scan(sid, attempt["attempt_id"])
            if attempt["generation"] <= max_generation:
                raise ValueError("generation not increasing")
            if time.time() >= attempt["expires_at"]:
                raise ValueError("attempt expired")

            with self.journal._tx() as db:
                latest = self._latest_in(db, sid)
                if latest is None:
                    raise ValueError("unknown job")
                last = latest["event"]
                if last["state"] != "queued":
                    raise ValueError("job not queued")
                if last.get("job_revision") != attempt["job_revision"]:
                    raise ValueError("revision mismatch")

                job_record = self._job_record_in(db, sid, latest)
                if job_record is None:
                    raise ValueError("missing job record")
                if lease_count >= job_record["limits"]["attempts"]:
                    raise ValueError("attempt limit")
                for dep in job_record["depends_on"]:
                    dep_proj = self._latest_in(db, dep)
                    if dep_proj is None or dep_proj["event"]["state"] != "delivered":
                        raise ValueError("dependency not delivered")

                row = db.execute(
                    "SELECT COALESCE(MAX(seq), 0) FROM events WHERE kind='job' AND sid=?",
                    (sid,),
                ).fetchone()
                expected = row[0]

            return self.journal.append(event, expected=expected, records={"attempt": attempt})

    def commit(self, event, attempt_id, generation):
        event = protocol.validate(event)
        if not protocol._id(attempt_id):
            raise ValueError("invalid attempt id")
        if not protocol._positive(generation):
            raise ValueError("invalid generation")
        self._require_job_event(event)
        allowed = (
            "attempt.progress",
            "operation.selected",
            "operation.abstained",
            "candidate.ready",
            "decision.required",
            "job.closed",
        )
        if event["type"] not in allowed:
            raise ValueError("invalid commit event")
        if event.get("attempt_id") != attempt_id:
            raise ValueError("attempt scope mismatch")

        with self.guard(self.owner, self.epoch):
            sid = event["job_id"]

            if self._find_event_projection(sid, event) is not None:
                return False

            latest = self._latest(sid)
            if latest is None:
                raise ValueError("unknown job")
            previous = latest["event"]
            active = latest.get("records", {}).get("attempt")
            if active is None:
                raise ValueError("no active lease")
            if active["attempt_id"] != attempt_id:
                raise ValueError("attempt mismatch")
            if active["generation"] != generation:
                raise ValueError("generation mismatch")
            if active["owner"] != self.owner or active["epoch"] != self.epoch:
                raise ValueError("owner or epoch mismatch")
            if time.time() >= active["expires_at"]:
                raise ValueError("lease expired")
            if event["job_revision"] != active["job_revision"]:
                raise ValueError("revision mismatch")
            if previous.get("job_revision") != active["job_revision"]:
                raise ValueError("revision mismatch")

            if previous["state"] not in ("preflight", "running"):
                raise ValueError("attempt cannot progress")

            exhausted = None
            if event["type"] in ("decision.required", "job.closed"):
                exhausted = self._exhausted(sid)
            if event["type"] == "decision.required" and exhausted:
                raise ValueError("attempts exhausted")
            if event["type"] == "job.closed":
                if event["state"] != "failed" or event.get("reason") != "attempt_limit":
                    raise ValueError("invalid close event")
                if previous["state"] != "preflight" or active.get("phase") != "preflight":
                    raise ValueError("close requires preflight lease")
                if self._has_pending_permit(active):
                    raise ValueError("active permit")
                if not exhausted:
                    raise ValueError("attempts not exhausted")

            if event["type"] == "candidate.ready":
                if previous["state"] != "running":
                    raise ValueError("candidate requires running")
                for proj in self._stream(sid):
                    stored = proj["event"]
                    if (stored["type"] == "candidate.ready"
                            and stored.get("attempt_id") == attempt_id):
                        raise ValueError("candidate already ready")

            if event["type"] != "job.closed" and not self._legal_transition(previous, event):
                raise ValueError("illegal transition")

            expected = self._current_seq(sid)
            return self.journal.append(event, expected=expected)

    def expire(self, event, *, retired=False):
        event = protocol.validate(event)
        self._require_job_event(event)
        if event["type"] == "job.retried":
            if event["state"] != "queued":
                raise ValueError("event state mismatch")
        elif event["type"] == "job.closed":
            if event["state"] != "failed" or event.get("reason") != "attempt_limit":
                raise ValueError("invalid close event")
        else:
            raise ValueError("event type mismatch")
        if retired is not True:
            raise ValueError("retirement confirmation required")

        with self.guard(self.owner, self.epoch):
            sid = event["job_id"]

            if self._find_event_projection(sid, event) is not None:
                return False

            latest = self._latest(sid)
            if latest is None:
                raise ValueError("unknown job")
            previous = latest["event"]
            attempt = latest.get("records", {}).get("attempt")
            if attempt is None:
                raise ValueError("no lease to expire")

            same_owner = attempt["owner"] == self.owner and attempt["epoch"] == self.epoch
            new_owner = attempt["owner"] != self.owner and self.epoch > attempt["epoch"]
            if not (same_owner or new_owner):
                raise ValueError("owner or epoch mismatch")

            if event.get("attempt_id") != attempt["attempt_id"]:
                raise ValueError("attempt id mismatch")
            if previous.get("job_revision") != attempt["job_revision"]:
                raise ValueError("revision mismatch")
            if event["job_revision"] != attempt["job_revision"]:
                raise ValueError("revision mismatch")
            if time.time() < attempt["expires_at"]:
                raise ValueError("lease not expired")
            if previous["state"] not in _ACTIVE_STATES:
                raise ValueError("job cannot be retried")
            if previous["state"] == "queued" and previous["type"] != "attempt.leased":
                raise ValueError("job cannot be retried")
            if self._has_pending_permit(attempt):
                raise ValueError("active permit")

            exhausted = self._exhausted(sid)
            if event["type"] == "job.closed":
                if previous["state"] not in ("preflight", "running"):
                    raise ValueError("close requires active attempt")
                if not exhausted:
                    raise ValueError("attempts not exhausted")
            elif exhausted:
                raise ValueError("attempts exhausted")

            expected = self._current_seq(sid)
            return self.journal.append(event, expected=expected)
