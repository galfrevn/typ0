"""Measure a packed local build on macOS or Linux with a fresh PTY per launch."""
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import select
import signal
import struct
import subprocess
import tempfile
import termios
import time


def command(*args):
    return subprocess.check_output(args, text=True, timeout=10).strip()


def memory(pid):
    processes = {}
    children = {}
    for row in command("ps", "-axo", "pid=,ppid=,rss=").splitlines():
        child, parent, rss = map(int, row.split())
        processes[child] = rss * 1024
        children.setdefault(parent, []).append(child)
    if processes.get(pid, 0) <= 0:
        raise RuntimeError("No resident memory for the agent")
    tree = [pid]
    for child in tree:
        tree.extend(children.get(child, ()))
    return processes[pid], sum(processes[p] for p in tree), len(tree) - 1


def sample(exe, root):
    for folder in ("home", "work", "tmp"):
        (root / folder).mkdir()
    env = dict(HOME=str(root / "home"), TMPDIR=str(root / "tmp"), PATH=os.defpath,
               LANG="en_US.UTF-8", TERM="xterm-256color", SHELL="/bin/sh")
    master, slave = os.openpty()
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 35, 120, 0, 0))
        start = time.perf_counter_ns()
        proc = subprocess.Popen([exe], stdin=slave, stdout=slave, stderr=slave,
                                cwd=root / "work", env=env, start_new_session=True)
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(slave)
    try:
        buf = bytearray()
        deadline = start + 10_000_000_000
        frame = None
        while True:
            remaining = (deadline - time.perf_counter_ns()) / 1e9
            if remaining <= 0 or not select.select([master], [], [], remaining)[0]:
                break
            chunk = os.read(master, 65536)
            stamp = time.perf_counter_ns()
            if not chunk:
                raise RuntimeError("Agent exited early")
            if frame is None:
                buf.extend(chunk)
                if len(buf) > 131072:
                    raise RuntimeError("Oversized first frame")
                end = buf.find(b"\x1b[?2026l")
                if end >= 0:
                    if not 0 <= buf.find(b"\x1b[?2026h") < buf.find(b"/help") < end:
                        raise RuntimeError("Unexpected initial screen")
                    frame = round((stamp - start) / 1e6, 3)
                    deadline = stamp + 2_000_000_000
                    if b"\x1b]11;?" in buf:
                        os.write(master, b"\x1b]11;rgb:0000/0000/0000\x07")
        if frame is None or proc.poll() is not None:
            raise RuntimeError("No complete, stable first frame")
        return (frame, *memory(proc.pid))
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
        os.close(master)


def main():
    source = Path("src/main.blood").read_text()
    name = re.search(r'^pub const NAME: str = "([A-Za-z0-9_-]+)"$', source, re.M)[1]
    exe = Path("build").absolute() / name
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    size = exe.stat().st_size
    samples = []
    for i in range(32):
        with tempfile.TemporaryDirectory() as root:
            result = sample(exe, Path(root))
            if i:
                samples.append(result)
    if hashlib.sha256(exe.read_bytes()).hexdigest() != digest:
        raise RuntimeError("Executable changed during measurement")
    columns = dict(zip(("frame_ms", "rss_bytes", "tree_bytes", "children"), zip(*samples)))
    report = dict(platform=platform.platform(), python=platform.python_version(),
                  commit=command("git", "rev-parse", "HEAD"), sha256=digest, bytes=size,
                  warmups=1, idle_seconds=2, samples=columns)
    for p in (50, 95):
        report[f"p{p}"] = {k: sorted(v)[math.ceil(len(v) * p / 100) - 1] for k, v in columns.items()}
    print(json.dumps(report, indent=2))
    if size >= 358400 or max(columns["tree_bytes"]) >= 8_000_000:
        raise SystemExit("Exceeded the size or idle memory ceiling")


if __name__ == "__main__":
    main()
