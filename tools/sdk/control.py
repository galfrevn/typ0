"""Additive v1 control client with an immutable context.

Stateless transport adapter over protocol v1. No network I/O, no retries,
no execution claims. The caller supplies a synchronous transport callable
matching TeamAPI.request: (line: bytes) -> receipt or reply.
"""

import json

from ..factory import protocol

__all__ = ["ControlClient", "FollowPage"]


_V1_CAPABILITIES = frozenset({"v1", "control", "event", "job"})
_REQUIRED_CAPABILITIES = frozenset({"v1", "control"})
_MUTATION_ACTIONS = frozenset({
    "create",
    "pause",
    "answer",
    "resume",
    "cancel",
    "retry",
    "approve_publication",
    "revoke",
})
_MAX_FOLLOW_EVENTS = 512


def _encode_event(event):
    try:
        return (json.dumps(event, sort_keys=True, separators=(",", ":"))
                + "\n").encode("utf-8")
    except (TypeError, ValueError):
        raise protocol.ProtocolError("invalid") from None


class FollowPage:
    """Immutable result of one bounded follow call."""

    __slots__ = ("_events", "_cursor", "_anchor_event")

    def __init__(self, events, cursor, anchor_event):
        object.__setattr__(
            self, "_events", tuple(dict(event) for event in events),
        )
        object.__setattr__(self, "_cursor", cursor)
        object.__setattr__(
            self, "_anchor_event",
            None if anchor_event is None else dict(anchor_event),
        )

    @classmethod
    def _from_validated(cls, events, cursor, anchor_event):
        page = object.__new__(cls)
        object.__setattr__(page, "_events", events)
        object.__setattr__(page, "_cursor", cursor)
        object.__setattr__(page, "_anchor_event", anchor_event)
        return page

    @property
    def events(self):
        return tuple(dict(event) for event in self._events)

    @property
    def cursor(self):
        return self._cursor

    @property
    def anchor_event(self):
        if self._anchor_event is None:
            return None
        return dict(self._anchor_event)

    def __setattr__(self, name, value):
        raise AttributeError("FollowPage is immutable")

    def __delattr__(self, name):
        raise AttributeError("FollowPage is immutable")


class ControlClient:
    """Immutable v1 control client bound to one actor and project."""

    __slots__ = ("_transport", "_actor", "_project",
                 "_capabilities", "_actions")

    def __init__(self, transport, actor, project, capabilities, actions):
        if not callable(transport):
            raise protocol.ProtocolError("invalid")
        if not protocol._id(actor):
            raise protocol.ProtocolError("invalid")
        if not protocol._id(project):
            raise protocol.ProtocolError("invalid")
        if type(capabilities) is not frozenset:
            raise protocol.ProtocolError("invalid")
        if not (capabilities <= _V1_CAPABILITIES
                and _REQUIRED_CAPABILITIES <= capabilities):
            raise protocol.ProtocolError("unsupported")
        if type(actions) is not frozenset:
            raise protocol.ProtocolError("invalid")
        if not all(type(action) is str for action in actions):
            raise protocol.ProtocolError("invalid")
        if not actions <= _MUTATION_ACTIONS:
            raise protocol.ProtocolError("unsupported")
        object.__setattr__(self, "_transport", transport)
        object.__setattr__(self, "_actor", actor)
        object.__setattr__(self, "_project", project)
        object.__setattr__(self, "_capabilities", capabilities)
        object.__setattr__(self, "_actions", actions)

    def __setattr__(self, name, value):
        raise AttributeError("ControlClient is immutable")

    def __delattr__(self, name):
        raise AttributeError("ControlClient is immutable")

    @property
    def actor(self):
        return self._actor

    @property
    def project(self):
        return self._project

    @property
    def capabilities(self):
        return self._capabilities

    @property
    def actions(self):
        return self._actions

    def _send(self, record):
        try:
            line = (json.dumps(record, sort_keys=True, separators=(",", ":"))
                    + "\n").encode("utf-8")
        except (TypeError, ValueError):
            raise protocol.ProtocolError("invalid") from None
        protocol.decode(line, "control")
        return self._transport(line)

    def _mutate(self, action, object_id, expected_revision, idempotency_key,
                fields=None):
        if action not in self._actions:
            raise protocol.ProtocolError("unsupported")
        if not protocol._id(object_id):
            raise protocol.ProtocolError("invalid")
        if not protocol._uint(expected_revision):
            raise protocol.ProtocolError("invalid")
        if not protocol._id(idempotency_key):
            raise protocol.ProtocolError("invalid")
        if action == "create":
            if expected_revision != 0:
                raise protocol.ProtocolError("invalid")
        elif expected_revision == 0:
            raise protocol.ProtocolError("invalid")
        record = {
            "v": 1,
            "project_id": self._project,
            "action": action,
            "actor": self._actor,
            "object_id": object_id,
            "idempotency_key": idempotency_key,
            "expected_revision": expected_revision,
        }
        if fields:
            record.update(fields)
        receipt = self._send(record)
        if type(receipt) is not str or not protocol._id(receipt):
            raise protocol.ProtocolError("invalid")
        return receipt

    def create(self, *, object_id, idempotency_key, objective, origin_ref,
               selection):
        return self._mutate(
            "create", object_id, 0, idempotency_key,
            fields={
                "objective": objective,
                "origin_ref": origin_ref,
                "selection": selection,
            },
        )

    def cancel(self, *, object_id, expected_revision, idempotency_key):
        return self._mutate("cancel", object_id, expected_revision,
                            idempotency_key)

    def pause(self, *, object_id, expected_revision, idempotency_key):
        return self._mutate("pause", object_id, expected_revision,
                            idempotency_key)

    def resume(self, *, object_id, expected_revision, idempotency_key):
        return self._mutate("resume", object_id, expected_revision,
                            idempotency_key)

    def retry(self, *, object_id, expected_revision, idempotency_key):
        return self._mutate("retry", object_id, expected_revision,
                            idempotency_key)

    def answer(self, *, object_id, expected_revision, idempotency_key,
               question_id, choice):
        return self._mutate(
            "answer", object_id, expected_revision, idempotency_key,
            fields={"question_id": question_id, "choice": choice},
        )

    def approve_publication(self, *, object_id, expected_revision,
                            idempotency_key, base_tree, candidate_tree,
                            destination):
        return self._mutate(
            "approve_publication", object_id, expected_revision,
            idempotency_key,
            fields={
                "base_tree": base_tree,
                "candidate_tree": candidate_tree,
                "destination": destination,
            },
        )

    def revoke(self, *, object_id, expected_revision, idempotency_key,
               decision_id):
        return self._mutate(
            "revoke", object_id, expected_revision, idempotency_key,
            fields={"decision_id": decision_id},
        )

    def get(self, object_id):
        if "job" not in self._capabilities:
            raise protocol.ProtocolError("unsupported")
        if not protocol._id(object_id):
            raise protocol.ProtocolError("invalid")
        record = {
            "v": 1,
            "project_id": self._project,
            "action": "get",
            "actor": self._actor,
            "object_id": object_id,
        }
        response = self._send(record)
        if response is None:
            return None
        if type(response) is not dict:
            raise protocol.ProtocolError("invalid")
        if set(response.keys()) != {"event", "records"}:
            raise protocol.ProtocolError("invalid")
        event = protocol.decode(_encode_event(response["event"]))
        if (event["project_id"] != self._project
                or event["stream_kind"] != "job"
                or event["stream_id"] != object_id):
            raise protocol.ProtocolError("scope")
        records = response["records"]
        if type(records) is not dict:
            raise protocol.ProtocolError("invalid")
        allowed = {
            "job", "attempt", "candidate", "verdict", "decision", "delivery",
        }
        for kind, item in records.items():
            if kind not in allowed:
                raise protocol.ProtocolError("unsupported")
            protocol.validate(item, kind)
            if item["project_id"] != self._project:
                raise protocol.ProtocolError("scope")
            if "job_id" in item and item["job_id"] != event["job_id"]:
                raise protocol.ProtocolError("scope")
            if ("job_revision" in item
                    and item["job_revision"] != event["job_revision"]):
                raise protocol.ProtocolError("scope")
            if "attempt_id" in item:
                if (event.get("attempt_id") is None
                        or item["attempt_id"] != event["attempt_id"]):
                    raise protocol.ProtocolError("scope")
        return response

    def follow(self, object_id, cursor, anchor_event=None):
        if not ({"job", "event"} <= self._capabilities):
            raise protocol.ProtocolError("unsupported")
        if not protocol._id(object_id):
            raise protocol.ProtocolError("invalid")
        if not protocol._uint(cursor):
            raise protocol.ProtocolError("invalid")
        if cursor == 0:
            if anchor_event is not None:
                raise protocol.ProtocolError("invalid")
            anchor_snapshot = None
        else:
            anchor_snapshot = protocol.Cursor._snapshot_event(anchor_event)
            protocol.validate(anchor_snapshot)
            if anchor_snapshot.get("seq") != cursor:
                raise protocol.ProtocolError("invalid")
            if (anchor_snapshot.get("project_id") != self._project
                    or anchor_snapshot.get("stream_kind") != "job"
                    or anchor_snapshot.get("stream_id") != object_id):
                raise protocol.ProtocolError("scope")
        record = {
            "v": 1,
            "project_id": self._project,
            "action": "follow",
            "actor": self._actor,
            "object_id": object_id,
            "cursor": cursor,
        }
        response = self._send(record)
        if type(response) is not dict:
            raise protocol.ProtocolError("invalid")
        if set(response.keys()) != {"events", "cursor"}:
            raise protocol.ProtocolError("invalid")
        events = response["events"]
        new_cursor = response["cursor"]
        if type(events) is not list:
            raise protocol.ProtocolError("invalid")
        if not protocol._uint(new_cursor):
            raise protocol.ProtocolError("invalid")
        if len(events) > _MAX_FOLLOW_EVENTS:
            raise protocol.ProtocolError("limit")
        stream_cursor = protocol.Cursor(
            self._project, "job", object_id, last=anchor_snapshot,
        )
        accepted = []
        for event in events:
            got = stream_cursor.accept_event(event)
            if got is not None:
                accepted.append(got)
        if accepted:
            if accepted[-1]["seq"] != new_cursor:
                raise protocol.ProtocolError("invalid")
            new_anchor = accepted[-1]
        else:
            if new_cursor != cursor:
                raise protocol.ProtocolError("invalid")
            new_anchor = anchor_snapshot
        return FollowPage._from_validated(
            tuple(accepted), new_cursor, new_anchor,
        )
