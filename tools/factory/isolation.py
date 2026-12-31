"""Offline execution of bounded data operations or one pinned native worker."""

import asyncio
import errno
import hashlib
import os
import re
import stat
import sys
import tempfile
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

_PROFILE = """(version 1)
(deny default)
(import "dyld-support.sb")
(allow process-exec file-read* file-map-executable (literal (param "BINARY")))
(allow file-read* file-map-executable (subpath "/usr/lib") (subpath "/System/Library"))
(allow file-read* (literal (param "SCHEMA")))
(deny process-fork)
(deny network*)
(deny file-write*)"""


def edit_range(data, *, sha256, offset, expected, replacement, max_bytes):
    """Apply one byte-exact replacement to an authorized UTF-8 snapshot."""
    if (type(max_bytes) is not int or not 0 < max_bytes <= 1048576
            or type(sha256) is not str or type(offset) is not int
            or any(type(part) is not bytes or len(part) > max_bytes or b"\0" in part
                   for part in (data, expected, replacement))):
        raise ValueError("invalid_range")
    if (not 0 <= offset <= len(data) or not data.startswith(expected, offset)
            or (offset < len(data) and data[offset] & 0xc0 == 0x80)
            or len(data) - len(expected) + len(replacement) > max_bytes
            or hashlib.sha256(data).hexdigest() != sha256):
        raise ValueError("range_mismatch")
    data.decode()
    expected.decode()
    replacement.decode()
    if expected == replacement:
        return data
    view = memoryview(data)
    return b"".join((view[:offset], replacement, view[offset + len(expected):]))


class Quarantined(RuntimeError):
    """Destruction is uncertain. Keep the attempt and its capacity suspended."""


def _installed(path, digest):
    return (type(path) is str and os.path.isabs(path) and type(digest) is str
            and re.fullmatch("[0-9a-f]{64}", digest))


def _stage(source, digest, target, native):
    # A private link pins the installed inode across atomic upgrades.
    linked = False
    if native:
        try:
            os.link(source, target, follow_symlinks=False)
            linked = True
        except OSError as error:
            if error.errno not in (errno.EXDEV, errno.EROFS, errno.ENOTSUP, errno.EPERM):
                raise
    fd = os.open(target if linked else source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        limit = 16 * 1024 * 1024 if native else 65536
        if (not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit
                or info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022):
            raise PermissionError("invalid_artifact")
        hashed = hashlib.sha256()
        remaining = info.st_size
        with (nullcontext() if linked else target.open("xb")) as staged:
            while remaining:
                block = stream.read(min(131072, remaining))
                if (not block or (native and remaining == info.st_size
                                  and not block.startswith(b"\xcf\xfa\xed\xfe"))):
                    raise PermissionError("invalid_artifact")
                hashed.update(block)
                if not linked:
                    staged.write(block)
                remaining -= len(block)
        if stream.read(1) or hashed.hexdigest() != digest:
            raise PermissionError("untrusted_artifact")
    if not linked:
        target.chmod(0o500 if native else 0o400)


async def _reap(start):
    child = await start
    if child.returncode is None:
        try:
            child.kill()
        except ProcessLookupError:
            pass
    child.stdin.close()
    # An unread full pipe otherwise keeps asyncio.wait() pending after exit.
    while await child.stdout.read(65536):
        pass
    return await child.wait()


async def _finish(operation):
    # Cancellation must not race staging or leave a worker or profile behind.
    task = asyncio.create_task(operation)
    cancelled = False
    while True:
        try:
            result = await asyncio.shield(task)
            break
        except asyncio.CancelledError:
            if task.cancelled():
                raise Quarantined("cleanup_cancelled")
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError
    return result


async def _retire(start):
    try:
        code = await _finish(asyncio.wait_for(_reap(start), 5))
    except Exception as error:
        raise Quarantined("worker_exit_unconfirmed") from error
    if code == 71:
        raise PermissionError("sandbox_unavailable")


class Launcher:
    def __init__(self, binary, sha256, *, schema=None, schema_sha256=None):
        if (sys.platform != "darwin" or os.uname().machine != "arm64"
                or os.uname().release != "25.3.0"):
            raise PermissionError("unsupported_isolation")
        if not _installed(binary, sha256):
            raise PermissionError("invalid_installation")
        if (schema is not None or schema_sha256 is not None) and not _installed(schema, schema_sha256):
            raise PermissionError("invalid_schema")
        self.binary = binary
        self.sha256 = sha256
        self.schema = schema
        self.schema_sha256 = schema_sha256

    @asynccontextmanager
    async def __call__(self, argv):
        if (type(argv) not in (list, tuple) or not 1 <= len(argv) <= 64
                or any(type(arg) is not str or len(arg) > 65536 or "\0" in arg for arg in argv)
                or argv[0] != self.binary or sum(len(arg.encode()) for arg in argv) > 65536
                or (len(argv) > 1 and argv[1] == "ask" and "--no-save" not in argv)):
            raise PermissionError("invalid_arguments")
        argv = list(argv)
        if "--schema" in argv and (self.schema is None or argv.count("--schema") != 1
                                    or argv[-3:] != ["--schema", self.schema, "-"]):
            raise PermissionError("invalid_schema")
        profile = tempfile.TemporaryDirectory(prefix="attempt-")
        try:
            home = Path(profile.name).resolve(strict=True)
            target = home / "worker"
            schema = home / "schema"
            if "--schema" in argv:
                await _finish(asyncio.to_thread(_stage, self.schema, self.schema_sha256, schema, False))
                argv[-2] = str(schema)
            await _finish(asyncio.to_thread(_stage, self.binary, self.sha256, target, True))
            start = asyncio.create_task(asyncio.create_subprocess_exec(
                "/usr/bin/sandbox-exec", "-D", f"BINARY={target}", "-D", f"SCHEMA={schema}",
                "-p", _PROFILE,
                str(target), *argv[1:], cwd=home, env={"HOME": str(home), "TMPDIR": str(home)},
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, close_fds=True, start_new_session=True,
                limit=65536))
            try:
                yield await asyncio.shield(start)
            finally:
                await _retire(start)
        finally:
            try:
                await _finish(asyncio.to_thread(profile.cleanup))
            except OSError as error:
                raise Quarantined("profile_removal_unconfirmed") from error
