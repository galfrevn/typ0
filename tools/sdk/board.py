"""Controller-side HTTPS board thread poller. No workers or networking.

Contract:
- BoardPoller(db_path, tenant, project, board_url, thread, principals,
  fetch, verify, team_api, team=None, limit=100, clock=time.time).
  board_url is pinned HTTPS without userinfo, query, or fragment. thread is
  the pinned root message ID. principals maps board principal to TeamAPI actor.
- fetch(board_url, path, query) -> dict is the host-auth transport. It must
  pin HTTPS. This module calls GET /messages/<quoted thread> with limit and
  optional after, and accepts only the envelope keys message, replies,
  cursor, schedules. Replies are opaque to this module. Schedules are unused.
- verify(board_url, root, reply) -> dict must return normalized id, root,
  team, principal, text, revision, live. Root and team must match the pins.
  Only live replies from mapped principals are considered.
- poll(job, credential) is explicit. job has job_id, revision, question_id,
  choices, actor, expires_at, and board; aliases id, job_revision, question,
  and allowed_choices are accepted one-for-one. board must equal board_url.
  choices are exact message texts and protocol IDs. actor must be mapped.
  Expiration is exclusive: now must be less than expires_at.
- Matching replies become exact control/answer lines through
  TeamAPI.request(credential, tenant, project, line). The line is validated
  with protocol.decode before submission. Idempotency is SHA-256 bound to
  tenant, project, team, board, thread, and question. Request result is
  ignored; exceptions propagate. An exact ASCII reply of
  answer JOB REVISION QUESTION CHOICE is required; matching text alone grants
  no authorization.
- SQLite stores only SHA-256 keys and digests. Raw text, choices, job fields,
  and credentials are never stored. Hashed intent is persisted before
  TeamAPI.request. Matching pending intent retries are allowed only while
  unexpired; changed intent or a completed mismatch conflicts. Malformed
  TeamAPI receipts are rejected. One decision is accepted per question
  and per message. Exact replay is ignored; changed text, revision, job,
  choice, question, or a second message for the same question conflicts.
- poll returns {pages, verified, submitted, duplicates}. It raises BoardError
  with a short code. Processing is serialized by a lock and SQLite immediate
  transactions. The host must call poll; nothing runs in the background.
- DB file mode is 0600. The host must place it in a private durable directory.

Live certification limitations: this module does not certify transport TLS
pinning, board authentication, envelope pagination or edit visibility,
schedules, live principal mapping, pending-job authority, TeamAPI role or
idempotency behavior, or end-to-end crash recovery. Those require live integration
tests against the deployed hosts and backends.
"""

import hashlib
import json
import os
import re
import sqlite3
import stat
import threading
import time
from contextlib import contextmanager
from urllib.parse import quote, urlsplit

from tools.factory import protocol

__all__ = ["BoardError", "BoardPoller", "BoardThreadFetch"]

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_MAX_PAGES = 1000
_MAX_REPLIES = 10000


class BoardError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _require(condition, code="invalid"):
    if not condition:
        raise BoardError(code)


def _is_id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _pin(value, limit=512):
    return (type(value) is str and 0 < len(value) <= limit
            and value == value.strip() and value.isprintable())


def _posint(value):
    return type(value) is int and value > 0


_DECIMAL = re.compile(r"[1-9][0-9]{0,19}\Z")
_UUID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


def _pos_id(value):
    return type(value) is str and _DECIMAL.fullmatch(value) is not None


def _uuid_key(value):
    return type(value) is str and _UUID.fullmatch(value) is not None


def _https_board(value):
    _require(_pin(value, 2048) and not any(c.isspace() for c in value),
             "board")
    parts = urlsplit(value)
    _require(parts.scheme == "https" and parts.hostname
             and parts.username is None and parts.password is None
             and not parts.query and not parts.fragment, "board")


def _digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=True).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


@contextmanager
def _tx(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    else:
        try:
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise


def _field(job, name, *aliases):
    names = (name,) + aliases
    found = [key for key in names if key in job]
    _require(len(found) == 1, "job")
    return job[found[0]]


def _open_private(path):
    _require(type(path) is str and path and path != ":memory:", "db")
    _require(os.path.isabs(path), "db")
    parent = os.path.dirname(path)
    _require(bool(parent), "db")
    try:
        parent_st = os.lstat(parent)
    except OSError:
        raise BoardError("db") from None
    _require(stat.S_ISDIR(parent_st.st_mode)
             and parent_st.st_uid == os.geteuid()
             and stat.S_IMODE(parent_st.st_mode) == 0o700, "db")
    try:
        file_st = os.lstat(path)
    except FileNotFoundError:
        file_st = None
    except OSError:
        raise BoardError("db") from None
    if file_st is not None:
        _require(stat.S_ISREG(file_st.st_mode), "db")
    _require(hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_NONBLOCK"), "db")
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags, 0o600)
    try:
        opened = os.fstat(fd)
    finally:
        os.close(fd)
    _require(stat.S_ISREG(opened.st_mode) and opened.st_nlink == 1
             and opened.st_uid == os.geteuid()
             and stat.S_IMODE(opened.st_mode) == 0o600, "db")
    db = sqlite3.connect(path, timeout=30.0, isolation_level=None,
                         check_same_thread=False)
    try:
        db.execute("PRAGMA busy_timeout=30000")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        with _tx(db):
            db.execute(
                "CREATE TABLE IF NOT EXISTS decisions ("
                "board_key TEXT NOT NULL,"
                "question_key TEXT NOT NULL,"
                "message_key TEXT NOT NULL,"
                "digest TEXT NOT NULL,"
                "state INTEGER NOT NULL DEFAULT 1,"
                "PRIMARY KEY (board_key, question_key),"
                "UNIQUE (board_key, message_key))")
            columns = {row[1] for row in db.execute(
                "PRAGMA table_info(decisions)")}
            if "state" not in columns:
                db.execute(
                    "ALTER TABLE decisions "
                    "ADD COLUMN state INTEGER NOT NULL DEFAULT 1")
    except BaseException:
        db.close()
        raise
    return db


class BoardThreadFetch:
    """Pinned thread fetch wrapper.

    Cursor is a watermark. Authenticated fetch and root verification are
    required. Identifiers do not establish identity. Omitting after defaults
    to the pinned root.
    """

    def __init__(self, board_url, thread, thread_key, channel, fetch):
        _https_board(board_url)
        _require(_pos_id(thread), "thread")
        _require(_uuid_key(thread_key), "thread_key")
        _require(_pin(channel), "channel")
        _require(callable(fetch), "fetch")
        self._board = board_url
        self._thread = thread
        self._thread_key = thread_key
        self._channel = channel
        self._fetch = fetch

    def __call__(self, board_url, path, query):
        _require(board_url == self._board, "board")
        expected = "/messages/" + quote(self._thread, safe="")
        _require(path == expected, "path")
        _require(type(query) is dict, "query")
        keys = set(query)
        _require(keys <= {"limit", "after"} and "limit" in keys, "query")
        limit = query["limit"]
        _require(type(limit) is int and 1 <= limit <= 500, "query")
        after = query["after"] if "after" in query else self._thread
        _require(_pos_id(after), "query")
        after_int = int(after)
        _require(after_int >= int(self._thread), "cursor")
        raw = self._fetch(self._board, expected,
                          {"limit": limit, "after": after})
        _require(type(raw) is dict, "envelope")
        _require(set(raw) in ({"message", "replies", "cursor"},
                              {"message", "replies", "cursor",
                               "schedules"}), "envelope")
        message = raw["message"]
        _require(type(message) is dict, "message")
        _require(message.get("id") == self._thread
                 and "re" in message and message["re"] is None
                 and "deleted" in message and message["deleted"] is False
                 and message.get("thread") == self._thread_key
                 and message.get("channel") == self._channel, "message")
        replies = raw["replies"]
        _require(type(replies) is list and len(replies) <= limit, "replies")
        cursor = raw["cursor"]
        _require(_pos_id(cursor), "cursor")
        cursor_int = int(cursor)
        _require(cursor_int >= after_int, "cursor")
        last_int = None
        for reply in replies:
            _require(type(reply) is dict, "reply")
            rid = reply.get("id")
            _require(_pos_id(rid), "reply")
            _require(reply.get("re") == self._thread
                     and reply.get("thread") == self._thread_key
                     and reply.get("channel") == self._channel, "reply")
            rid_int = int(rid)
            _require(rid_int > after_int, "order")
            if last_int is not None:
                _require(rid_int > last_int, "order")
            last_int = rid_int
        _require(last_int is None or cursor_int >= last_int, "cursor")
        cursor = replies[-1]["id"] if replies else None
        return {"message": message, "replies": replies,
                "cursor": cursor,
                "schedules": raw.get("schedules")}


class BoardPoller:
    def __init__(self, *, db_path, tenant, project, board_url, thread,
                 principals, fetch, verify, team_api, team=None, limit=100,
                 clock=time.time):
        _require(_is_id(tenant) and _is_id(project), "config")
        _require(type(team_api) is not None
                 and callable(getattr(team_api, "request", None)), "config")
        _require(callable(fetch) and callable(verify) and callable(clock),
                 "config")
        _https_board(board_url)
        _require(_pin(thread), "thread")
        _require(team is None or _pin(team), "team")
        team = tenant if team is None else team
        _require(type(principals) is dict and principals, "principals")
        mapping = {}
        for principal, actor in principals.items():
            _require(_pin(principal) and _is_id(actor), "principals")
            mapping[principal] = actor
        _require(len(set(mapping.values())) == len(mapping), "principals")
        _require(type(limit) is int and 1 <= limit <= 1000, "limit")

        self._tenant = tenant
        self._project = project
        self._team = team
        self._board = board_url
        self._thread = thread
        self._principals = mapping
        self._actors = set(mapping.values())
        self._fetch = fetch
        self._verify = verify
        self._team_api = team_api
        self._limit = limit
        self._clock = clock
        self._lock = threading.RLock()
        self._closed = False
        self._board_key = _digest({
            "tenant": tenant, "project": project, "team": team,
            "board": board_url, "thread": thread})
        self._db = _open_private(db_path)

    def close(self):
        with self._lock:
            if not self._closed:
                self._db.close()
                self._closed = True

    def _now(self):
        now = self._clock()
        _require(type(now) in (int, float) and now >= 0, "clock")
        return int(now)

    def _job(self, job):
        _require(type(job) is dict, "job")
        job_id = _field(job, "job_id", "id")
        revision = _field(job, "revision", "job_revision")
        question = _field(job, "question_id", "question")
        choices = _field(job, "choices", "allowed_choices")
        actor = job.get("actor") if "actor" in job else None
        expires = job.get("expires_at") if "expires_at" in job else None
        board = job.get("board") if "board" in job else None
        _require(_is_id(job_id) and _posint(revision)
                 and _is_id(question) and _is_id(actor)
                 and _posint(expires) and type(choices) in (list, tuple),
                 "job")
        _require(1 <= len(choices) <= 128
                 and all(map(_is_id, choices))
                 and len(set(choices)) == len(choices), "job")
        _require(board == self._board, "job")
        _require(actor in self._actors, "job")
        _require(self._now() < expires, "expired")
        return job_id, revision, question, tuple(choices), actor, expires

    def _envelope(self, value):
        _require(type(value) is dict, "envelope")
        _require(set(value) == {"message", "replies", "cursor",
                                "schedules"}, "envelope")
        _require(value["message"] is not None, "envelope")
        replies = value["replies"]
        _require(type(replies) is list and len(replies) <= _MAX_REPLIES,
                 "envelope")
        cursor = value["cursor"]
        _require(cursor is None or _pin(cursor, 1024), "envelope")
        return value["message"], replies, cursor

    def _projection(self, raw):
        _require(type(raw) is dict and len(raw) == 7, "projection")
        for key in ("id", "root", "team", "principal", "text",
                    "revision", "live"):
            _require(key in raw, "projection")
        _require(_pin(raw["id"]) and _pin(raw["root"])
                 and _pin(raw["team"]) and _pin(raw["principal"]),
                 "projection")
        _require(type(raw["text"]) is str and len(raw["text"]) <= 8192,
                 "projection")
        _require(_posint(raw["revision"])
                 and type(raw["live"]) is bool, "projection")
        _require(raw["root"] == self._thread
                 and raw["team"] == self._team, "scope")
        return raw

    def _choice(self, text, job_id, revision, question, choices):
        if type(text) is not str or not text.isascii():
            return None
        parts = text.split(" ")
        if len(parts) != 5 or parts[0] != "answer":
            return None
        if (parts[1] != job_id or parts[2] != str(revision)
                or parts[3] != question):
            return None
        if parts[4] not in choices:
            return None
        return parts[4]

    def _line(self, job_id, revision, question, choice, actor, idem):
        record = {
            "v": 1,
            "project_id": self._project,
            "action": "answer",
            "actor": actor,
            "object_id": job_id,
            "idempotency_key": idem,
            "expected_revision": revision,
            "question_id": question,
            "choice": choice,
        }
        line = (json.dumps(record, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=True).encode("ascii") + b"\n")
        protocol.decode(line, "control")
        return line

    def _idempotency(self, question):
        return "a" + hashlib.sha256(
            (self._board_key + "\0" + question).encode("ascii")
        ).hexdigest()

    def _record(self, credential, job_id, revision, question, choices,
                actor, expires, projection, choice):
        _require(projection["live"] is True, "scope")
        _require(projection["root"] == self._thread
                 and projection["team"] == self._team, "scope")
        _require(self._principals.get(projection["principal"]) == actor,
                 "scope")
        _require(choice in choices, "scope")
        text = projection["text"]
        _require(self._choice(text, job_id, revision, question,
                              choices) == choice, "scope")
        message_key = _digest({"board": self._board_key,
                               "message": projection["id"]})
        question_key = _digest({"board": self._board_key,
                                "question": question})
        decision = {
            "board": self._board_key,
            "message": projection["id"],
            "message_revision": projection["revision"],
            "message_text": hashlib.sha256(
                text.encode("utf-8")).hexdigest(),
            "job": job_id,
            "revision": revision,
            "question": question,
            "choices": sorted(choices),
            "actor": actor,
            "principal": projection["principal"],
            "team": projection["team"],
            "expires_at": expires,
            "choice": choice,
        }
        decision_digest = _digest(decision)
        idem = self._idempotency(question)
        _require(_is_id(idem), "idempotency")
        line = self._line(job_id, revision, question, choice, actor, idem)
        db = self._db
        try:
            with _tx(db):
                row = db.execute(
                    "SELECT message_key, digest, state FROM decisions "
                    "WHERE board_key=? AND question_key=?",
                    (self._board_key, question_key)).fetchone()
                if row is not None:
                    if row[0] != message_key or row[1] != decision_digest:
                        raise BoardError("conflict")
                    if row[2] == 1:
                        return False
                    _require(row[2] == 0, "db")
                else:
                    row = db.execute(
                        "SELECT question_key FROM decisions "
                        "WHERE board_key=? AND message_key=?",
                        (self._board_key, message_key)).fetchone()
                    if row is not None:
                        raise BoardError("conflict")
                    _require(self._now() < expires, "expired")
                    db.execute(
                        "INSERT INTO decisions "
                        "(board_key, question_key, message_key, digest, "
                        "state) VALUES (?, ?, ?, ?, 0)",
                        (self._board_key, question_key, message_key,
                         decision_digest))
            with _tx(db):
                row = db.execute(
                    "SELECT message_key, digest, state FROM decisions "
                    "WHERE board_key=? AND question_key=?",
                    (self._board_key, question_key)).fetchone()
                _require(row is not None, "db")
                _require(row[0] == message_key and row[1] == decision_digest
                         and row[2] in (0, 1), "db")
                if row[2] == 1:
                    return False
                _require(projection["live"] is True, "scope")
                _require(projection["root"] == self._thread
                         and projection["team"] == self._team, "scope")
                _require(self._principals.get(projection["principal"]) == actor,
                         "scope")
                _require(self._now() < expires, "expired")
                receipt = self._team_api.request(
                    credential, self._tenant, self._project, line)
                _require(_is_id(receipt), "receipt")
                cur = db.execute(
                    "UPDATE decisions SET state=1 "
                    "WHERE board_key=? AND question_key=? AND state=0",
                    (self._board_key, question_key))
                _require(cur.rowcount == 1, "conflict")
                return True
        except sqlite3.IntegrityError:
            raise BoardError("conflict") from None

    def poll(self, job, credential):
        with self._lock:
            _require(not self._closed, "closed")
            job_id, revision, question, choices, actor, expires = self._job(job)
            allowed = set(choices)
            path = "/messages/" + quote(self._thread, safe="")
            pages = verified = submitted = duplicates = 0
            after = None
            seen = set()
            while True:
                _require(pages < _MAX_PAGES, "limit")
                query = {"limit": self._limit}
                if after is not None:
                    query["after"] = after
                envelope = self._fetch(self._board, path, query)
                root, replies, cursor = self._envelope(envelope)
                pages += 1
                for reply in replies:
                    projection = self._projection(
                        self._verify(self._board, root, reply))
                    verified += 1
                    if not projection["live"]:
                        continue
                    mapped_actor = self._principals.get(
                        projection["principal"])
                    if mapped_actor is None or mapped_actor != actor:
                        continue
                    choice = self._choice(projection["text"], job_id,
                                          revision, question, allowed)
                    if choice is None:
                        continue
                    added = self._record(
                        credential, job_id, revision, question, choices,
                        actor, expires, projection, choice)
                    if added:
                        submitted += 1
                    else:
                        duplicates += 1
                if cursor is None:
                    break
                _require(cursor != after and cursor not in seen, "cursor")
                seen.add(cursor)
                after = cursor
            return {"pages": pages, "verified": verified,
                    "submitted": submitted, "duplicates": duplicates}
