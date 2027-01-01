"""Project-scoped, ephemeral product facts. Persistence requires separate consent."""

from dataclasses import dataclass
import json

from . import policy, protocol


@dataclass(frozen=True)
class Final:
    """Trusted observer's independent local confirmation or destination reconciliation."""
    project_id: str
    change_id: str
    revision: int
    actor: str
    origin_ref: str
    base_tree: str
    final_tree: str
    fragment: str
    evidence_ref: str
    source: str
    commit_ref: str = None
    pr_ref: str = None


@dataclass(frozen=True)
class Effect:
    kind: str
    fact_id: str
    sample: tuple = None
    withdrawn: tuple = ()


def _check(ok, code="conflict"):
    if not ok:
        raise protocol.ProtocolError(code)


def _confirm(final, change):
    _check(type(final) is Final and type(final.revision) is int, "denied")
    _check(final.source in ("local", "merged"), "denied")
    if final.source == "merged":
        _check(final.commit_ref and final.pr_ref, "denied")
    else:
        _check(final.pr_ref is None, "denied")
    _check(final.base_tree != final.final_tree, "indeterminate")
    _check(all(value == change.get(key) for key, value in vars(final).items() if key != "source"),
           "stale")


def _authorize(project, event, change, scope, grant, epoch, now, revoked):
    protocol.validate(event)
    protocol.validate(change, "product_change")
    _check(event["stream_kind"] == "product" and event["stream_id"] == change["change_id"], "scope")
    _check(event["project_id"] == project == change["project_id"], "scope")
    _check(all(event.get(k) == change.get(k) for k in ("actor", "job_id", "job_revision")), "scope")
    size = sum(len(json.dumps(x, separators=(",", ":"))) + 1 for x in (event, change))
    policy.require(grant, scope, epoch=epoch, now=now, revoked=revoked, limits=policy.Limits(size, 1, 0, 0))
    expected = policy.Scope(project, change["actor"], scope.policy_ref, "review",
                            change["change_id"], change["revision"], "local")
    if scope != expected or grant.grant_id != change["permission_ref"]:
        raise PermissionError("review_denied")
    _check(grant.valid_from <= event["at"] <= now, "stale")


class Product:
    """One serialized writer per project. No raw fragments or learning permissions."""

    def __init__(self, project_id):
        self._project = project_id
        self._events = {}
        self._facts = {}
        self._stream_ids = set()
        self._heads = {}
        self._current = {}
        self._retired = set()
        self._accepted = {}

    @property
    def samples(self):
        return frozenset(self._accepted)

    @property
    def independent_count(self):
        return len({key[1] for key in self._accepted})

    def apply(self, event, change, *, scope, grant, epoch, now, revoked, final=None):
        _authorize(self._project, event, change, scope, grant, epoch, now, revoked)
        kind, fact = event["state"], event["payload_ref"]
        logical, revision = change["change_id"], change["revision"]
        origin = (change["origin_ref"], event["event_id"])
        stream_id = (logical, event["event_id"])
        if origin in self._events:
            _check(self._events[origin] == (event, change))
            return Effect("duplicate", self._facts[fact][0]["payload_ref"])
        _check(len(self._events) < 4096, "limit")
        _check(stream_id not in self._stream_ids)
        seq, last_revision = self._heads.get(logical, (0, 0))
        _check(event["seq"] > seq and revision >= last_revision, "stale")
        _check(event["seq"] == seq + 1 and revision <= last_revision + 1, "gap")
        key = logical, change["fragment"]
        previous = change.get("previous_ref")
        sample = None
        withdrawn = ()
        replaced = None
        if kind == "accepted":
            _confirm(final, change)
        else:
            _check(final is None, "invalid")
        _check(key not in self._retired, "stale")
        if kind == "accepted" and key in self._current:
            existing = self._current[key]
            existing_pair = self._facts[existing]
            old_event, old_change = existing_pair
            if old_event["state"] == "accepted":
                _check(old_change == change and (fact == existing or fact not in self._facts))
                self._record(event, change)
                self._facts.setdefault(fact, existing_pair)
                return Effect("duplicate", existing)
        _check(fact not in self._facts)

        if previous is not None:
            _check(previous in self._facts, "gap")
            prior, before = self._facts[previous]
            prior_key = before["change_id"], before["fragment"]
            _check(prior_key[0] == logical and self._current.get(prior_key) == previous, "stale")
            _check(before["origin_ref"] == change["origin_ref"], "scope")
        if kind == "reviewed":
            _check(event["reason"] in ("approved", "rejected") and previous is None, "invalid")
            _check(key not in self._current)
        elif kind == "accepted":
            _check(previous is not None, "gap")
            _check(prior_key == key and before["revision"] == revision
                   and before["base_tree"] == change["base_tree"]
                   and before.get("pr_ref") == change.get("pr_ref"), "stale")
            _check(prior["state"] == "corrected" or
                   (prior["state"] == "reviewed" and prior["reason"] == "approved"), "denied")
            sample = (self._project, logical, revision, key[1])
        else:
            if kind == "reverted":
                _check(previous is not None, "gap")
                _check(prior_key == key and prior["state"] in ("accepted", "corrected"), "stale")
            else:
                _check(kind == "corrected" and key not in self._current)
            if previous is not None:
                replaced = prior_key
                withdrawn = (previous,)
                if prior["state"] == "accepted":
                    withdrawn += (before["previous_ref"],)

        # Apply only after validating the entire transition.
        if replaced:
            del self._current[replaced]
            self._retired.add(replaced)
            self._accepted.pop((self._project, logical, before["revision"], replaced[1]), None)
        if kind != "reverted":
            self._current[key] = fact
        if sample:
            self._accepted[sample] = fact
        self._facts[fact] = self._record(event, change)
        return Effect(kind, fact, sample, withdrawn)

    def _record(self, event, change):
        pair = event.copy(), change.copy()
        self._events[change["origin_ref"], event["event_id"]] = pair
        self._stream_ids.add((change["change_id"], event["event_id"]))
        self._heads[change["change_id"]] = event["seq"], change["revision"]
        return pair
