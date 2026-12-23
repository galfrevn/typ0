#!/usr/bin/env python3
"""Compare terminal agents: size, startup, rest memory and a scripted gateway turn.

usage: bench.py NAME=PATH [NAME=PATH ...]
"""
import fcntl
import os
import re
import select
import shutil
import signal
import socket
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
TURN_TIMEOUT = 12.0
TURN_QUIET = 1.2
TURN_PROMPT = b"hello\r"
COLS, ROWS = 120, 40
MOCK_PORT_MIN = 11701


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


def make_env(home, git, tmp, extra=None):
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": home,
        "TMPDIR": tmp,
        "TERM": "xterm-256color",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "GIT_CEILING_DIRECTORIES": os.path.dirname(git),
    }
    if extra:
        env.update(extra)
    return env


def spawn_pty(path, env, cwd, args=None):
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
            argv = [path] + list(args or [])
            os.execve(path, argv, env)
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


def parse_size_bytes(text):
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGTP]?)B?\s*$", text, re.IGNORECASE)
    if not m:
        return None
    value = float(m.group(1))
    unit = m.group(2).upper()
    scale = {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4, "P": 1024 ** 5}[unit]
    return int(value * scale)


def read_vmmap_memory(pid):
    try:
        out = subprocess.run(
            ["vmmap", "-summary", str(pid)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3.0,
            check=False,
            env={**os.environ, "LC_ALL": "C"},
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None, None
    footprint = None
    peak = None
    for line in out.splitlines():
        if line.startswith("Physical footprint:"):
            footprint = parse_size_bytes(line.split(":", 1)[1])
        elif line.startswith("Physical footprint (peak):"):
            peak = parse_size_bytes(line.split(":", 1)[1])
    return footprint, peak


def read_footprint_cli(pid):
    try:
        out = subprocess.run(
            ["footprint", "-p", str(pid), "-f", "bytes"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3.0,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        if "Footprint:" in line:
            value = line.split("Footprint:", 1)[1].strip()
            if " B " in value or value.endswith(" B"):
                value = value.split(" B", 1)[0]
            return parse_size_bytes(value)
    return None


def read_memory(pid):
    rss_kb = read_rss_kb(pid)
    rss = None if rss_kb is None else rss_kb * 1024
    footprint = None
    peak = None
    if sys.platform == "darwin":
        footprint, peak = read_vmmap_memory(pid)
        if footprint is None:
            footprint = read_footprint_cli(pid)
        if peak is None:
            peak = footprint
    else:
        try:
            with open(f"/proc/{pid}/status", "r", encoding="ascii") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        rss = int(line.split()[1]) * 1024
                    elif line.startswith("VmHWM:"):
                        peak = int(line.split()[1]) * 1024
        except OSError:
            pass
        if footprint is None:
            footprint = rss
        if peak is None:
            peak = rss
    return {"rss": rss, "footprint": footprint, "peak": peak}


def read_cpu_ms(pid):
    try:
        out = subprocess.run(
            ["ps", "-o", "time=", "-p", str(pid)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2.0,
            check=False,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    try:
        parts = out.split(":")
        seconds = 0.0
        for part in parts:
            seconds = seconds * 60.0 + float(part)
        return seconds * 1000.0
    except ValueError:
        return None


def pick_gateway_port():
    start = MOCK_PORT_MIN + (os.getpid() % 500)
    for port in range(start, start + 600):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
        finally:
            sock.close()
    return None


def start_gateway():
    bun = shutil.which("bun")
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mock-gateway.ts")
    if not bun or not os.path.isfile(script):
        return None
    port = pick_gateway_port()
    if port is None:
        return None
    env = os.environ.copy()
    env["MOCK_DELAY_MS"] = "4"
    proc = subprocess.Popen(
        [bun, script, str(port)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
    )
    deadline = time.perf_counter() + 3.0
    while time.perf_counter() < deadline:
        if proc.poll() is not None:
            return None
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                return {"proc": proc, "port": port}
        except OSError:
            time.sleep(0.05)
    stop_process(proc)
    return None


def stop_process(proc):
    if proc is None:
        return
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            try:
                proc.terminate()
            except OSError:
                pass
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass


def prepare_home(home):
    cfg = os.path.join(home, ".typ0")
    os.makedirs(cfg, exist_ok=True)
    with open(os.path.join(cfg, "config.json"), "w", encoding="ascii") as f:
        f.write('{"mode":"full"}\n')


def measure_session(path, home, git, env):
    reset_dir(home)
    reset_dir(git)
    prepare_home(home)
    pid, fd = spawn_pty(path, env, git)
    result = {
        "rest_rss": None,
        "rest_footprint": None,
        "rest_peak": None,
        "rest_cpu": None,
        "turn_rss": None,
        "turn_footprint": None,
        "turn_peak": None,
        "turn_cpu": None,
        "exited": False,
        "turn_ok": False,
    }
    rusage = None
    exited = False
    try:
        start = time.perf_counter()
        deadline = start + IDLE_SECONDS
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
                exited = True
                rusage = ru
                break
        result["exited"] = exited
        if exited:
            if rusage is not None:
                result["rest_cpu"] = (rusage.ru_utime + rusage.ru_stime) * 1000.0
                if hasattr(rusage, "ru_maxrss"):
                    result["rest_rss"] = rusage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
            return result
        rest = read_memory(pid)
        result["rest_rss"] = rest["rss"]
        result["rest_footprint"] = rest["footprint"]
        result["rest_peak"] = rest["peak"]
        result["rest_cpu"] = read_cpu_ms(pid)
        _write_quiet(fd, TURN_PROMPT)
        turn_start = time.perf_counter()
        last_data = turn_start
        received = 0
        turn_quiet = False
        while time.perf_counter() - turn_start < TURN_TIMEOUT:
            ready, _, _ = select.select([fd], [], [], 0.05)
            if ready:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    data = b""
                if data:
                    received += len(data)
                    reply_terminal(fd, data)
                    last_data = time.perf_counter()
                else:
                    reaped, status, ru = os.wait4(pid, os.WNOHANG)
                    if reaped != 0:
                        exited = True
                        rusage = ru
                        break
            reaped, status, ru = os.wait4(pid, os.WNOHANG)
            if reaped != 0:
                exited = True
                rusage = ru
                break
            if received > len(TURN_PROMPT) and time.perf_counter() - last_data >= TURN_QUIET:
                turn_quiet = True
                break
        if exited:
            result["exited"] = True
            if rusage is not None:
                result["turn_cpu"] = (rusage.ru_utime + rusage.ru_stime) * 1000.0
            return result
        if turn_quiet:
            turn = read_memory(pid)
            result["turn_rss"] = turn["rss"]
            result["turn_footprint"] = turn["footprint"]
            result["turn_peak"] = turn["peak"]
            result["turn_cpu"] = read_cpu_ms(pid)
            result["turn_ok"] = True
        return result
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        if not exited:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            try:
                os.waitpid(pid, 0)
            except ChildProcessError:
                pass


def fmt(value, digits=2, missing="timeout"):
    if value is None:
        return missing
    return f"{value:.{digits}f}"


def fmt_mib(value, missing="n/a"):
    if value is None:
        return missing
    return f"{value / (1024.0 * 1024.0):.{2}f}"


def md_escape(text):
    return text.replace("|", "\\|")


def main():
    agents = parse_agents(sys.argv[1:])
    base = tempfile.mkdtemp(prefix="agent-bench-")
    results = {}
    gateway = None
    try:
        gateway = start_gateway()
        gateway_env = None
        if gateway is not None:
            gateway_env = {
                "TYP0_BASE_URL": f"http://127.0.0.1:{gateway['port']}/v1",
                "AI_GATEWAY_API_KEY": "dummy",
            }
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
            mem_env = env if gateway_env is None else make_env(home, git, base, gateway_env)
            results[name].update(measure_session(path, home, git, mem_env))
    finally:
        stop_process(gateway["proc"] if gateway else None)
        shutil.rmtree(base, ignore_errors=True)

    print(
        "| Agent | Size (bytes) | `--version` (ms) | First 200 B in pty (ms) | Rest RSS (MiB) | "
        "Rest Footprint (MiB) | Rest Peak (MiB) | Rest CPU (ms) | Turn RSS (MiB) | "
        "Turn Footprint (MiB) | Turn Peak (MiB) |"
    )
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for name, _ in agents:
        r = results[name]
        print(
            f"| {md_escape(name)} | {r['size']} | {fmt(r['version'])} | "
            f"{fmt(r['first'])} | {fmt_mib(r['rest_rss'])} | {fmt_mib(r['rest_footprint'])} | "
            f"{fmt_mib(r['rest_peak'])} | {fmt(r['rest_cpu'])} | {fmt_mib(r['turn_rss'])} | "
            f"{fmt_mib(r['turn_footprint'])} | {fmt_mib(r['turn_peak'])} |"
        )


if __name__ == "__main__":
    main()
