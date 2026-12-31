import time
from collections import namedtuple

from .protocol import _id

Question = namedtuple(
    'Question',
    ['scope', 'actor', 'phase', 'purpose', 'id', 'field', 'choices', 'expires'],
)
Permit = namedtuple('Permit', ['scope', 'actor', 'attempt', 'facts', 'expires'])

_PURPOSE = 'resolve'


def _scope_tuple(scope):
    if isinstance(scope, tuple):
        return scope
    try:
        return tuple(scope)
    except TypeError:
        raise ValueError('invalid scope')


def _validate_scope_tuple(scope):
    if len(scope) != 7:
        raise ValueError('invalid scope')
    project, job, revision, base, selection, policy, operation = scope
    if type(revision) is not int or revision <= 0:
        raise ValueError('invalid revision')
    for ident in (project, job, base, selection, policy, operation):
        if not _id(ident):
            raise ValueError('invalid identifier')


class Preflight:
    def __init__(self, scope, actor, catalog, authorize, drop):
        if not isinstance(scope, tuple):
            raise ValueError('invalid scope')
        _validate_scope_tuple(scope)
        if not _id(actor):
            raise ValueError('invalid identifier')
        if not isinstance(catalog, dict) or not catalog:
            raise ValueError('invalid catalog')
        copied = {}
        for field, choices in catalog.items():
            if not _id(field):
                raise ValueError('invalid field')
            if not (isinstance(choices, tuple) and len(choices) > 0):
                raise ValueError('invalid choices')
            for choice in choices:
                if not _id(choice):
                    raise ValueError('invalid choice')
            copied[field] = tuple(choices)
        if not callable(authorize) or not callable(drop):
            raise ValueError('invalid callables')
        self._scope = tuple(scope)
        self._actor = actor
        self._catalog = copied
        self._authorize = authorize
        self._drop = drop
        self._pending = None
        self._permit = None
        self._active_attempt = None
        self._answers = {}
        self._answered = {}
        self._used = set()
        self._late = set()
        self._terminal = False

    def _same_scope(self, scope):
        try:
            candidate = _scope_tuple(scope)
            _validate_scope_tuple(candidate)
        except ValueError:
            return False
        return candidate == self._scope

    def _authorized(self, attempt):
        try:
            return self._authorize(self._scope, self._actor, attempt) is True
        except Exception:
            return False

    def _drop_active(self):
        attempt = self._active_attempt
        self._active_attempt = None
        if attempt is not None:
            self._drop(attempt)

    def _fail_closed(self, attempt=None):
        self._terminal = True
        self._permit = None
        self._pending = None
        self._answers.clear()
        self._late.clear()
        active = self._active_attempt
        self._active_attempt = None
        if active is not None:
            self._drop(active)
        elif attempt is not None:
            self._drop(attempt)

    def _expiry_min(self, expires, now):
        effective = expires
        for _field, (_value, answer_expires) in self._answers.items():
            if now < answer_expires < effective:
                effective = answer_expires
        return effective

    def _first_missing(self, facts):
        for field in self._catalog:
            if field not in facts:
                return field
        return None

    def _validate_facts(self, facts):
        for field, value in facts.items():
            if field not in self._catalog:
                raise ValueError('invalid fact field')
            if value not in self._catalog[field]:
                raise ValueError('invalid fact value')

    def start(self, scope, attempt, facts, expires):
        if not self._same_scope(scope):
            if not self._terminal:
                self._fail_closed()
            raise ValueError('scope drift')
        if self._terminal:
            raise RuntimeError('terminal')
        if (
            self._pending is not None
            or self._permit is not None
            or self._active_attempt is not None
        ):
            raise RuntimeError('busy')
        if not _id(attempt):
            raise ValueError('invalid attempt')
        if attempt in self._used:
            raise ValueError('attempt reused')
        if type(expires) is not int or expires <= 0:
            raise ValueError('invalid expires')
        now = time.time()
        if expires <= now:
            self._fail_closed(attempt)
            raise ValueError('already expired')
        if not isinstance(facts, dict):
            raise ValueError('invalid facts')
        self._validate_facts(facts)
        if not self._authorized(attempt):
            self._fail_closed(attempt)
            raise PermissionError('authorization failed')
        self._used.add(attempt)
        self._active_attempt = attempt
        for field in list(self._answers):
            if self._answers[field][1] <= now:
                del self._answers[field]
        merged = dict(facts)
        for field, (value, _ex) in self._answers.items():
            if field in merged:
                if merged[field] != value:
                    self._fail_closed()
                    raise ValueError('inconsistent fact')
            else:
                merged[field] = value
        for field in self._late:
            merged.pop(field, None)
        missing = self._first_missing(merged)
        if missing is not None:
            self._permit = None
            try:
                self._drop_active()
            except Exception:
                self._fail_closed()
                raise
            self._pending = Question(
                self._scope,
                self._actor,
                'preflight',
                _PURPOSE,
                attempt,
                missing,
                self._catalog[missing],
                expires,
            )
            return self._pending
        effective = self._expiry_min(expires, now)
        if effective <= now:
            self._fail_closed()
            raise ValueError('expired')
        ordered = tuple(
            sorted((field, merged[field]) for field in self._catalog if field in merged)
        )
        self._permit = Permit(
            self._scope, self._actor, attempt, ordered, effective
        )
        return self._permit

    def answer(self, scope, actor, purpose, question_id, value):
        if not self._same_scope(scope):
            if not self._terminal:
                self._fail_closed()
            raise ValueError('scope drift')
        if actor != self._actor:
            raise PermissionError('actor mismatch')
        if purpose != _PURPOSE:
            raise ValueError('invalid purpose')
        if question_id in self._answered:
            if self._answered[question_id] == value:
                return False
            self._fail_closed()
            raise ValueError('conflict')
        if self._terminal:
            raise RuntimeError('terminal')
        if self._pending is None or question_id != self._pending.id:
            raise KeyError('no such question')
        question = self._pending
        now = time.time()
        if now >= question.expires:
            self._fail_closed()
            raise ValueError('expired')
        if value not in self._catalog[question.field]:
            raise ValueError('invalid value')
        self._answers[question.field] = (value, question.expires)
        self._answered[question_id] = value
        self._late.discard(question.field)
        self._pending = None
        return True

    def check(self, scope, permit):
        if not self._same_scope(scope):
            if not self._terminal:
                self._fail_closed()
            return False
        if self._terminal:
            return False
        if self._permit is None or not isinstance(permit, Permit):
            return False
        if permit != self._permit:
            return False
        now = time.time()
        if now >= self._permit.expires:
            self._fail_closed()
            return False
        for _field, (_value, answer_expires) in self._answers.items():
            if answer_expires <= now:
                self._fail_closed()
                return False
        if not self._authorized(self._permit.attempt):
            self._fail_closed()
            return False
        return True

    def late(self, field):
        if field not in self._catalog:
            raise ValueError('invalid field')
        if self._terminal:
            return
        self._permit = None
        self._pending = None
        self._answers.pop(field, None)
        self._late.add(field)
        try:
            self._drop_active()
        except Exception:
            self._fail_closed()
            raise

    def cancel(self):
        if self._terminal:
            return
        self._fail_closed()
