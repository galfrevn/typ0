"""Measure native macOS CLIs. Pass six executable paths in the order below."""
import hashlib
import json
import os
import platform
import random
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import time
from datetime import date
from pathlib import Path

RUNS = 11
SCREENS = [
    ("", "/help"),
    ("fx", "/help"),
    ("Pi", "escapeinterrupt"),
    ("OpenCode", "Askanything"),
    ("Codex", "WelcometoCodex"),
    ("Claude Code", "WelcometoClaudeCode"),
]
ESCAPE = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|[\]P_][^\x07\x1b]*(?:\x07|\x1b\\)|.)")
REPLIES = [
    (rb"\x1b\[6n", b"\x1b[1;1R"),
    (rb"\x1b\[0?c", b"\x1b[?62;22c"),
    (rb"\x1b\[\?u", b"\x1b[?0u"),
    (rb"\x1b\[\?996n", b"\x1b[?997;1n"),
    (rb"\x1b\]10;\?", b"\x1b]10;rgb:ffff/ffff/ffff\x07"),
    (rb"\x1b\]11;\?", b"\x1b]11;rgb:0000/0000/0000\x07"),
    (rb"\x1b\[(\??\d+)\$p", b"\x1b[" + rb"\1;2$y"),
]


def environment(root):
    for folder in ("home", "work", "tmp"):
        (root / folder).mkdir()
    path = [str(Path(shutil.which(tool)).parent) for tool in ("rg", "fd") if shutil.which(tool)]
    return dict(HOME=str(root / "home"), TMPDIR=str(root / "tmp"), SHELL="/bin/zsh",
                TERM="xterm-256color", LANG="en_US.UTF-8", PATH=":".join(path + [os.defpath]),
                CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", OPENCODE_DISABLE_AUTOUPDATE="1")


def launch(command, marker, root):
    env = environment(root)
    master, slave = os.openpty()
    try:
        termios.tcsetwinsize(slave, (35, 120))
        start = time.perf_counter()
        proc = subprocess.Popen(command, stdin=slave, stdout=slave, stderr=slave,
                                env=env, cwd=root / "work", preexec_fn=lambda: os.login_tty(0))
    finally:
        os.close(slave)
    try:
        output = b""
        first = None
        deadline = start + 15
        while (left := deadline - time.perf_counter()) > 0:
            if not select.select([master], [], [], left)[0]:
                break
            chunk = os.read(master, 65536)
            stamp = time.perf_counter()
            if not chunk:
                raise RuntimeError(f"{command} exited early")
            for pattern, reply in REPLIES:
                for match in re.finditer(pattern, chunk):
                    os.write(master, match.expand(reply))
            if first is None:
                output = (output + chunk)[-65536:]
                if marker.encode() in b"".join(ESCAPE.sub(b"", output).split()):
                    first = round((stamp - start) * 1000, 3)
                    deadline = stamp + 2
        if first is None or proc.poll() is not None:
            raise RuntimeError(f"{command} did not stay on screen")
        rss = subprocess.check_output(["/bin/ps", "-o", "rss=", "-p", str(proc.pid)])
        return first, int(rss) * 1024
    finally:
        os.close(master)
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


def main(paths):
    if len(paths) != len(SCREENS) or sys.platform != "darwin":
        sys.exit("macOS, Python 3.11+. Pass native binaries: project fx pi opencode codex claude")
    cpu = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    agents = []
    for path, (name, _) in zip(paths, SCREENS):
        with tempfile.TemporaryDirectory() as tmp, path.open("rb") as binary:
            if binary.read(4) != b"\xcf\xfa\xed\xfe":
                sys.exit(f"Expected a native Mach-O executable: {path}")
            binary.seek(0)
            version = subprocess.check_output([path, "--version"], env=environment(Path(tmp)),
                                              cwd=tmp, text=True, timeout=30).strip()
            agents.append(dict(name=name or version.split()[0], version=re.search(r"\d+\.\d+\.\d+", version)[0],
                               bytes=path.stat().st_size, sha256=hashlib.file_digest(binary, "sha256").hexdigest(),
                               screenMs=[], rssBytes=[]))
    rng = random.Random(42)
    for run in range(RUNS + 1):
        for i in rng.sample(range(len(paths)), len(paths)):
            agent = agents[i]
            command = [paths[i]] + (["--standalone"] if agent["name"] == "OpenCode" else [])
            with tempfile.TemporaryDirectory() as tmp:
                ms, rss = launch(command, SCREENS[i][1], Path(tmp))
            print(run, agent["name"], ms, rss, file=sys.stderr, flush=True)
            if run:
                agent["screenMs"].append(ms)
                agent["rssBytes"].append(rss)
    print(json.dumps(dict(date=str(date.today()), cpu=cpu, os=platform.platform(), agents=agents), indent=2))


if __name__ == "__main__":
    main([Path(arg).absolute() for arg in sys.argv[1:]])
