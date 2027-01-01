"""Bounded host mapping handoff for factory spec 0.2.0.

This library does not parse general YAML, read files, or verify signatures.
validate_local_tree validates the constrained two-file snapshot supplied as an
exact dict[str, bytes] without disk reads. It accepts only restricted single
line JSON flow syntax with no escapes or duplicate keys and does not claim full
YAML or filesystem validation. A trusted external validator may validate raw
factory.yaml (version 0.2.0 and its entire tree), reject duplicates, symlinks
and bad paths, and return an Attestation with the exact immutable tree digest,
version and stable worker identity. The host must verify host_authorization
signature and expiry before use.

It builds one approved protocol create per handoff. Cancellation and follow use
the same actor. Every command revalidates the attestation against the
immutable HostSelection. TeamAPI.request performs live authentication and
project and actor authorization. The host must serialize access to each
handoff; concurrent use is not supported. No network, retries, prompts, shell
or effects.
"""

import hashlib
import json
import re

__all__ = ["FactorySpecError", "Attestation", "HostSelection", "HostHandoff",
           "validate_local_tree"]

_VERSION = "0.2.0"
_MAX_INT = 2**53 - 1
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_AUTH = re.compile(r"[A-Za-z0-9._~+/=:-]{1,4096}\Z")
_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}\Z")
_WORKER_PATH = re.compile(
    r"workers/([A-Za-z0-9][A-Za-z0-9_-]{0,62})/worker\.md\Z")
_ROOT_MAX = 4096
_WORKER_MAX = 65536
_FACTORY_KEYS = frozenset(("schemaVersion", "name", "repositories",
                           "workerDefaults"))
_REPO_KEYS = frozenset(("owner", "name"))
_DEFAULT_KEYS = frozenset(("model",))
_WORKER_PREFIX = b"---\n{\"workerRole\":\"foreman\"}\n---\n"
_WORKER_BODY = re.compile(rb"[\n ]*[\x21-\x7e][\n\x20-\x7e]*\Z")
_DOMAIN = b"factory-spec/0.2.0/local-tree\0"


class FactorySpecError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _require(condition, code="invalid"):
    if not condition:
        raise FactorySpecError(code)


def _is_id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _is_uint(value):
    return type(value) is int and 0 <= value <= _MAX_INT


def _is_text(value):
    return (type(value) is str and len(value) <= 8192 and value.strip()
            and all(c.isprintable() or c in "\n\t" for c in value))


def _is_auth(value):
    return type(value) is str and _AUTH.fullmatch(value) is not None


def _require_id(value, code="invalid"):
    _require(_is_id(value), code)


def _is_slug(value):
    return type(value) is str and _SLUG.fullmatch(value) is not None


def _parse_root(data):
    body = data[:-1] if data.endswith(b"\n") else data
    _require(bool(body), "syntax")
    _require(b"\n" not in body, "syntax")
    _require(all(0x20 <= byte <= 0x7E for byte in body), "syntax")
    _require(b"\\" not in body, "escape")

    def pairs(items):
        result = {}
        for key, value in items:
            _require(key not in result, "duplicate")
            result[key] = value
        return result

    def constant(value):
        raise FactorySpecError("constant")

    try:
        return json.loads(body.decode("ascii"), object_pairs_hook=pairs,
                          parse_constant=constant)
    except FactorySpecError:
        raise
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise FactorySpecError("syntax") from None


def _validate_factory(value):
    _require(type(value) is dict and set(value) == _FACTORY_KEYS, "shape")
    _require(value["schemaVersion"] == _VERSION, "version")
    _require(_is_slug(value["name"]), "name")
    repositories = value["repositories"]
    _require(type(repositories) is list and len(repositories) == 1,
             "repository")
    repository = repositories[0]
    _require(type(repository) is dict and set(repository) == _REPO_KEYS,
             "repository")
    _require(_is_slug(repository["owner"]), "owner")
    _require(_is_slug(repository["name"]), "repository")
    defaults = value["workerDefaults"]
    _require(type(defaults) is dict and set(defaults) == _DEFAULT_KEYS,
             "defaults")
    _require(_is_slug(defaults["model"]), "model")


def _validate_worker(data):
    _require(data.startswith(_WORKER_PREFIX), "worker")
    _require(_WORKER_BODY.match(data, len(_WORKER_PREFIX)) is not None, "body")


def _length_field(data):
    return len(data).to_bytes(8, "big")


def _tree_digest(root_path, root, worker_path, worker):
    digest = hashlib.sha256()
    digest.update(_length_field(_DOMAIN))
    digest.update(_DOMAIN)
    for path, data in ((root_path, root), (worker_path, worker)):
        encoded = path.encode("ascii")
        digest.update(_length_field(encoded))
        digest.update(encoded)
        digest.update(_length_field(data))
        digest.update(data)
    return digest.hexdigest()


def validate_local_tree(files):
    """Validate the constrained two-file snapshot without disk reads."""
    _require(type(files) is dict, "files")
    _require(len(files) == 2, "files")
    _require(all(type(key) is str for key in files), "files")
    _require("factory.yaml" in files, "files")
    worker_path = next(key for key in files if key != "factory.yaml")
    match = _WORKER_PATH.fullmatch(worker_path)
    _require(match is not None, "path")
    worker = match.group(1)
    root = files["factory.yaml"]
    worker_data = files[worker_path]
    _require(type(root) is bytes, "files")
    _require(type(worker_data) is bytes, "files")
    _require(len(root) <= _ROOT_MAX, "size")
    _require(len(worker_data) <= _WORKER_MAX, "size")
    _validate_factory(_parse_root(root))
    _validate_worker(worker_data)
    digest = _tree_digest("factory.yaml", root, worker_path, worker_data)
    return Attestation(_VERSION, digest, worker)


def _selection_id(schema_version, tree_digest, worker, queue_owner, project,
                  actor, host_authorization):
    parts = {
        "schema_version": schema_version,
        "tree_digest": tree_digest,
        "worker": worker,
        "queue_owner": queue_owner,
        "project": project,
        "actor": actor,
        "host_authorization": host_authorization,
    }
    payload = json.dumps(parts, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=True)
    return "sel-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


class Attestation:
    __slots__ = ("schema_version", "tree_digest", "worker")

    def __init__(self, schema_version, tree_digest, worker):
        _require(schema_version == _VERSION, "version")
        _require(type(tree_digest) is str and _DIGEST.fullmatch(tree_digest),
                 "digest")
        _require_id(worker, "worker")
        object.__setattr__(self, "schema_version", schema_version)
        object.__setattr__(self, "tree_digest", tree_digest)
        object.__setattr__(self, "worker", worker)

    def __setattr__(self, name, value):
        raise AttributeError("Attestation is immutable")

    def __delattr__(self, name):
        raise AttributeError("Attestation is immutable")


class HostSelection:
    __slots__ = ("schema_version", "tree_digest", "worker", "queue_owner",
                 "project", "actor", "host_authorization", "id")

    def __init__(self, *, schema_version, tree_digest, worker, queue_owner,
                 project, actor, host_authorization):
        _require(schema_version == _VERSION, "version")
        _require(type(tree_digest) is str and _DIGEST.fullmatch(tree_digest),
                 "digest")
        _require_id(worker, "worker")
        _require_id(queue_owner, "queue")
        _require_id(project, "project")
        _require_id(actor, "actor")
        _require(_is_auth(host_authorization), "auth")
        ident = _selection_id(schema_version, tree_digest, worker, queue_owner,
                              project, actor, host_authorization)
        object.__setattr__(self, "schema_version", schema_version)
        object.__setattr__(self, "tree_digest", tree_digest)
        object.__setattr__(self, "worker", worker)
        object.__setattr__(self, "queue_owner", queue_owner)
        object.__setattr__(self, "project", project)
        object.__setattr__(self, "actor", actor)
        object.__setattr__(self, "host_authorization", host_authorization)
        object.__setattr__(self, "id", ident)

    def __setattr__(self, name, value):
        raise AttributeError("HostSelection is immutable")

    def __delattr__(self, name):
        raise AttributeError("HostSelection is immutable")


def _encode(record):
    try:
        return (json.dumps(record, sort_keys=True, separators=(",", ":"))
                + "\n").encode("utf-8")
    except (TypeError, ValueError):
        raise FactorySpecError("invalid") from None


class HostHandoff:
    __slots__ = ("_tenant", "_queue_owner", "_selection", "_validate",
                 "_tree_source", "_create_fingerprint", "_api", "_authorize")

    def __init__(self, *, tenant, queue_owner, actor, project,
                 host_authorization, validate, tree_source, api, authorize):
        _require_id(tenant, "tenant")
        _require_id(queue_owner, "queue")
        _require_id(actor, "actor")
        _require_id(project, "project")
        _require(_is_auth(host_authorization), "auth")
        _require(callable(validate), "validator")
        _require(callable(authorize), "authorizer")
        result = validate(tree_source)
        _require(type(result) is Attestation, "attestation")
        selection = HostSelection(
            schema_version=result.schema_version,
            tree_digest=result.tree_digest,
            worker=result.worker,
            queue_owner=queue_owner,
            project=project,
            actor=actor,
            host_authorization=host_authorization,
        )
        self._tenant = tenant
        self._queue_owner = queue_owner
        self._selection = selection
        self._validate = validate
        self._tree_source = tree_source
        self._create_fingerprint = None
        self._api = api
        self._authorize = authorize

    @property
    def selection(self):
        return self._selection

    def _revalidate(self):
        result = self._validate(self._tree_source)
        _require(type(result) is Attestation, "attestation")
        selection = self._selection
        _require(selection.queue_owner == self._queue_owner, "queue")
        _require(result.schema_version == selection.schema_version, "version")
        _require(result.tree_digest == selection.tree_digest, "digest")
        _require(result.worker == selection.worker, "worker")

    def _call(self, api, credential, record):
        _require(api is self._api, "api")
        _require(callable(getattr(api, "request", None)), "api")
        line = _encode(record)
        _require(self._authorize(self._tenant, self._selection,
                                 record["action"], line) is True,
                 "authorize")
        return api.request(credential, self._tenant,
                           self._selection.project, line)

    def create(self, api, credential, *, object_id, idempotency_key,
               objective, origin_ref):
        self._revalidate()
        _require_id(object_id)
        _require_id(idempotency_key)
        _require_id(origin_ref)
        _require(_is_text(objective), "objective")
        selection = self._selection
        fingerprint = (object_id, idempotency_key, objective, origin_ref)
        if self._create_fingerprint is not None:
            _require(self._create_fingerprint == fingerprint, "conflict")
        else:
            self._create_fingerprint = fingerprint
        record = {
            "v": 1,
            "project_id": selection.project,
            "action": "create",
            "actor": selection.actor,
            "object_id": object_id,
            "idempotency_key": idempotency_key,
            "expected_revision": 0,
            "objective": objective,
            "origin_ref": origin_ref,
            "selection": selection.id,
        }
        receipt = self._call(api, credential, record)
        _require(type(receipt) is str and _ID.fullmatch(receipt) is not None,
                 "receipt")
        return receipt

    def cancel(self, api, credential, *, object_id, expected_revision,
               idempotency_key):
        self._revalidate()
        _require_id(object_id)
        _require(self._create_fingerprint is not None and
                 object_id == self._create_fingerprint[0], "object")
        _require_id(idempotency_key)
        _require(_is_uint(expected_revision) and expected_revision > 0,
                 "revision")
        selection = self._selection
        record = {
            "v": 1,
            "project_id": selection.project,
            "action": "cancel",
            "actor": selection.actor,
            "object_id": object_id,
            "idempotency_key": idempotency_key,
            "expected_revision": expected_revision,
        }
        receipt = self._call(api, credential, record)
        _require(type(receipt) is str and _ID.fullmatch(receipt) is not None,
                 "receipt")
        return receipt

    def follow(self, api, credential, *, object_id, cursor):
        self._revalidate()
        _require_id(object_id)
        _require(self._create_fingerprint is not None and
                 object_id == self._create_fingerprint[0], "object")
        _require(_is_uint(cursor), "cursor")
        selection = self._selection
        record = {
            "v": 1,
            "project_id": selection.project,
            "action": "follow",
            "actor": selection.actor,
            "object_id": object_id,
            "cursor": cursor,
        }
        return self._call(api, credential, record)
