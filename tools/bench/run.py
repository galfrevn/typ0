#!/usr/bin/env python3
"""Compare terminal agents with a scripted local fake gateway.

usage: python3 tools/bench/run.py --agents NAME=PATH[,NAME=PATH...]
       [--only startup,size,first-bytes,interactive,shell,long-turn,stream,first-request,grep,idle]
       [--quick] [--force] [--output-dir DIR]

Measures every agent in one machine session with an empty HOME and empty
working folder per run, interleaved in random order, against a local fake
gateway. Writes results.md and results.json to build/bench/ by default.
"""
import argparse
import ctypes
import fcntl
import gzip
import hashlib
import json
import math
import os
import platform
import pwd
import random
import re
import secrets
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
import urllib.parse
import urllib.request
from pathlib import Path

MODEL = "bench-model"
ROWS, COLS = 40, 120
GATEWAY_SCRIPT = Path(__file__).with_name("fake_gateway.ts")
MARKERS = {"typ0": "Run /help", "fx": "Run /help", "pikachu": "Ctrl-C interrupts"}
ALL_METRICS = [
    "startup", "size", "first-bytes", "interactive", "shell",
    "long-turn", "stream", "first-request", "grep", "idle",
]
FULL_CFG = {
    "startup_runs": 100, "startup_warmup": 10,
    "version_floor_runs": 200, "version_floor_warmup": 10,
    "first_bytes_runs": 15, "first_bytes_warmup": 2,
    "interactive_runs": 12, "interactive_warmup": 2,
    "interactive_window": 0.6, "eof_timeout": 10.0,
    "shell_calls": 100, "shell_rc_delay": 0.2,
    "long_steps": 150, "long_bytes": 1024, "long_timeout": 180,
    "stream_runs": 5, "stream_warmup": 1,
    "first_request_repeats": 1,
    "grep_files": 20000, "grep_rounds": 5, "grep_agent_rounds": 2,
    "idle_seconds": 8.0, "idle_runs": 1,
}
QUICK_CFG = {
    "startup_runs": 20, "startup_warmup": 3,
    "version_floor_runs": 30, "version_floor_warmup": 3,
    "first_bytes_runs": 3, "first_bytes_warmup": 1,
    "interactive_runs": 2, "interactive_warmup": 1,
    "interactive_window": 0.25, "eof_timeout": 5.0,
    "shell_calls": 5, "shell_rc_delay": 0.05,
    "long_steps": 15, "long_bytes": 1024, "long_timeout": 30,
    "stream_runs": 2, "stream_warmup": 0,
    "first_request_repeats": 1,
    "grep_files": 1000, "grep_rounds": 2, "grep_agent_rounds": 1,
    "idle_seconds": 1.5, "idle_runs": 1,
}

QUERY_REPLIES = [
    (re.compile(rb"\x1b\]11;\?(?:\x1b\\|\x07)"), b"\x1b]11;rgb:1d1d/1f1f/2121\x1b\\"),
    (re.compile(rb"\x1b\]10;\?(?:\x1b\\|\x07)"), b"\x1b]10;rgb:e5e5/e5e5/e5e5\x1b\\"),
    (re.compile(rb"\x1b\[6n"), b"\x1b[1;1R"),
    (re.compile(rb"\x1b\[\?996n"), b"\x1b[?997;1n"),
    (re.compile(rb"\x1b\[\?u"), b"\x1b[?0u"),
    (re.compile(rb"\x1b\[>q"), b"\x1bP>|first-frame\x1b\\"),
    (re.compile(rb"\x1b\[\?(\d+)\$p"), None),
    (re.compile(rb"\x1b\[0?c"), b"\x1b[?62;22c"),
    (re.compile(rb"\x1b\[18t"), b"\x1b[8;50;200t"),
]
ANSI_RE = re.compile(rb"\x1b(?:\[[0-9;?<>=]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|P[^\x1b]*\x1b\\|[@-Z\\-_])")


class Agent:
    def __init__(self, name, path):
        self.name = name
        self.path = str(Path(path).resolve())
        self.kind = agent_kind(name)


def agent_kind(name):
    lower = name.lower()
    if "pikachu" in lower:
        return "pikachu"
    if lower == "fx" or lower.startswith("fx-"):
        return "fx"
    return "typ0"


def parse_agents(text):
    agents = []
    for item in text.split(","):
        item = item.strip()
        if not item:
            continue
        name, sep, path = item.partition("=")
        if not sep or not name or not path:
            raise SystemExit("usage: --agents NAME=PATH[,NAME=PATH...]")
        if not os.path.isfile(path) or not os.access(path, os.X_OK):
            raise SystemExit(f"not an executable file: {path}")
        agents.append(Agent(name, path))
    if not agents:
        raise SystemExit("usage: --agents NAME=PATH[,NAME=PATH...]")
    return agents


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def gw_get(base, path, timeout=10):
    with urllib.request.urlopen(base + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def gw_register(base, rid, kind, params):
    body = json.dumps({"id": rid, "kind": kind, "params": params, "model": MODEL}).encode()
    req = urllib.request.Request(base + "/__bench/register", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        r.read()


def gw_state(base, rid):
    return gw_get(base, "/__bench/state?id=" + urllib.parse.quote(rid))


def start_gateway():
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(["bun", str(GATEWAY_SCRIPT), str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise SystemExit("fake gateway exited during startup")
        try:
            if gw_get(base, "/__bench/health", timeout=1).get("ok"):
                return proc, base
        except Exception:
            time.sleep(0.05)
    stop_proc(proc)
    raise SystemExit("fake gateway did not become ready")


def stop_proc(proc, timeout=3.0):
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
    except Exception:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except Exception:
            pass
    try:
        proc.wait(timeout=timeout)
    except Exception:
        pass


def base_env():
    env = {}
    for key in ("PATH", "LANG", "LC_ALL", "TERM", "TMPDIR", "USER", "LOGNAME", "TZ"):
        if key in os.environ:
            env[key] = os.environ[key]
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin")
    env.update({
        "DO_NOT_TRACK": "1",
        "NO_UPDATE_NOTIFIER": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_AUTOUPDATER": "1",
        "CI": "1",
    })
    for key in ("ZDOTDIR", "BASH_ENV", "ENV"):
        env.pop(key, None)
    return env


def login_shell():
    try:
        shell = pwd.getpwuid(os.getuid()).pw_shell
        if shell and os.path.exists(shell):
            return shell
    except Exception:
        pass
    return os.environ.get("SHELL", "/bin/zsh" if os.path.exists("/bin/zsh") else "/bin/sh")


def prepare_run(suite_tmp, agent, gw, extra_home=None):
    root = Path(tempfile.mkdtemp(prefix="run-", dir=suite_tmp))
    home = root / "home"
    home.mkdir(mode=0o700)
    ws = root / "workspace"
    ws.mkdir()
    tmp = root / "tmp"
    tmp.mkdir()
    if agent.kind == "pikachu":
        pdir = home / ".pikachu"
        pdir.mkdir(mode=0o700)
        cfg = {"providers": {"local": {
            "name": "Local",
            "api": "openai-completions",
            "baseUrl": gw + "/v1",
            "requiresKey": False,
            "models": [{"id": MODEL, "contextWindow": 200000, "maxTokens": 32000}],
        }}}
        (pdir / "models.json").write_text(json.dumps(cfg))
    if extra_home:
        extra_home(home, ws)
    env = base_env()
    env.update({
        "HOME": str(home),
        "TMPDIR": str(tmp),
        "SHELL": login_shell(),
        "GIT_CEILING_DIRECTORIES": str(root),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "AI_GATEWAY_API_KEY": "fixture-key",
        "TYP0_MODEL": MODEL,
        "TYP0_BASE_URL": gw + "/v1",
        "FX_MODEL": MODEL,
        "FX_GATEWAY_BASE_URL": gw,
        "FX_GATEWAY_CHAT_URL": gw + "/v4/ai/language-model",
        "FX_TEST_GATEWAY_CHAT_URL": gw + "/v4/ai/language-model",
        "FX_TEST_GATEWAY_MODELS_URL": gw + "/coding-agent/v1/models",
        "FX_DISABLE_KEYCHAIN": "1",
        "FX_AUTO_UPGRADE": "0",
        "FX_SOUND": "0",
        "FX_HERDR": "0",
        "PIKACHU_UPDATE_CHECK": "off",
    })
    return root, home, ws, tmp, env


def rm_tree(path):
    try:
        shutil.rmtree(path, ignore_errors=True)
    except Exception:
        pass


def query_replies(chunk):
    out = b""
    for pattern, reply in QUERY_REPLIES:
        for match in pattern.finditer(chunk):
            if reply is None:
                out += b"\x1b[?" + match.group(1) + b";2$y"
            else:
                out += reply
    return out


def write_quiet(fd, data):
    try:
        os.write(fd, data)
    except OSError:
        pass


def start_pty(cmd, cwd, env):
    master, slave = os.openpty()
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
        def child_setup():
            try:
                os.setsid()
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)
            except Exception:
                pass
        proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdin=slave, stdout=slave,
                                stderr=slave, preexec_fn=child_setup, close_fds=True)
    finally:
        os.close(slave)
    return proc, master


def kill_pty(proc, master):
    if master is not None:
        try:
            os.close(master)
        except OSError:
            pass
    if proc is None:
        return
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except Exception:
                pass
    try:
        proc.wait(timeout=2)
    except Exception:
        pass


def ask_cmd(agent, prompt):
    if agent.kind == "fx":
        return [agent.path, "ask", "--json", "--full-access", "--no-save", "--model", MODEL, prompt]
    if agent.kind == "pikachu":
        return [agent.path, "-p", "local", "-m", MODEL, "-e", "default", "-y",
                "--no-save", "--no-undo", "--no-mcp", "--plain", prompt]
    return [agent.path, "ask", "--json", "--mode", "full", "--model", MODEL, prompt]


def interactive_cmd(agent):
    if agent.kind == "pikachu":
        return [agent.path, "-p", "local", "-m", MODEL]
    return [agent.path]


def summarize(values):
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    ordered = sorted(vals)
    p95 = ordered[max(1, math.ceil(0.95 * len(ordered))) - 1]
    return {
        "median": round(statistics.median(vals), 3),
        "min": round(ordered[0], 3),
        "p95": round(p95, 3),
        "runs": len(vals),
    }


def summary_or_na(values, reason):
    s = summarize(values)
    return s if s is not None else {"n/a": reason}


# --- startup and size -------------------------------------------------------

def startup_command(agent, command):
    if command == "help":
        return [agent.path, "--help"]
    if command == "version":
        return [agent.path, "--version"]
    if command == "status":
        if agent.kind == "fx":
            return [agent.path, "status", "--json"]
        return None
    return None


def time_command_once(agent, command, suite_tmp, gw):
    root, home, ws, tmp, env = prepare_run(suite_tmp, agent, gw)
    try:
        cmd = startup_command(agent, command)
        start = time.perf_counter()
        try:
            subprocess.run(cmd, cwd=str(ws), env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            return None
        return (time.perf_counter() - start) * 1000.0
    finally:
        rm_tree(root)


def measure_startup(agents, cfg, rng, suite_tmp, gw):
    out = {"help": {}, "version": {}, "status": {}}
    for command in ("help", "version", "status"):
        supported = [a for a in agents if startup_command(a, command) is not None]
        for a in agents:
            if a not in supported:
                out[command][a.name] = {"n/a": f"{a.kind} has no {command} command"}
        if not supported:
            continue
        samples = {a.name: [] for a in supported}
        for _ in range(cfg["startup_warmup"]):
            order = list(supported)
            rng.shuffle(order)
            for a in order:
                time_command_once(a, command, suite_tmp, gw)
        for _ in range(cfg["startup_runs"]):
            order = list(supported)
            rng.shuffle(order)
            for a in order:
                samples[a.name].append(time_command_once(a, command, suite_tmp, gw))
        for a in supported:
            out[command][a.name] = summary_or_na(samples[a.name], "command failed or timed out")
    true_path = "/usr/bin/true"
    entries = ["true"] + list(agents)
    samples = {e if isinstance(e, str) else e.name: [] for e in entries}
    def run_entry(entry):
        root, home, ws, tmp, env = prepare_run(suite_tmp, entry, gw) if not isinstance(entry, str) else (None, None, None, None, base_env())
        try:
            if isinstance(entry, str):
                root2 = Path(tempfile.mkdtemp(prefix="run-", dir=suite_tmp))
                home2 = root2 / "home"; home2.mkdir(mode=0o700)
                ws2 = root2 / "workspace"; ws2.mkdir()
                env["HOME"] = str(home2)
                env["TMPDIR"] = str(root2)
                ws = ws2
                root = root2
            start = time.perf_counter()
            try:
                subprocess.run([entry if isinstance(entry, str) else entry.path, "--version"] if not isinstance(entry, str) else [true_path],
                               cwd=str(ws), env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            except (subprocess.TimeoutExpired, OSError):
                return None
            return (time.perf_counter() - start) * 1000.0
        finally:
            if root is not None:
                rm_tree(root)
    for _ in range(cfg["version_floor_warmup"]):
        order = list(entries)
        rng.shuffle(order)
        for e in order:
            run_entry(e)
    for _ in range(cfg["version_floor_runs"]):
        order = list(entries)
        rng.shuffle(order)
        for e in order:
            samples[e if isinstance(e, str) else e.name].append(run_entry(e))
    out["version_floor"] = {}
    for e in agents:
        out["version_floor"][e.name] = summary_or_na(samples[e.name], "version failed")
    out["true_floor"] = summary_or_na(samples["true"], "/usr/bin/true unavailable")
    return out


def measure_size(agents, cfg, rng, suite_tmp, gw):
    out = {}
    for a in agents:
        try:
            data = Path(a.path).read_bytes()
            out[a.name] = {
                "disk_bytes": len(data),
                "download_bytes": len(gzip.compress(data, 9, mtime=0)),
            }
        except OSError as exc:
            out[a.name] = {"n/a": f"cannot read binary: {exc}"}
    return out


# --- first bytes on terminal ------------------------------------------------

def first_bytes_once(agent, suite_tmp, gw, timeout=5.0):
    root, home, ws, tmp, env = prepare_run(suite_tmp, agent, gw)
    proc, master = start_pty(interactive_cmd(agent), ws, env)
    start = time.perf_counter()
    total = 0
    elapsed = None
    try:
        while time.perf_counter() - start < timeout:
            left = timeout - (time.perf_counter() - start)
            ready, _, _ = select.select([master], [], [], max(0.0, left))
            if not ready:
                continue
            try:
                data = os.read(master, 65536)
            except OSError:
                break
            if not data:
                break
            total += len(data)
            reply = query_replies(data)
            if reply:
                write_quiet(master, reply)
            if total >= 200:
                elapsed = (time.perf_counter() - start) * 1000.0
                break
    finally:
        kill_pty(proc, master)
        rm_tree(root)
    return elapsed


def measure_first_bytes(agents, cfg, rng, suite_tmp, gw):
    samples = {a.name: [] for a in agents}
    for _ in range(cfg["first_bytes_warmup"]):
        order = list(agents)
        rng.shuffle(order)
        for a in order:
            first_bytes_once(a, suite_tmp, gw)
    for _ in range(cfg["first_bytes_runs"]):
        order = list(agents)
        rng.shuffle(order)
        for a in order:
            samples[a.name].append(first_bytes_once(a, suite_tmp, gw))
    return {a.name: summary_or_na(samples[a.name], "no 200 bytes before timeout") for a in agents}


# --- interactive first frame and exit ---------------------------------------

def interactive_once(agent, cfg, suite_tmp, gw):
    root, home, ws, tmp, env = prepare_run(suite_tmp, agent, gw)
    marker = MARKERS[agent.kind].encode()
    master, slave = os.openpty()
    window = cfg["interactive_window"]
    eof_timeout = cfg["eof_timeout"]
    proc = None
    exited = False
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
        def child_setup():
            try:
                os.setsid()
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)
            except Exception:
                pass
        start = time.perf_counter()
        proc = subprocess.Popen(interactive_cmd(agent), cwd=str(ws), env=env, stdin=slave, stdout=slave,
                                stderr=slave, preexec_fn=child_setup, close_fds=True)
        os.close(slave)
        slave = None
        first_byte = first_frame = eof_sent = None
        exited_at = None
        seen = b""
        status = rusage = None
        timed_out = False
        while True:
            now = time.perf_counter()
            if eof_sent is None and now - start >= window:
                try:
                    os.write(master, b"\x04")
                except OSError:
                    pass
                eof_sent = time.perf_counter()
            ready, _, _ = select.select([master], [], [], 0.02)
            if ready:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    data = b""
                if data:
                    stamp = time.perf_counter()
                    if first_byte is None:
                        first_byte = stamp
                    seen = (seen + data)[-65536:]
                    reply = query_replies(data)
                    if reply:
                        write_quiet(master, reply)
                    if first_frame is None and marker in seen:
                        first_frame = stamp
            pid, st, ru = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                proc.returncode = os.waitstatus_to_exitcode(st)
                exited = True
                exited_at = time.perf_counter()
                status, rusage = st, ru
                break
            if eof_sent is not None and time.perf_counter() - eof_sent > eof_timeout:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    try:
                        proc.kill()
                    except Exception:
                        pass
                try:
                    _, st, ru = os.wait4(proc.pid, 0)
                    proc.returncode = -signal.SIGKILL
                    status, rusage = st, ru
                except ChildProcessError:
                    pass
                exited = True
                exited_at = time.perf_counter()
                timed_out = True
                break
        try:
            os.close(master)
        except OSError:
            pass
        master = None
        def ms(stamp):
            return None if stamp is None else round((stamp - start) * 1000.0, 3)
        max_rss = None
        if rusage is not None:
            raw = rusage.ru_maxrss
            max_rss = raw / (1024.0 * 1024.0) if sys.platform == "darwin" else raw / 1024.0
        return {
            "first_byte_ms": ms(first_byte),
            "first_frame_ms": ms(first_frame),
            "exit_after_eof_ms": None if eof_sent is None or timed_out else round((exited_at - eof_sent) * 1000.0, 3),
            "eof_sent": eof_sent is not None,
            "timed_out": timed_out,
            "cpu_ms": None if rusage is None else round((rusage.ru_utime + rusage.ru_stime) * 1000.0, 3),
            "max_rss_mib": None if max_rss is None else round(max_rss, 3),
            "status": None if status is None else (os.waitstatus_to_exitcode(status) if status >= 0 else status),
        }
    finally:
        if slave is not None:
            try:
                os.close(slave)
            except OSError:
                pass
        if master is not None:
            try:
                os.close(master)
            except OSError:
                pass
        if proc is not None and not exited:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                proc.wait(timeout=2)
            except Exception:
                pass
        rm_tree(root)


def measure_interactive(agents, cfg, rng, suite_tmp, gw):
    samples = {a.name: [] for a in agents}
    for _ in range(cfg["interactive_warmup"]):
        order = list(agents)
        rng.shuffle(order)
        for a in order:
            interactive_once(a, cfg, suite_tmp, gw)
    for _ in range(cfg["interactive_runs"]):
        order = list(agents)
        rng.shuffle(order)
        for a in order:
            samples[a.name].append(interactive_once(a, cfg, suite_tmp, gw))
    out = {}
    for a in agents:
        rows = samples[a.name]
        first_frame = [r["first_frame_ms"] for r in rows]
        exit_vals = [r["exit_after_eof_ms"] for r in rows]
        all_eof = [r for r in rows if r["eof_sent"]]
        out[a.name] = {
            "first_byte_ms": summary_or_na([r["first_byte_ms"] for r in rows], "no output before exit"),
            "first_frame_ms": summary_or_na(first_frame, "ready marker not seen"),
            "exit_after_eof_ms": summary_or_na(exit_vals, "did not exit after Ctrl+D"),
            "cpu_ms": summary_or_na([r["cpu_ms"] for r in rows], "no rusage"),
            "max_rss_mib": summary_or_na([r["max_rss_mib"] for r in rows], "no rusage"),
            "eof_runs": len(all_eof),
            "timed_out_runs": sum(1 for r in rows if r["timed_out"]),
            "runs": len(rows),
        }
    return out


# --- scripted ask helper ----------------------------------------------------

def launch_scripted(agent, gw, suite_tmp, kind, params, prompt, timeout,
                    extra_home=None, cwd_override=None, sample_memory=False):
    rid = "r" + secrets.token_hex(6)
    root, home, ws, tmp, env = prepare_run(suite_tmp, agent, gw, extra_home)
    cwd = cwd_override or ws
    try:
        params = dict(params)
        params.setdefault("workspace", str(cwd))
        params.setdefault("home", str(home))
        gw_register(gw, rid, kind, params)
        full_prompt = f"BENCHRUN:{rid} {prompt}"
        cmd = ask_cmd(agent, full_prompt)
        out_path = root / "stdout.txt"
        err_path = root / "stderr.txt"
        peak_rss = peak_foot = 0
        timed_out = False
        with open(out_path, "wb") as out, open(err_path, "wb") as err:
            started = time.monotonic()
            proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                                    stdout=out, stderr=err, start_new_session=True)
            try:
                if sample_memory:
                    expected_exe = os.path.realpath(agent.path)
                    while True:
                        exe = proc_exe(proc.pid)
                        if exe is None or exe == expected_exe:
                            m = proc_memory(proc.pid)
                            if m:
                                rss_b, foot_b = m
                                if rss_b:
                                    peak_rss = max(peak_rss, rss_b)
                                if foot_b:
                                    peak_foot = max(peak_foot, foot_b)
                        pid, st, ru = os.wait4(proc.pid, os.WNOHANG)
                        if pid == proc.pid:
                            code = os.waitstatus_to_exitcode(st)
                            proc.returncode = code
                            if ru is not None and ru.ru_maxrss:
                                final_rss = int(ru.ru_maxrss) * (1 if sys.platform == "darwin" else 1024)
                                peak_rss = max(peak_rss, final_rss)
                            break
                        if time.monotonic() - started > timeout:
                            timed_out = True
                            try:
                                os.killpg(proc.pid, signal.SIGKILL)
                            except (ProcessLookupError, PermissionError, OSError):
                                try:
                                    proc.kill()
                                except Exception:
                                    pass
                            try:
                                _, st, ru = os.wait4(proc.pid, 0)
                                code = os.waitstatus_to_exitcode(st)
                                proc.returncode = code
                            except ChildProcessError:
                                code = -signal.SIGKILL
                            break
                        time.sleep(0.005)
                else:
                    try:
                        code = proc.wait(timeout=timeout)
                    except subprocess.TimeoutExpired:
                        timed_out = True
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except (ProcessLookupError, PermissionError, OSError):
                            try:
                                proc.kill()
                            except Exception:
                                pass
                        code = proc.wait()
            finally:
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=2)
                    except Exception:
                        pass
        elapsed_ms = (time.monotonic() - started) * 1000.0
        try:
            state = gw_state(gw, rid)
        except Exception:
            state = {}
        stdout = out_path.read_text(errors="replace") if out_path.exists() else ""
        stderr = err_path.read_text(errors="replace") if err_path.exists() else ""
        rc_loads = 0
        try:
            rc_loads = len((home / "rc-loads.log").read_text().splitlines())
        except FileNotFoundError:
            pass
        return {
            "rid": rid, "code": code, "stdout": stdout, "stderr": stderr,
            "state": state, "timed_out": timed_out, "elapsed_ms": round(elapsed_ms, 3),
            "peak_rss_bytes": peak_rss, "peak_footprint_bytes": peak_foot,
            "rc_loads": rc_loads,
        }
    finally:
        rm_tree(root)


PROC_LIB = None
def proc_memory(pid):
    global PROC_LIB
    if sys.platform == "darwin":
        try:
            if PROC_LIB is None:
                PROC_LIB = ctypes.CDLL("/usr/lib/libproc.dylib")
            buf = ctypes.create_string_buffer(4096)
            r = PROC_LIB.proc_pid_rusage(ctypes.c_int(pid), ctypes.c_int(4), buf)
            if r != 0:
                return None
            vals = ctypes.cast(buf, ctypes.POINTER(ctypes.c_uint64))
            return int(vals[8]), int(vals[9])
        except Exception:
            return None
    try:
        with open(f"/proc/{pid}/status", "r", encoding="ascii") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024, None
    except OSError:
        pass
    return None


def proc_exe(pid):
    global PROC_LIB
    if sys.platform == "darwin":
        try:
            if PROC_LIB is None:
                PROC_LIB = ctypes.CDLL("/usr/lib/libproc.dylib")
            buf = ctypes.create_string_buffer(4096)
            n = PROC_LIB.proc_pidpath(ctypes.c_int(pid), buf, ctypes.c_uint32(4096))
            if n <= 0:
                return None
            return os.path.realpath(buf.value.decode("utf-8", "replace"))
        except Exception:
            return None
    try:
        return os.path.realpath(os.readlink(f"/proc/{pid}/exe"))
    except OSError:
        return None


# --- shell command overhead -------------------------------------------------

ALIASES = 400
FUNCTIONS = 300
PATH_EDITS = 40


def rcfixture_file(kind, marker, delay):
    lines = ["# Synthetic startup file for benchmarks shell command overhead."]
    for i in range(PATH_EDITS):
        entry = f"$HOME/bench-path/d{i:02d}"
        lines.append(f'PATH="{entry}:$PATH"' if i % 2 == 0 else f'PATH="$PATH:{entry}"')
    lines.append(f'PATH="$HOME/{marker}:$PATH"')
    lines.append("export PATH")
    lines.extend(f"alias bench_a{i}='printf %s {i}'" for i in range(ALIASES))
    lines.extend(f"bench_f{i}() {{ printf '%s\\n' \"fn{i} $*\"; }}" for i in range(FUNCTIONS))
    if delay > 0:
        lines.append(f"sleep {delay:g}")
    lines.append(f"printf '%s %s\\n' {kind} \"$$\" >> \"$HOME/rc-loads.log\"")
    return "\n".join(lines) + "\n"


def measure_shell(agents, cfg, rng, suite_tmp, gw):
    calls = cfg["shell_calls"]
    delay = cfg["shell_rc_delay"]
    out = {}
    order = list(agents)
    rng.shuffle(order)
    for agent in order:
        marker = "bench-marker-" + secrets.token_hex(4)
        def setup(home, ws, marker=marker):
            for i in range(PATH_EDITS):
                (home / "bench-path" / f"d{i:02d}").mkdir(parents=True)
            (home / marker).mkdir()
            (home / ".zshrc").write_text(rcfixture_file("zsh", marker, delay))
            (home / ".bashrc").write_text(rcfixture_file("bash", marker, delay))
            (home / ".bash_profile").write_text('. "$HOME/.bashrc"\n')
            (ws / "README.txt").write_text("shell command overhead fixture\n")
        timeout = calls * (delay + 0.5) + 45
        run = launch_scripted(agent, gw, suite_tmp, "shell",
                              {"calls": calls, "command": "ls"},
                              "Run the scripted shell commands until the fixture finishes.",
                              timeout, extra_home=setup)
        state = run["state"]
        arrivals = state.get("arrivals", [])
        rc_lines = state.get("rcLoads")
        if rc_lines is None:
            rc_lines = run.get("rc_loads", 0)
        reason = None
        if run["timed_out"]:
            reason = "scripted shell turn timed out"
        elif run["code"] != 0:
            reason = f"agent exited {run['code']}"
        elif not state.get("done"):
            reason = "scripted shell turn did not finish"
        elif len(arrivals) != calls + 2:
            reason = f"expected {calls + 2} requests, got {len(arrivals)}"
        if reason is not None:
            out[agent.name] = {"n/a": reason, "requests": len(arrivals), "rc_loads": rc_lines}
            continue
        per_call = [(arrivals[i] - arrivals[i - 1]) for i in range(1, calls + 1)]
        probe = arrivals[calls + 1] - arrivals[calls] if len(arrivals) > calls + 1 else None
        out[agent.name] = {
            "per_call_ms": summary_or_na(per_call, "not enough calls"),
            "path_probe_ms": summary_or_na([probe] if probe is not None else [], "no path probe"),
            "rc_loads": rc_lines,
            "requests": len(arrivals),
            "completed": True,
        }
    return out


# --- long scripted turn memory ----------------------------------------------

def measure_long_turn(agents, cfg, rng, suite_tmp, gw):
    steps = cfg["long_steps"]
    nbytes = cfg["long_bytes"]
    out = {}
    order = list(agents)
    rng.shuffle(order)
    for agent in order:
        run = launch_scripted(agent, gw, suite_tmp, "long",
                              {"steps": steps, "bytes": nbytes},
                              "Read the changing evidence file until the fixture finishes.",
                              cfg["long_timeout"], sample_memory=True)
        state = run["state"]
        arrivals = state.get("arrivals", [])
        completed = (not run["timed_out"] and run["code"] == 0 and state.get("done")
                     and len(arrivals) == steps + 1)
        reason = None
        if run["timed_out"]:
            reason = "long scripted turn timed out"
        elif run["code"] != 0:
            reason = f"agent exited {run['code']}"
        elif not state.get("done"):
            reason = "long scripted turn did not finish"
        elif len(arrivals) != steps + 1:
            reason = f"expected {steps + 1} requests, got {len(arrivals)}"
        rss_mib = run["peak_rss_bytes"] / (1024.0 * 1024.0) if run["peak_rss_bytes"] else None
        foot_mib = run["peak_footprint_bytes"] / (1024.0 * 1024.0) if run["peak_footprint_bytes"] else None
        if reason is not None:
            out[agent.name] = {"n/a": reason, "steps_requested": steps,
                               "requests": len(arrivals), "completed": False}
            continue
        out[agent.name] = {
            "max_rss_mib": summary_or_na([round(rss_mib, 3)] if rss_mib is not None else [], "no RSS sample"),
            "max_footprint_mib": summary_or_na([round(foot_mib, 3)] if foot_mib is not None else [], "footprint unavailable on this platform"),
            "steps_requested": steps,
            "requests": len(arrivals),
            "elapsed_ms": summary_or_na([run["elapsed_ms"]], "no elapsed time"),
            "completed": True,
        }
    return out


# --- first request bytes ----------------------------------------------------

FIRST_REQUEST_FIXTURES = [
    ("blank", False, {}),
    ("code", True, {"src/math.ts": "export const add = (a: number, b: number) => a + b;\n"}),
    ("rules", True, {"AGENTS.md": "Use the project formatter. Check any changed behavior.\n"}),
    ("code-and-rules", True, {
        "src/math.ts": "export const add = (a: number, b: number) => a + b;\n",
        "AGENTS.md": "Use the project formatter. Check any changed behavior.\n",
    }),
]


def measure_first_request(agents, cfg, rng, suite_tmp, gw):
    out = {}
    repeats = max(1, int(cfg["first_request_repeats"]))
    tasks = [(fixture, agent) for fixture in FIRST_REQUEST_FIXTURES for agent in agents]
    for fixture_name, use_git, files in FIRST_REQUEST_FIXTURES:
        out[fixture_name] = {}
    for _ in range(repeats):
        order = list(tasks)
        rng.shuffle(order)
        for (fixture_name, use_git, files), agent in order:
            def setup(home, ws, files=files, use_git=use_git):
                for rel, content in files.items():
                    p = ws / rel
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(content)
                if use_git:
                    try:
                        subprocess.run(["git", "init", "-q"], cwd=str(ws),
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                    except Exception:
                        pass
            try:
                run = launch_scripted(agent, gw, suite_tmp, "capture", {},
                                      "Reply with one word.", 30, extra_home=setup)
                state = run["state"]
                size = state.get("firstRequestBytes")
                if size is None:
                    val = {"n/a": f"no request captured (exit {run['code']})"}
                else:
                    val = int(size)
            except Exception as exc:
                val = {"n/a": f"failed: {exc}"}
            cur = out[fixture_name].get(agent.name)
            if cur is None:
                out[fixture_name][agent.name] = val
            elif isinstance(cur, list):
                cur.append(val)
                out[fixture_name][agent.name] = cur
            else:
                out[fixture_name][agent.name] = [cur, val]
    for fixture_name, _, _ in FIRST_REQUEST_FIXTURES:
        for agent in agents:
            val = out[fixture_name][agent.name]
            if isinstance(val, list):
                nums = [x for x in val if isinstance(x, int)]
                out[fixture_name][agent.name] = int(statistics.median(nums)) if nums else {"n/a": "no captures"}
    return out


# --- idle session memory ----------------------------------------------------

def idle_once(agent, cfg, suite_tmp, gw):
    seconds = cfg["idle_seconds"]
    root, home, ws, tmp, env = prepare_run(suite_tmp, agent, gw)
    proc, master = start_pty(interactive_cmd(agent), ws, env)
    start = time.perf_counter()
    rss = foot = None
    exited = False
    try:
        while time.perf_counter() - start < seconds:
            left = seconds - (time.perf_counter() - start)
            ready, _, _ = select.select([master], [], [], max(0.0, left))
            if not ready:
                continue
            try:
                data = os.read(master, 65536)
            except OSError:
                data = b""
            if not data:
                exited = True
                break
            reply = query_replies(data)
            if reply:
                write_quiet(master, reply)
        if not exited and proc.poll() is None:
            m = proc_memory(proc.pid)
            if m:
                rss_b, foot_b = m
                rss = rss_b / (1024.0 * 1024.0) if rss_b else None
                foot = foot_b / (1024.0 * 1024.0) if foot_b else None
    finally:
        kill_pty(proc, master)
        rm_tree(root)
    return rss, foot


def measure_idle(agents, cfg, rng, suite_tmp, gw):
    runs = max(1, int(cfg["idle_runs"]))
    samples = {a.name: {"rss": [], "foot": []} for a in agents}
    for _ in range(runs):
        order = list(agents)
        rng.shuffle(order)
        for a in order:
            rss, foot = idle_once(a, cfg, suite_tmp, gw)
            samples[a.name]["rss"].append(None if rss is None else round(rss, 3))
            samples[a.name]["foot"].append(None if foot is None else round(foot, 3))
    out = {}
    for a in agents:
        rss = summary_or_na(samples[a.name]["rss"], "session not running at sample time")
        foot_reason = "footprint unavailable on this platform"
        if "n/a" in rss and all(v is None for v in samples[a.name]["foot"]):
            foot_reason = "session not running at sample time"
        out[a.name] = {
            "rss_mib": rss,
            "footprint_mib": summary_or_na(samples[a.name]["foot"], foot_reason),
            "idle_seconds": cfg["idle_seconds"],
            "runs": runs,
        }
    return out


# --- minimal terminal screen and streamed reply latency ---------------------

import codecs


class Screen:
    def __init__(self, rows=ROWS, cols=COLS):
        self.rows = rows
        self.cols = cols
        self.grid = [[" "] * cols for _ in range(rows)]
        self.r = 0
        self.c = 0
        self.saved = (0, 0)
        self.buf = ""
        self.dec = codecs.getincrementaldecoder("utf-8")("replace")

    def clear(self):
        self.grid = [[" "] * self.cols for _ in range(self.rows)]
        self.r = 0
        self.c = 0

    def lf(self):
        self.r += 1
        if self.r >= self.rows:
            self.grid.pop(0)
            self.grid.append([" "] * self.cols)
            self.r = self.rows - 1

    def csi(self, seq, final):
        private = seq.startswith("?")
        core = seq[1:] if private else seq
        try:
            raw = [int(x) if x.isdigit() else 0 for x in core.split(";")] if core else []
        except ValueError:
            raw = []
        def arg(i, default=1):
            if i < len(raw) and raw[i] > 0:
                return raw[i]
            return default
        if final in "Hf":
            self.r = min(self.rows - 1, max(0, arg(0) - 1))
            self.c = min(self.cols - 1, max(0, arg(1) - 1))
        elif final == "A":
            self.r = max(0, self.r - arg(0))
        elif final == "B":
            self.r = min(self.rows - 1, self.r + arg(0))
        elif final == "C":
            self.c = min(self.cols - 1, self.c + arg(0))
        elif final == "D":
            self.c = max(0, self.c - arg(0))
        elif final == "E":
            self.r = min(self.rows - 1, self.r + arg(0)); self.c = 0
        elif final == "F":
            self.r = max(0, self.r - arg(0)); self.c = 0
        elif final == "G":
            self.c = min(self.cols - 1, max(0, arg(0) - 1))
        elif final == "d":
            self.r = min(self.rows - 1, max(0, arg(0) - 1))
        elif final == "J":
            mode = raw[0] if raw else 0
            if mode in (2, 3):
                self.clear()
            elif mode == 0:
                for x in range(self.c, self.cols):
                    self.grid[self.r][x] = " "
                for y in range(self.r + 1, self.rows):
                    self.grid[y] = [" "] * self.cols
            elif mode == 1:
                for y in range(0, self.r):
                    self.grid[y] = [" "] * self.cols
                for x in range(0, self.c + 1):
                    self.grid[self.r][x] = " "
        elif final == "K":
            mode = raw[0] if raw else 0
            if mode == 0:
                for x in range(self.c, self.cols):
                    self.grid[self.r][x] = " "
            elif mode == 1:
                for x in range(0, self.c + 1):
                    self.grid[self.r][x] = " "
            elif mode == 2:
                self.grid[self.r] = [" "] * self.cols
        elif final == "X":
            n = arg(0)
            for x in range(self.c, min(self.cols, self.c + n)):
                self.grid[self.r][x] = " "
        elif final == "P":
            n = arg(0)
            row = self.grid[self.r]
            del row[self.c:self.c + n]
            row.extend([" "] * n)
        elif final == "@":
            n = arg(0)
            row = self.grid[self.r]
            for _ in range(n):
                row.insert(self.c, " ")
            del row[self.cols:]
        elif final == "L":
            n = arg(0)
            for _ in range(n):
                self.grid.insert(self.r, [" "] * self.cols)
                self.grid.pop()
        elif final == "M":
            n = arg(0)
            for _ in range(n):
                self.grid.pop(self.r)
                self.grid.append([" "] * self.cols)
        elif final in "hl" and private:
            if ("1049" in core or "47" in core or "1047" in core) and final == "h":
                self.clear()
        elif final == "s":
            self.saved = (self.r, self.c)
        elif final == "u":
            self.r, self.c = self.saved

    def feed(self, data):
        buf = self.buf + self.dec.decode(data)
        i = 0
        n = len(buf)
        while i < n:
            ch = buf[i]
            if ch == "\x1b":
                if i + 1 >= n:
                    break
                nxt = buf[i + 1]
                if nxt == "[":
                    j = i + 2
                    while j < n and not ("@" <= buf[j] <= "~"):
                        j += 1
                    if j >= n:
                        break
                    self.csi(buf[i + 2:j], buf[j])
                    i = j + 1
                    continue
                if nxt == "]":
                    j = i + 2
                    while j < n:
                        if buf[j] == "\x07":
                            break
                        if buf[j] == "\x1b" and j + 1 < n and buf[j + 1] == "\\":
                            break
                        j += 1
                    if j >= n:
                        break
                    i = j + (2 if buf[j] == "\x1b" else 1)
                    continue
                if nxt in ("P", "^", "_"):
                    j = i + 2
                    while j < n and not (buf[j] == "\x1b" and j + 1 < n and buf[j + 1] == "\\"):
                        j += 1
                    if j >= n:
                        break
                    i = j + 2
                    continue
                if nxt in "()*+":
                    if i + 2 >= n:
                        break
                    i += 3
                    continue
                if nxt == "7":
                    self.saved = (self.r, self.c)
                elif nxt == "8":
                    self.r, self.c = self.saved
                elif nxt == "M":
                    self.r = max(0, self.r - 1)
                elif nxt == "D":
                    self.lf()
                elif nxt == "E":
                    self.c = 0; self.lf()
                elif nxt == "c":
                    self.clear()
                i += 2
                continue
            if ch == "\r":
                self.c = 0
            elif ch == "\n":
                self.lf()
            elif ch == "\b":
                self.c = max(0, self.c - 1)
            elif ch == "\t":
                self.c = min(self.cols - 1, (self.c // 8 + 1) * 8)
            elif ord(ch) >= 32 and ch != "\x7f":
                if self.c >= self.cols:
                    self.c = 0
                    self.lf()
                if 0 <= self.r < self.rows:
                    self.grid[self.r][self.c] = ch
                self.c += 1
            i += 1
        self.buf = buf[i:]

    def text(self):
        return "\n".join("".join(row).rstrip() for row in self.grid)


STREAM_REPLY = (
    "Streaming **bold words** and `inline code` with a [link](https://example.com) here.\n\n"
    "## Heading\n\n- item one\n- item two\n\n```zig\nconst x = 1;\n```\n\n"
    "| a | b |\n|---|---|\n| 1 | 2 |\n\nTitle line\n===\n\nEnd *italic* text.\n"
)
RAW_MARKS = [
    re.compile(r"\*\*"),
    re.compile(r"`"),
    re.compile(r"\[[^\]]*\]\("),
    re.compile(r"^\s*={3,}\s*$"),
    re.compile(r"^\s*\|.*\|\s*$"),
]
STREAM_END_RE = re.compile(r"End \*?italic\*? text\.")


def stream_pieces(text):
    return re.findall(r"[^ ]+ ?", text)


def normalize_word(raw):
    return re.sub(r"[^A-Za-z0-9]", "", raw)


def delta_words(delta):
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", delta)
    s = s.replace("*", "").replace("`", "")
    out = []
    for token in s.split():
        w = normalize_word(token)
        if w:
            out.append(w)
    return out


def expected_words(pieces):
    seen = {}
    words = []
    for delta_index, piece in enumerate(pieces):
        for text in delta_words(piece):
            occurrence = seen.get(text, 0) + 1
            seen[text] = occurrence
            words.append({"text": text, "occurrence": occurrence, "delta": delta_index})
    return words


def visible_counts(plain):
    counts = {}
    for token in re.split(r"\s+", plain):
        w = normalize_word(token)
        if w:
            counts[w] = counts.get(w, 0) + 1
    return counts


def has_raw_mark(plain):
    for line in plain.splitlines():
        for mark in RAW_MARKS:
            if mark.search(line):
                return True
    return False


def stream_once(agent, cfg, suite_tmp, gw):
    rid = "s" + secrets.token_hex(6)
    root, home, ws, tmp, env = prepare_run(suite_tmp, agent, gw)
    proc = None
    master = None
    screen = Screen()
    try:
        gw_register(gw, rid, "stream", {"workspace": str(ws)})
        proc, master = start_pty(interactive_cmd(agent), ws, env)
        marker = MARKERS[agent.kind].encode()
        seen = b""
        ready = False
        ready_deadline = time.time() + 8.0
        while time.time() < ready_deadline:
            if proc.poll() is not None:
                return None, "interactive session exited before prompt"
            ready_fds, _, _ = select.select([master], [], [], 0.05)
            if not ready_fds:
                continue
            try:
                data = os.read(master, 65536)
            except OSError:
                data = b""
            if not data:
                break
            seen = (seen + data)[-65536:]
            reply = query_replies(data)
            if reply:
                write_quiet(master, reply)
            screen.feed(data)
            if marker in seen:
                ready = True
                break
        if not ready:
            return None, "ready marker not seen before prompt"
        base_counts = visible_counts(screen.text())
        prompt = f"BENCHRUN:{rid} go"
        try:
            os.write(master, prompt.encode() + b"\r")
        except OSError:
            return None, "could not type prompt into terminal"
        pieces = stream_pieces(STREAM_REPLY)
        expected = expected_words(pieces)
        frames = []
        last_plain = None
        done_at = None
        deadline = time.time() + 30.0
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            ready_fds, _, _ = select.select([master], [], [], 0.02)
            if ready_fds:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    data = b""
                if data:
                    reply = query_replies(data)
                    if reply:
                        write_quiet(master, reply)
                    screen.feed(data)
            plain = screen.text()
            if plain != last_plain:
                last_plain = plain
                at = time.time() * 1000.0
                frames.append((at, plain))
                if STREAM_END_RE.search(plain):
                    done_at = at
                    break
        try:
            state = gw_state(gw, rid)
        except Exception:
            state = {}
        delta_times = state.get("deltaTimes") or []
        if len(delta_times) < len(pieces):
            return None, "streamed reply did not reach the terminal"
        if not frames:
            return None, "no terminal frames after prompt"
        counts = [visible_counts(plain) for _, plain in frames]
        visible = []
        missing = 0
        for word in expected:
            need = base_counts.get(word["text"], 0) + word["occurrence"]
            found = None
            for idx, count in enumerate(counts):
                if count.get(word["text"], 0) >= need:
                    found = frames[idx][0]
                    break
            if found is None:
                missing += 1
            else:
                visible.append((word["delta"], found))
        if not visible:
            return None, "no reply words shown on screen"
        if len(visible) < max(1, len(expected) // 2):
            return None, "most reply words never shown on screen"
        origin = delta_times[0]
        first_word = visible[0][1] - origin
        full_done = done_at if done_at is not None else visible[-1][1]
        full_reply = full_done - origin
        lags = [at - delta_times[delta_index] for delta_index, at in visible]
        raw_frames = sum(1 for _, plain in frames if has_raw_mark(plain))
        return {
            "first_word_ms": round(first_word, 3),
            "full_reply_ms": round(full_reply, 3),
            "per_word_lag_ms": round(statistics.median(lags), 3),
            "raw_mark_frames": raw_frames,
            "words": len(expected),
            "missing_words": missing,
            "frames": len(frames),
        }, None
    except Exception as exc:
        return None, f"stream run failed: {exc}"
    finally:
        kill_pty(proc, master)
        rm_tree(root)


def measure_stream(agents, cfg, rng, suite_tmp, gw):
    samples = {a.name: [] for a in agents}
    errors = {a.name: [] for a in agents}
    for _ in range(cfg["stream_warmup"]):
        order = list(agents)
        rng.shuffle(order)
        for a in order:
            stream_once(a, cfg, suite_tmp, gw)
    for _ in range(cfg["stream_runs"]):
        order = list(agents)
        rng.shuffle(order)
        for a in order:
            row, err = stream_once(a, cfg, suite_tmp, gw)
            if row is None:
                errors[a.name].append(err or "failed")
            else:
                samples[a.name].append(row)
    out = {}
    for a in agents:
        rows = samples[a.name]
        reason = errors[a.name][-1] if errors[a.name] else "stream run failed"
        if not rows:
            out[a.name] = {
                "first_word_ms": {"n/a": reason},
                "per_word_lag_ms": {"n/a": reason},
                "full_reply_ms": {"n/a": reason},
                "raw_mark_frames": {"n/a": reason},
                "runs": 0,
            }
            continue
        out[a.name] = {
            "first_word_ms": summary_or_na([r["first_word_ms"] for r in rows], reason),
            "per_word_lag_ms": summary_or_na([r["per_word_lag_ms"] for r in rows], reason),
            "full_reply_ms": summary_or_na([r["full_reply_ms"] for r in rows], reason),
            "raw_mark_frames": summary_or_na([r["raw_mark_frames"] for r in rows], reason),
            "runs": len(rows),
            "failed_runs": len(errors[a.name]),
        }
    return out


# --- grep content search vs local floor -------------------------------------

NEEDLE = "UNIQUE_NEEDLE_7f3a"
FILLER_LINE = "total_value = compute_total(item_list, scale_factor) + offset\n"
FILES_PER_FOLDER = 100
FOLDERS_PER_PACKAGE = 10


def make_grep_tree(root, file_count):
    root.mkdir(parents=True, exist_ok=True)
    body = FILLER_LINE * 30
    files_per_package = FILES_PER_FOLDER * FOLDERS_PER_PACKAGE
    for index in range(file_count):
        package = index // files_per_package
        folder = (index // FILES_PER_FOLDER) % FOLDERS_PER_PACKAGE
        file = index % FILES_PER_FOLDER
        d = root / f"pkg_{package:02d}" / f"mod_{folder}"
        if file == 0:
            d.mkdir(parents=True, exist_ok=True)
        (d / f"file_{file:03d}.py").write_text(body)
    (root / "pkg_00").mkdir(parents=True, exist_ok=True)
    (root / "pkg_00" / "needle.py").write_text(NEEDLE + " here\n")
    return file_count + 1


def local_floor_once(tree, rg_path):
    start = time.perf_counter()
    if rg_path:
        p = subprocess.run([rg_path, "-l", "-F", "--hidden", "--no-ignore", "--no-messages",
                            NEEDLE, str(tree)],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=120)
        dt = (time.perf_counter() - start) * 1000.0
        if p.returncode != 0 or b"needle.py" not in p.stdout:
            return None
        return dt
    # Fallback native-ish floor: read every file with a small thread pool.
    from concurrent.futures import ThreadPoolExecutor
    paths = []
    for dirpath, _, names in os.walk(tree):
        for name in names:
            paths.append(os.path.join(dirpath, name))
    def scan(path):
        with open(path, "rb") as f:
            return f.read().find(NEEDLE.encode()) >= 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        found = list(pool.map(scan, paths))
    dt = (time.perf_counter() - start) * 1000.0
    if sum(1 for x in found if x) != 1:
        return None
    return dt


def measure_grep(agents, cfg, rng, suite_tmp, gw):
    rg_path = shutil.which("rg")
    if not rg_path and os.path.exists("/opt/homebrew/bin/rg"):
        rg_path = "/opt/homebrew/bin/rg"
    method = "rg -l -F --hidden --no-ignore" if rg_path else "python threaded read"
    files = int(cfg["grep_files"])
    rounds = max(1, int(cfg["grep_rounds"]))
    agent_rounds = max(1, int(cfg["grep_agent_rounds"]))
    out = {}
    order = list(agents)
    rng.shuffle(order)
    for agent in order:
        tree = Path(tempfile.mkdtemp(prefix="grep-", dir=suite_tmp))
        try:
            total_files = make_grep_tree(tree, files)
            floor_samples = []
            for _ in range(rounds):
                val = local_floor_once(tree, rg_path)
                if val is not None:
                    floor_samples.append(val)
            floor_summary = summary_or_na(floor_samples, "local floor failed")
            scan_samples = []
            last_reason = "grep tool turn incomplete"
            for _ in range(agent_rounds):
                run = launch_scripted(agent, gw, suite_tmp, "grep",
                                      {"needle": NEEDLE},
                                      "Find the scripted needle in the workspace.",
                                      90, cwd_override=str(tree))
                state = run["state"]
                gap = state.get("toolGapMs")
                arrivals = state.get("arrivals", [])
                if run["timed_out"]:
                    last_reason = "grep tool turn timed out"
                elif run["code"] != 0:
                    last_reason = f"grep tool turn exited {run['code']}"
                elif not state.get("done"):
                    last_reason = "grep tool turn did not finish"
                elif gap is None or len(arrivals) < 2:
                    last_reason = "agent did not return a tool result to the model"
                elif state.get("grepFound") is not True:
                    last_reason = "agent grep result did not include the needle file"
                    if state.get("grepNote"):
                        last_reason += ": " + str(state["grepNote"])
                else:
                    scan_samples.append(float(gap))
            scan_summary = summary_or_na(scan_samples, last_reason)
            ratio = None
            if "median" in scan_summary and isinstance(floor_summary, dict) and "median" in floor_summary:
                if floor_summary["median"] > 0:
                    ratio = round(scan_summary["median"] / floor_summary["median"], 3)
            out[agent.name] = {
                "scan_ms": scan_summary,
                "local_floor_ms": floor_summary,
                "ratio": ratio if ratio is not None else {"n/a": "scan or floor unavailable"},
                "fixture_files": total_files,
                "agent_rounds": len(scan_samples),
                "floor_rounds": len(floor_samples),
            }
        finally:
            rm_tree(tree)
    out["_meta"] = {"fixture_files": files + 1, "local_floor_method": method}
    return out


# --- markdown output --------------------------------------------------------

def fmt_num(value, digits=1):
    if isinstance(value, dict):
        if "n/a" in value:
            return "n/a (" + str(value["n/a"]) + ")"
        if "median" in value:
            def f(x):
                return f"{x:.{digits}f}" if isinstance(x, float) else str(x)
            return f"{f(value['median'])} [min {f(value['min'])}, p95 {f(value['p95'])}] n={value['runs']}"
        return str(value)
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |",
           "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        out.append("| " + " | ".join(str(x).replace("|", "\\|").replace("\n", " ") for x in row) + " |")
    return out


def render_markdown(results, agents):
    lines = ["# Agent benchmark", ""]
    meta = results["meta"]
    lines.append(f"- Started: {meta.get('started')}")
    if meta.get("finished"):
        lines.append(f"- Finished: {meta.get('finished')} ({meta.get('elapsed_seconds')} s)")
    lines.append(f"- Quick mode: {meta.get('quick')}")
    machine = meta.get("machine", {})
    lines.append(f"- Machine: {machine.get('platform')} / {machine.get('machine')} "
                 f"({machine.get('cpu', machine.get('processor', ''))}, {machine.get('cpu_count')} CPUs)")
    lb = meta.get("load_before", [])
    la = meta.get("load_after", [])
    lines.append(f"- Load average: before {lb[0]:.2f}, after {la[0]:.2f}" if la else
                 f"- Load average: before {lb[0]:.2f}")
    lines.append("")
    lines.extend(md_table(
        ["Agent", "Kind", "Path", "Version", "SHA-256"],
        [[a.name, results["agents"][a.name]["kind"], results["agents"][a.name]["path"],
          results["agents"][a.name]["version"], results["agents"][a.name]["sha256"]]
         for a in agents],
    ))
    lines.append("")
    lines.append("Cells show median [min, p95] n=runs; n/a includes the reason.")
    lines.append("")
    metric_values = results["metrics"]

    if "startup" in metric_values:
        m = metric_values["startup"]
        lines.append("## Startup latency")
        lines.append("")
        rows = []
        for a in agents:
            rows.append([
                a.name,
                fmt_num(m["help"].get(a.name), 2),
                fmt_num(m["version"].get(a.name), 2),
                fmt_num(m["status"].get(a.name), 2),
                fmt_num(m["version_floor"].get(a.name), 2),
            ])
        lines.extend(md_table(
            ["Agent", "help (ms)", "version (ms)", "status-like (ms)",
             f"version, {results['meta']['config']['version_floor_runs']} runs (ms)"], rows))
        lines.append("")
        floor_runs = results["meta"]["config"]["version_floor_runs"]
        lines.append(f"- `/usr/bin/true` floor ({floor_runs} runs): {fmt_num(m.get('true_floor'), 2)}")
        lines.append("")

    if "size" in metric_values:
        m = metric_values["size"]
        lines.append("## Size")
        lines.append("")
        rows = []
        for a in agents:
            v = m.get(a.name, {})
            if "n/a" in v:
                rows.append([a.name, fmt_num(v), "n/a", fmt_num(v), "n/a"])
            else:
                rows.append([
                    a.name,
                    v["disk_bytes"], f"{v['disk_bytes'] / (1024*1024):.2f} MiB",
                    v["download_bytes"], f"{v['download_bytes'] / (1024*1024):.2f} MiB",
                ])
        lines.extend(md_table(
            ["Agent", "On disk (bytes)", "On disk", "Release download, gzip -9 (bytes)", "Download"], rows))
        lines.append("")

    if "first-bytes" in metric_values:
        m = metric_values["first-bytes"]
        lines.append("## Terminal first output")
        lines.append("")
        lines.extend(md_table(
            ["Agent", "Time to first 200 bytes on terminal (ms)"],
            [[a.name, fmt_num(m.get(a.name), 2)] for a in agents]))
        lines.append("")

    if "interactive" in metric_values:
        m = metric_values["interactive"]
        lines.append("## Interactive first frame and exit")
        lines.append("")
        rows = []
        for a in agents:
            v = m.get(a.name, {})
            rows.append([
                a.name,
                fmt_num(v.get("first_byte_ms"), 2),
                fmt_num(v.get("first_frame_ms"), 2),
                fmt_num(v.get("exit_after_eof_ms"), 2),
                fmt_num(v.get("cpu_ms"), 2),
                fmt_num(v.get("max_rss_mib"), 2),
                v.get("runs", 0),
            ])
        lines.extend(md_table(
            ["Agent", "First byte (ms)", "First frame (ms)", "Exit after Ctrl+D (ms)",
             "CPU (ms)", "Peak RSS (MiB)", "Runs"], rows))
        lines.append("")

    if "shell" in metric_values:
        m = metric_values["shell"]
        lines.append("## Shell command overhead (heavy startup files)")
        lines.append("")
        rows = []
        for a in agents:
            v = m.get(a.name, {})
            if "n/a" in v:
                rows.append([a.name, fmt_num(v), "n/a", "n/a", v.get("requests", "n/a"),
                             "n/a (" + str(v["n/a"]) + ")"])
            else:
                rows.append([
                    a.name,
                    fmt_num(v.get("per_call_ms"), 2),
                    fmt_num(v.get("path_probe_ms"), 2),
                    v.get("rc_loads"),
                    v.get("requests"),
                    "yes" if v.get("completed") else "no",
                ])
        lines.extend(md_table(
            ["Agent", "Per-call ms", "PATH probe ms", "Startup-file loads", "Requests", "Completed"], rows))
        lines.append("")

    if "long-turn" in metric_values:
        m = metric_values["long-turn"]
        lines.append("## Long scripted turn memory")
        lines.append("")
        rows = []
        for a in agents:
            v = m.get(a.name, {})
            if "n/a" in v:
                rows.append([a.name, "n/a", "n/a", f"{v.get('requests', 'n/a')}/{v.get('steps_requested', 'n/a')}",
                             "n/a (" + str(v["n/a"]) + ")"])
            else:
                rows.append([
                    a.name,
                    fmt_num(v.get("max_rss_mib"), 2),
                    fmt_num(v.get("max_footprint_mib"), 2),
                    f"{v.get('requests', 'n/a')}/{v.get('steps_requested', 'n/a')}",
                    "yes" if v.get("completed") else "no",
                ])
        lines.extend(md_table(
            ["Agent", "Peak RSS (MiB)", "Peak footprint (MiB)", "Requests/steps", "Completed"], rows))
        lines.append("")

    if "stream" in metric_values:
        m = metric_values["stream"]
        lines.append("## Streamed reply screen latency")
        lines.append("")
        rows = []
        for a in agents:
            v = m.get(a.name, {})
            rows.append([
                a.name,
                fmt_num(v.get("first_word_ms"), 2),
                fmt_num(v.get("per_word_lag_ms"), 2),
                fmt_num(v.get("full_reply_ms"), 2),
                fmt_num(v.get("raw_mark_frames"), 2),
                v.get("runs", 0),
            ])
        lines.extend(md_table(
            ["Agent", "First word (ms)", "Per-word lag (ms)", "Full reply (ms)", "Raw-mark frames", "Runs"], rows))
        lines.append("")

    if "first-request" in metric_values:
        m = metric_values["first-request"]
        lines.append("## First-request bytes")
        lines.append("")
        fixtures = [name for name, _, _ in FIRST_REQUEST_FIXTURES if name in m]
        rows = []
        for a in agents:
            row = [a.name]
            for fixture in fixtures:
                val = m.get(fixture, {}).get(a.name, {"n/a": "not measured"})
                row.append(fmt_num(val, 0))
            rows.append(row)
        lines.extend(md_table(["Agent"] + fixtures, rows))
        lines.append("")

    if "grep" in metric_values:
        m = metric_values["grep"]
        lines.append("## Grep content search vs local floor")
        lines.append("")
        rows = []
        for a in agents:
            v = m.get(a.name, {})
            rows.append([
                a.name,
                fmt_num(v.get("scan_ms"), 2),
                fmt_num(v.get("local_floor_ms"), 2),
                fmt_num(v.get("ratio"), 2),
                v.get("fixture_files", "n/a"),
            ])
        lines.extend(md_table(
            ["Agent", "Agent grep tool (ms)", "Local floor (ms)", "Ratio", "Files"], rows))
        meta2 = m.get("_meta", {})
        lines.append("")
        lines.append(f"- Local floor: {meta2.get('local_floor_method')}; fixture files: {meta2.get('fixture_files')}")
        lines.append("")

    if "idle" in metric_values:
        m = metric_values["idle"]
        lines.append("## Idle interactive session memory")
        lines.append("")
        rows = []
        for a in agents:
            v = m.get(a.name, {})
            rows.append([
                a.name,
                fmt_num(v.get("rss_mib"), 2),
                fmt_num(v.get("footprint_mib"), 2),
                v.get("idle_seconds", "n/a"),
                v.get("runs", 0),
            ])
        lines.extend(md_table(
            ["Agent", "RSS (MiB)", "Footprint (MiB)", "Idle seconds", "Runs"], rows))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--agents", required=True, help="NAME=PATH[,NAME=PATH...]")
    ap.add_argument("--only", default="", help="comma-separated metric names (default all)")
    ap.add_argument("--quick", action="store_true", help="fewer runs for development")
    ap.add_argument("--force", action="store_true", help="run even when load average is above 3.0")
    ap.add_argument("--output-dir", default="build/bench", help="output folder")
    args = ap.parse_args()
    agents = parse_agents(args.agents)
    metrics = ALL_METRICS if not args.only else [m.strip() for m in args.only.split(",") if m.strip()]
    unknown = [m for m in metrics if m not in ALL_METRICS]
    if unknown:
        raise SystemExit("unknown metric: " + ", ".join(unknown))
    cfg = dict(QUICK_CFG if args.quick else FULL_CFG)
    load_before = list(os.getloadavg())
    if load_before[0] > 3.0 and not args.force:
        raise SystemExit(f"load average {load_before[0]:.2f} is above 3.0; rerun with --force to override")
    random.seed()
    rng = random.Random()
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    suite_tmp = tempfile.mkdtemp(prefix="agent-bench-")
    gw_proc = None
    gw = None
    started = time.time()
    results = {
        "meta": {
            "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
            "machine": machine_info(),
            "quick": args.quick,
            "config": cfg,
            "metrics": metrics,
            "load_before": load_before,
        },
        "agents": {},
        "metrics": {},
    }
    try:
        gw_proc, gw = start_gateway()
        for a in agents:
            results["agents"][a.name] = {
                "path": a.path,
                "kind": a.kind,
                "sha256": file_sha256(a.path),
                "version": version_text(a),
            }
        dispatch = {
            "startup": measure_startup,
            "size": measure_size,
            "first-bytes": measure_first_bytes,
            "interactive": measure_interactive,
            "shell": measure_shell,
            "long-turn": measure_long_turn,
            "stream": measure_stream,
            "first-request": measure_first_request,
            "grep": measure_grep,
            "idle": measure_idle,
        }
        for name in metrics:
            print(f"[bench] {name} ...", flush=True)
            results["metrics"][name] = dispatch[name](agents, cfg, rng, suite_tmp, gw)
        results["meta"]["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        results["meta"]["load_after"] = list(os.getloadavg())
        results["meta"]["elapsed_seconds"] = round(time.time() - started, 1)
        md = render_markdown(results, agents)
        (out_dir / "results.md").write_text(md)
        (out_dir / "results.json").write_text(json.dumps(results, indent=2) + "\n")
        print(f"wrote {out_dir / 'results.md'}")
        print(f"wrote {out_dir / 'results.json'}")
    finally:
        stop_proc(gw_proc)
        rm_tree(suite_tmp)


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def version_text(agent):
    root = Path(tempfile.mkdtemp(prefix="ver-"))
    try:
        home = root / "home"; home.mkdir()
        ws = root / "ws"; ws.mkdir()
        env = base_env()
        env["HOME"] = str(home)
        env["TMPDIR"] = str(root)
        try:
            p = subprocess.run([agent.path, "--version"], cwd=str(ws), env=env,
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=5)
        except Exception:
            return "n/a"
        text = (p.stdout or p.stderr).decode("utf-8", "replace").strip()
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        return lines[0][:120] if lines else f"exit {p.returncode}"
    finally:
        rm_tree(root)


def machine_info():
    info = {
        "platform": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
    }
    try:
        p = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, timeout=2)
        if p.returncode == 0 and p.stdout.strip():
            info["cpu"] = p.stdout.strip()
    except Exception:
        pass
    return info


if __name__ == "__main__":
    main()
