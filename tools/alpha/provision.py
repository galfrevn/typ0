"""Verify a trusted guide bundle or provision a new worktree from it."""
import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import stat


REVISION = "bb9c4ebf6e695c9b75e5bf34e27ef32c130f6cc5"
GUIDES = {
    "AGENTS.md": "bdc9e1cf7c3ac3acecb950ae4318bb02da15ca8cf89e6bfe7cdef0704faff866",
    "docs/blood/SKILL.md": "b8b08a66beede61631b03d93887f66bb5ad6ca27833e8698d9c0fee25b5c1916",
    "docs/blood/language.md": "c33b6341553ab472d7221c68d1fee151a12af49f7a0fe944977d1f249ab00c46",
    "docs/blood/traps.md": "758bc06853b57ef5a539444d5a1b3bb9e9327e4549d076670c6a6accb6e486e0",
}


@contextmanager
def directory(path, create=False, parent=None):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor or ".", flags, dir_fd=parent)
    try:
        for part in path.relative_to(path.anchor or ".").parts:
            if part == "..":
                raise ValueError("Use a physical path without '..'")
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            previous, fd = fd, os.open(part, flags, dir_fd=fd)
            os.close(previous)
        yield fd
    finally:
        os.close(fd)


def read(root, name):
    path = Path(name)
    with directory(path.parent, parent=root) as folder:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, flags, dir_fd=folder), "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError(f"Expected a single-link regular file for {name}")
            data = file.read(1024 * 1024)
    if hashlib.sha256(data).hexdigest() != GUIDES[name]:
        raise ValueError(f"Untrusted contents for {name}")
    return data


def provision(source, target):
    with directory(source) as root:
        bundle = {name: read(root, name) for name in GUIDES}
    if target is None:
        return
    with directory(target) as root:
        missing = []
        for name in GUIDES:
            try:
                read(root, name)
            except FileNotFoundError:
                missing.append(name)
        for name in missing:
            path = Path(name)
            with directory(path.parent, create=True, parent=root) as folder:
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                with os.fdopen(os.open(path.name, flags, 0o600, dir_fd=folder), "wb") as file:
                    file.write(bundle[name])
        for name in GUIDES:
            read(root, name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", nargs="?", type=Path, help="Existing destination directory")
    args = parser.parse_args()
    try:
        provision(args.source, args.target)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Guide verification failed: {error}\n")
    print("Guide manifest at", REVISION)
    for name, digest in GUIDES.items():
        print(digest, name)
