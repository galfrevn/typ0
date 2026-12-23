#!/usr/bin/env python3
"""Compare terminal agents: size, --version, first pty bytes, idle RSS and CPU.

usage: bench.py NAME=PATH [NAME=PATH ...]
"""
import fcntl
import os
import select
import shutil
import signal
import statistics
import struct
import subprocess
import sys
import tempfile
import termios
import time

VERSION_RUNS = 30
PTY_RUNS = 20
PTY_TIMEOUT = 0.5
VERSION_TIMEOUT = 1.0
IDLE_SECONDS = 5.0
COLS, ROWS = 120, 40


def parse_agents(argv):
    agents = []
    for arg in argv:
        name, sep, path = arg.partition("=")
        if not sep or not name or not path:
            sys.exit("usage: bench.py NAME=PATH [NAME=PATH ...]")
        path = os.path.abspath(path)
        if not os.path.isfile(path) or not os.access(path, os.X_OK):
            sys.exit(f"not an executable file: {path}")
        agents.append((name, path))
    if not agents:
        sys.exit("usage: bench.py NAME=PATH [NAME=PATH ...]")
    return agents


def reset_dir(path):
    if os.path.exists(path):
        shutil.rmtree(path)
    os.mkdir(path)


def make_env(home, git, tmp):
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": home,
        "TMPDIR": tmp,
        "TERM": "xterm-256color",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "GIT_CEILING_DIRECTORIES": os.path.dirname(git),
    }
    return env


def spawn_pty(path, env, cwd):
    master, slave = os.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
    pid = os.fork()
    if pid == 0:
        try:
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            if slave > 2:
                os.close(slave)
            os.closerange(3, 256)
            os.chdir(cwd)
            os.execve(path, [path], env)
        except BaseException:
            pass
        os._exit(127)
    os.close(slave)
    return pid, master


def stop_pty(pid, fd):
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass


def reply_terminal(fd, data):
    if b"\x1b[6n" in data:
        _write_quiet(fd, b"\x1b[1;1R")
    if b"\x1b[c" in data or b"\x1b[0c" in data:
        _write_quiet(fd, b"\x1b[?62;22c")
    if b"\x1b]11;?" in data:
        _write_quiet(fd, b"\x1b]11;rgb:0c0c/0c0c/0c0c\x1b\\")
    if b"\x1b]10;?" in data:
        _write_quiet(fd, b"\x1b]10;rgb:eded/eded/eded\x1b\\")


def _write_quiet(fd, data):
    try:
        os.write(fd, data)
    except OSError:
        pass


def time_version(path, home, git, env):
    times = []
    for _ in range(VERSION_RUNS):
        reset_dir(home)
        reset_dir(git)
        start = time.perf_counter()
        try:
            subprocess.run(
                [path, "--version"],
                cwd=git,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=VERSION_TIMEOUT,
            )
            times.append((time.perf_counter() - start) * 1000.0)
        except (subprocess.TimeoutExpired, OSError):
            times.append(None)
    valid = [t for t in times if t is not None]
    if not valid:
        return None
    return statistics.median(valid)


def time_first_bytes(path, home, git, env):
    reset_dir(home)
    reset_dir(git)
    start = time.perf_counter()
    pid, fd = spawn_pty(path, env, git)
    total = 0
    elapsed = None
    try:
        while True:
            remaining = PTY_TIMEOUT - (time.perf_counter() - start)
            if remaining <= 0:
                break
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                continue
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            total += len(data)
            reply_terminal(fd, data)
            if total >= 200:
                elapsed = (time.perf_counter() - start) * 1000.0
                break
    finally:
        stop_pty(pid, fd)
    return elapsed


def time_first_bytes_median(agent, env, home, git):
    path = agent[1]
    times = []
    for _ in range(PTY_RUNS):
        t = time_first_bytes(path, home, git, env)
        if t is not None:
            times.append(t)
    if not times:
        return None
    return statistics.median(times)


def read_rss_kb(pid):
    try:
        with open(f"/proc/{pid}/status", "r", encoding="ascii") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
    except OSError:
        pass
    try:
        out = subprocess.run(
            ["ps", "-o", "rss=", "-p", str(pid)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2.0,
            check=False,
        ).stdout.strip()
        if out:
            return int(out.split()[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def idle_sample(path, home, git, env):
    reset_dir(home)
    reset_dir(git)
    start = time.perf_counter()
    pid, fd = spawn_pty(path, env, git)
    deadline = start + IDLE_SECONDS
    exited_early = False
    rusage = None
    try:
        while True:
            now = time.perf_counter()
            remaining = deadline - now
            if remaining <= 0:
                break
            ready, _, _ = select.select([fd], [], [], min(0.05, remaining))
            if ready:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    data = b""
                if data:
                    reply_terminal(fd, data)
            reaped, status, ru = os.wait4(pid, os.WNOHANG)
            if reaped != 0:
                exited_early = True
                rusage = ru
                break
        rss_kb = 0 if exited_early else read_rss_kb(pid)
        cpu_s = None
        if exited_early and rusage is not None:
            cpu_s = rusage.ru_utime + rusage.ru_stime
        else:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            try:
                _, _, ru = os.wait4(pid, 0)
                cpu_s = ru.ru_utime + ru.ru_stime
            except ChildProcessError:
                cpu_s = None
        return (
            None if rss_kb is None else rss_kb / 1024.0,
            None if cpu_s is None else cpu_s * 1000.0,
            exited_early,
        )
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        if not exited_early:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                os.waitpid(pid, 0)
            except ChildProcessError:
                pass


def fmt(value, digits=2, missing="timeout"):
    if value is None:
        return missing
    return f"{value:.{digits}f}"


def md_escape(text):
    return text.replace("|", "\\|")


def main():
    agents = parse_agents(sys.argv[1:])
    base = tempfile.mkdtemp(prefix="agent-bench-")
    results = {}
    try:
        sandboxes = {}
        for name, path in agents:
            home = os.path.join(base, f"{len(sandboxes)}-home")
            git = os.path.join(base, f"{len(sandboxes)}-git")
            os.mkdir(home)
            os.mkdir(git)
            sandboxes[name] = (home, git, make_env(home, git, base))
            results[name] = {"size": os.path.getsize(path)}

        for name, path in agents:
            home, git, env = sandboxes[name]
            results[name]["version"] = time_version(path, home, git, env)

        pty_samples = {name: [] for name, _ in agents}
        for _ in range(PTY_RUNS):
            for name, path in agents:
                home, git, env = sandboxes[name]
                t = time_first_bytes(path, home, git, env)
                if t is not None:
                    pty_samples[name].append(t)
        for name in pty_samples:
            samples = pty_samples[name]
            results[name]["first"] = statistics.median(samples) if samples else None

        for name, path in agents:
            home, git, env = sandboxes[name]
            rss, cpu, _ = idle_sample(path, home, git, env)
            results[name]["rss"] = rss
            results[name]["cpu"] = cpu
    finally:
        shutil.rmtree(base, ignore_errors=True)

    print("| Agent | Size (bytes) | `--version` (ms) | First 200 B in pty (ms) | Idle RSS (MiB) | Idle CPU (ms) |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for name, _ in agents:
        r = results[name]
        print(
            f"| {md_escape(name)} | {r['size']} | {fmt(r['version'])} | "
            f"{fmt(r['first'])} | {fmt(r['rss'])} | {fmt(r['cpu'])} |"
        )


if __name__ == "__main__":
    main()
