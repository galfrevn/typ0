"""Stage and verify payloads offline on POSIX."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Mapping


class BundleError(ValueError):
    """Payload staging or verification failure."""


PROFILES = ("PA0", "PA1", "PA2", "PF0", "PF1", "PT0", "PW0", "PS0")
_LOCAL_REL = "tools/alpha/local.py"
_FACTORY_REL = "tools/alpha/factory.py"
_EXEC_RELS = frozenset({_LOCAL_REL, _FACTORY_REL})
_CORE_PREFIX = "bin/"
_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
_BASE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_CORE_MAX_BYTES = 358400

# Explicit allowlists relative to the repository root. The core is added
# separately as bin/<canonical basename> for every profile.
_FACTORY_COMMON = frozenset({
    "tools/alpha/factory.py",
    "tools/alpha/inspection.py",
    "tools/alpha/terminal.py",
    "tools/factory/authority.py",
    "tools/factory/delivery.py",
    "tools/factory/dispatch.py",
    "tools/factory/evaluator.py",
    "tools/factory/host.py",
    "tools/factory/isolation.py",
    "tools/factory/journal.py",
    "tools/factory/migrate.py",
    "tools/factory/monitor.py",
    "tools/factory/policy.py",
    "tools/factory/preflight.py",
    "tools/factory/protocol.py",
    "tools/factory/resources.py",
    "tools/factory/runner.py",
    "tools/factory/scenarios.py",
    "tools/factory/scheduler.py",
    "tools/factory/service.py",
    "tools/factory/snapshot.py",
    "tools/factory/team.py",
    "tools/factory/trees.py",
    "tools/factory/verdict.py",
    "tools/learning/commands.py",
})

ALLOWLISTS = {
    "PA0": frozenset(),
    "PA1": frozenset({
        "tools/alpha/local.py",
        "tools/alpha/terminal.py",
        "tools/learning/_store.py",
        "tools/learning/capture.py",
        "tools/learning/notices.py",
        "tools/learning/warnings.py",
        "tools/factory/product.py",
        "tools/factory/protocol.py",
        "tools/factory/policy.py",
        "tools/factory/scenarios.py",
    }),
    "PA2": frozenset({
        "tools/alpha/local.py",
        "tools/alpha/terminal.py",
        "tools/learning/recipe.blood",
        "tools/learning/selection.py",
        "tools/learning/_store.py",
        "tools/learning/capture.py",
        "tools/learning/memory.py",
        "tools/learning/versions.py",
        "tools/learning/commands.py",
        "tools/factory/product.py",
        "tools/factory/protocol.py",
        "tools/factory/policy.py",
        "tools/factory/scenarios.py",
    }),
    "PF0": _FACTORY_COMMON,
    "PF1": _FACTORY_COMMON | frozenset({
        "tools/factory/composition.py",
        "tools/factory/product.py",
        "tools/learning/combined.py",
        "tools/learning/memory.py",
        "tools/learning/recipe.blood",
    }),
    "PT0": _FACTORY_COMMON | frozenset({
        "tools/factory/offboard.py",
        "tools/factory/recovery.py",
        "tools/remote/authority.py",
        "tools/remote/runners.py",
    }),
    "PW0": _FACTORY_COMMON | frozenset({
        "tools/factory/console.html",
        "tools/factory/serve.py",
        "tools/factory/web.py",
        "tools/remote/runners.py",
    }),
    "PS0": _FACTORY_COMMON | frozenset({
        "tools/factory/offboard.py",
        "tools/factory/console.html",
        "tools/factory/recovery.py",
        "tools/factory/serve.py",
        "tools/factory/web.py",
        "tools/remote/runners.py",
    }),
}


def allowlist(profile):
    """Return the explicit relative file allowlist for a supported profile."""
    _validate_profile(profile)
    return ALLOWLISTS[profile]


def stage(repo_root, core, target_root, profile, version, platform, arch):
    """
    Stage a fresh payload below a private external target.

    Relative core paths are resolved against repo_root. Returns
    (staged_root, canonical_manifest_bytes). No signing or publishing occurs.
    """
    _require_posix()
    _validate_profile(profile)
    version = _validate_version(version)
    platform = _validate_text("platform", platform)
    arch = _validate_text("arch", arch)

    repo = _canonical_repo(repo_root)
    target = _private_external_target(repo, target_root)
    core_src, core_base = _core_source(repo, core)
    core_rel = _CORE_PREFIX + core_base
    expected_paths = _expected_paths(profile, core_base)

    copy_map = {core_rel: (core_src, 0o700)}
    for rel in ALLOWLISTS[profile]:
        src = _repo_file(repo, rel)
        mode = 0o700 if rel in _EXEC_RELS else 0o600
        copy_map[rel] = (src, mode)

    staged = tempfile.mkdtemp(prefix="payload-", dir=target)
    os.chmod(staged, 0o700)
    try:
        for rel in sorted(copy_map):
            src, mode = copy_map[rel]
            _ensure_parent(staged, rel)
            dst = os.path.join(staged, *rel.split("/"))
            _copy_regular(src, dst, mode)
        entries = _scan_tree(staged, expected_paths, core_rel)
        manifest = _build_manifest(
            profile, version, platform, arch, entries
        )
    except Exception:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    return staged, manifest


def verify(
    root,
    manifest_bytes,
    verifier,
    profile,
    known_versions,
    *,
    platform,
    arch,
    core_base,
):
    """
    Verify an installed tree against a canonical manifest.

    The external verifier callback receives the exact manifest bytes and must
    return True. Raises BundleError on verification, drift, profile, version,
    platform, arch, core, mode, link, stale or extra-file failures. Returns
    True on success.
    """
    _require_posix()
    _validate_profile(profile)
    platform = _validate_text("platform", platform)
    arch = _validate_text("arch", arch)
    core_base = _validate_basename(core_base)
    doc = _load_manifest(manifest_bytes)

    if not callable(verifier):
        raise BundleError("external verifier callback is required")
    try:
        verified = verifier(manifest_bytes)
    except Exception as exc:
        raise BundleError("external verifier callback failed") from exc
    if verified is not True:
        raise BundleError("manifest is not verified")

    if doc["profile"] != profile:
        raise BundleError("profile mismatch")
    if doc["platform"] != platform:
        raise BundleError("platform mismatch")
    if doc["arch"] != arch:
        raise BundleError("arch mismatch")

    allowed = _normalize_known_versions(known_versions, profile)
    version = doc["version"]
    if version not in allowed:
        raise BundleError("unknown or invalid version")

    doc_core_base = _core_base_from_files(doc["files"])
    if doc_core_base != core_base:
        raise BundleError("core basename mismatch")
    core_rel = _CORE_PREFIX + doc_core_base
    expected_paths = _expected_paths(profile, doc_core_base)
    sizes = {f["path"]: f["bytes"] for f in doc["files"]}
    entries = _scan_tree(root, expected_paths, core_rel, sizes)

    actual = _build_manifest(
        profile, version, doc["platform"], doc["arch"], entries
    )
    if actual != manifest_bytes:
        raise BundleError("payload drift detected")
    return True


def _require_posix():
    if os.name != "posix":
        raise BundleError("payload operations require POSIX")


def _validate_profile(profile):
    if profile not in PROFILES:
        raise BundleError("unsupported profile")
    return profile


def _validate_version(version):
    if not isinstance(version, str) or not _VERSION_RE.fullmatch(version):
        raise BundleError("invalid version")
    return version


def _validate_text(name, value):
    if not isinstance(value, str) or not value or value != value.strip():
        raise BundleError("invalid " + name)
    if not value.isascii() or any(ord(c) < 32 or ord(c) > 126 for c in value):
        raise BundleError("invalid " + name)
    return value


def _validate_basename(name):
    if not isinstance(name, str) or not _BASE_RE.fullmatch(name):
        raise BundleError("invalid core basename")
    return name


def _validate_rel(path):
    if not isinstance(path, str) or not path or not path.isascii():
        raise BundleError("invalid manifest path")
    if path.startswith("/") or path.endswith("/") or "\\" in path:
        raise BundleError("invalid manifest path")
    for part in path.split("/"):
        if part in ("", ".", ".."):
            raise BundleError("invalid manifest path")
        if any(ord(c) < 33 or ord(c) > 126 for c in part):
            raise BundleError("invalid manifest path")
    return path


def _canonical(doc):
    text = json.dumps(
        doc, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    return text.encode("ascii")


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise BundleError("duplicate manifest key")
        result[key] = value
    return result


def _load_manifest(data):
    if not isinstance(data, bytes):
        raise BundleError("manifest must be bytes")
    try:
        text = data.decode("ascii")
        doc = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except BundleError:
        raise
    except Exception as exc:
        raise BundleError("invalid manifest encoding or JSON") from exc

    if not isinstance(doc, dict):
        raise BundleError("manifest must be an object")
    if _canonical(doc) != data:
        raise BundleError("manifest bytes are not canonical")
    if set(doc) != {"arch", "files", "platform", "profile", "version"}:
        raise BundleError("invalid manifest fields")

    _validate_profile(doc["profile"])
    _validate_version(doc["version"])
    _validate_text("platform", doc["platform"])
    _validate_text("arch", doc["arch"])

    files = doc["files"]
    if not isinstance(files, list) or not files:
        raise BundleError("manifest files must be a nonempty list")

    seen = set()
    for entry in files:
        if not isinstance(entry, dict):
            raise BundleError("invalid manifest file entry")
        if set(entry) != {"bytes", "mode", "path", "sha256"}:
            raise BundleError("invalid manifest file fields")
        path = _validate_rel(entry["path"])
        if path in seen:
            raise BundleError("duplicate manifest path")
        seen.add(path)
        size = entry["bytes"]
        if type(size) is not int or size < 0:
            raise BundleError("invalid manifest byte count")
        digest = entry["sha256"]
        if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest):
            raise BundleError("invalid manifest sha256")
        mode = entry["mode"]
        if type(mode) is not int or mode not in (0o600, 0o700):
            raise BundleError("invalid manifest mode")
    return doc


def _normalize_known_versions(known, profile):
    if isinstance(known, Mapping):
        if profile not in known:
            raise BundleError("no known versions for profile")
        value = known[profile]
        values = [value] if isinstance(value, str) else value
    elif isinstance(known, str):
        values = [known]
    else:
        values = known

    if isinstance(values, (bytes, bytearray)):
        raise BundleError("invalid known versions")
    try:
        items = list(values)
    except TypeError as exc:
        raise BundleError("invalid known versions") from exc
    if not items:
        raise BundleError("invalid known versions")

    allowed = set()
    for item in items:
        allowed.add(_validate_version(item))
    return allowed


def _canonical_repo(repo_root):
    raw = os.fspath(repo_root)
    if not isinstance(raw, str):
        raise BundleError("invalid repository root")
    root = os.path.realpath(os.path.abspath(raw))
    try:
        st = os.lstat(root)
    except OSError as exc:
        raise BundleError("repository root unavailable") from exc
    if not stat.S_ISDIR(st.st_mode):
        raise BundleError("repository root must be a directory")
    return root


def _private_external_target(repo, target_root):
    raw = os.fspath(target_root)
    if not isinstance(raw, str):
        raise BundleError("invalid target root")
    target = os.path.realpath(os.path.abspath(raw))
    try:
        st = os.lstat(target)
    except OSError as exc:
        raise BundleError("target root unavailable") from exc
    if not stat.S_ISDIR(st.st_mode):
        raise BundleError("target root must be a directory")
    if stat.S_IMODE(st.st_mode) != 0o700:
        raise BundleError("target root must be private with mode 0700")
    if hasattr(os, "geteuid") and st.st_uid != os.geteuid():
        raise BundleError("target root must be owned by the current user")
    repo_rel = repo.lstrip("/")
    depth = len(repo_rel.split("/")) if repo_rel else 0
    if depth == 0:
        raise BundleError("target must be external to the repository")
    parts = target.lstrip("/").split("/")
    ancestor = "/" + "/".join(parts[:depth])
    try:
        same = os.path.samefile(repo, ancestor)
    except OSError as exc:
        raise BundleError("target must be external to the repository") from exc
    if same:
        raise BundleError("target must be external to the repository")
    return target


def _core_source(repo, core):
    raw = os.fspath(core)
    if not isinstance(raw, str) or not raw:
        raise BundleError("invalid core path")
    path = raw if os.path.isabs(raw) else os.path.join(repo, raw)
    path = os.path.abspath(path)
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise BundleError("core file unavailable") from exc
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise BundleError("core must be a regular non-link file")
    size = st.st_size
    if size <= 0 or size >= _CORE_MAX_BYTES:
        raise BundleError("core file size out of allowed range")
    base = _validate_basename(os.path.basename(os.path.normpath(path)))
    return path, base


def _repo_file(repo, rel):
    _validate_rel(rel)
    current = repo
    last = None
    for part in rel.split("/"):
        current = os.path.join(current, part)
        try:
            last = os.lstat(current)
        except OSError as exc:
            raise BundleError("allowlisted file unavailable: " + rel) from exc
        if stat.S_ISLNK(last.st_mode):
            raise BundleError("allowlisted path contains a link: " + rel)
    if last is None or not stat.S_ISREG(last.st_mode):
        raise BundleError("allowlisted path is not a regular file: " + rel)
    return current


def _expected_paths(profile, core_base):
    _validate_profile(profile)
    _validate_basename(core_base)
    paths = set(ALLOWLISTS[profile])
    paths.add(_CORE_PREFIX + core_base)
    return paths


def _expected_dirs(paths):
    dirs = set()
    for path in paths:
        parts = path.split("/")
        for count in range(1, len(parts)):
            dirs.add("/".join(parts[:count]))
    return dirs


def _ensure_parent(root, rel):
    current = root
    for part in rel.split("/")[:-1]:
        current = os.path.join(current, part)
        try:
            st = os.lstat(current)
        except FileNotFoundError:
            os.mkdir(current, 0o700)
            os.chmod(current, 0o700)
            continue
        except OSError as exc:
            raise BundleError("cannot create payload directory") from exc
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise BundleError("payload parent is not a plain directory")
        os.chmod(current, 0o700)


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise BundleError("short payload write")
        view = view[written:]


def _iter_bounded(fd, size):
    remaining = size
    while remaining:
        chunk = os.read(fd, min(remaining, 1 << 17))
        if not chunk:
            raise BundleError("short read")
        remaining -= len(chunk)
        yield chunk
        del chunk


def _identity(st):
    return (
        st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_nlink,
        st.st_size, st.st_mtime_ns, st.st_ctime_ns,
    )


def _check_same(path, st):
    try:
        cur = os.lstat(path)
    except OSError as exc:
        raise BundleError("file changed") from exc
    if _identity(cur) != _identity(st):
        raise BundleError("file changed")


def _copy_regular(src, dst, mode):
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    in_fd = os.open(src, os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0))
    try:
        st = os.fstat(in_fd)
        if not stat.S_ISREG(st.st_mode):
            raise BundleError("source is not a regular file")
        out_fd = os.open(
            dst,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow,
            0o600,
        )
        try:
            for chunk in _iter_bounded(in_fd, st.st_size):
                _write_all(out_fd, chunk)
                del chunk
            _check_same(src, st)
            os.fchmod(out_fd, mode)
        finally:
            os.close(out_fd)
    finally:
        os.close(in_fd)


def _hash_regular(path, expected=None):
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise BundleError("payload file is not a single regular file")
        if expected is not None and _identity(st) != _identity(expected):
            raise BundleError("payload file changed")
        digest = hashlib.sha256()
        for chunk in _iter_bounded(fd, st.st_size):
            digest.update(chunk)
            del chunk
        _check_same(path, st)
        return st.st_size, digest.hexdigest()
    finally:
        os.close(fd)


def _check_core_size(size):
    if type(size) is not int or size <= 0:
        raise BundleError("core file must not be empty")
    if size >= _CORE_MAX_BYTES:
        raise BundleError("core file exceeds size limit")


def _scan_tree(root, expected_paths, core_rel, sizes=None):
    raw = os.fspath(root)
    if not isinstance(raw, str):
        raise BundleError("invalid installed root")
    root = os.path.abspath(raw)
    try:
        st = os.lstat(root)
    except OSError as exc:
        raise BundleError("installed root unavailable") from exc
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise BundleError("installed root must be a plain directory")
    if stat.S_IMODE(st.st_mode) != 0o700:
        raise BundleError("installed root mode must be 0700")

    expected_dirs = _expected_dirs(expected_paths)
    seen_dirs = set()
    entries = {}

    def visit(abs_dir, rel_dir):
        try:
            names = sorted(os.listdir(abs_dir))
        except OSError as exc:
            raise BundleError("cannot read installed tree") from exc
        for name in names:
            rel = name if not rel_dir else rel_dir + "/" + name
            path = os.path.join(abs_dir, name)
            try:
                item = os.lstat(path)
            except OSError as exc:
                raise BundleError("cannot stat installed item") from exc
            if stat.S_ISLNK(item.st_mode):
                raise BundleError("installed tree contains a link")
            if stat.S_ISDIR(item.st_mode):
                if rel not in expected_dirs:
                    raise BundleError("stale or extra directory")
                if stat.S_IMODE(item.st_mode) != 0o700:
                    raise BundleError("directory mode must be 0700")
                seen_dirs.add(rel)
                visit(path, rel)
            elif stat.S_ISREG(item.st_mode):
                if rel not in expected_paths:
                    raise BundleError("stale or extra file")
                if item.st_nlink != 1:
                    raise BundleError("installed tree contains a hard link")
                expected_mode = (
                    0o700 if rel == core_rel or rel in _EXEC_RELS else 0o600
                )
                if stat.S_IMODE(item.st_mode) != expected_mode:
                    raise BundleError("installed file mode mismatch")
                if sizes is not None and item.st_size != sizes.get(rel):
                    raise BundleError("installed file size mismatch")
                if rel == core_rel:
                    _check_core_size(item.st_size)
                size, digest = _hash_regular(path, item)
                entries[rel] = (size, digest, expected_mode)
            else:
                raise BundleError("installed tree contains a special file")

    visit(root, "")
    if set(entries) != set(expected_paths):
        raise BundleError("missing or stale files")
    if seen_dirs != expected_dirs:
        raise BundleError("missing or stale directories")
    return entries


def _core_base_from_files(files):
    found = []
    for entry in files:
        path = entry["path"]
        if path.startswith(_CORE_PREFIX):
            rest = path[len(_CORE_PREFIX):]
            if not rest or "/" in rest:
                raise BundleError("invalid core path in manifest")
            found.append(rest)
    if len(found) != 1:
        raise BundleError("manifest must contain exactly one core file")
    return _validate_basename(found[0])


def _build_manifest(profile, version, platform, arch, entries):
    rows = []
    for path in sorted(entries):
        size, digest, mode = entries[path]
        rows.append({
            "bytes": size,
            "mode": mode,
            "path": path,
            "sha256": digest,
        })
    doc = {
        "arch": arch,
        "files": rows,
        "platform": platform,
        "profile": profile,
        "version": version,
    }
    return _canonical(doc)
