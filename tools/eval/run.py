#!/usr/bin/env python3
"""Benchmark coding agents on small repository tasks.

usage: run.py --agents typ0=PATH,fx=PATH --model ID --runs 3 [--tasks a,b] [--dry]
"""
import argparse
import json
import math
import os
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TASKS_DIR = ROOT / "tasks"
AGENT_TIMEOUT = 600.0
VERIFY_TIMEOUT = 120.0


def fail(message):
    sys.exit(f"eval: {message}")


def parse_agents(text):
    agents = []
    seen = set()
    for raw in text.split(","):
        part = raw.strip()
        if not part:
            fail("empty agent in --agents")
        name, sep, path = part.partition("=")
        name = name.strip()
        path = path.strip()
        if not sep or not name or not path:
            fail(f"bad agent spec {part!r}; expected NAME=PATH")
        if name in seen:
            fail(f"duplicate agent name {name!r}")
        seen.add(name)
        resolved = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(resolved):
            fail(f"not a file: {resolved}")
        if not os.access(resolved, os.X_OK):
            fail(f"not executable: {resolved}")
        adapter = "fx" if name.lower() == "fx" else "typ0"
        agents.append((name, resolved, adapter))
    if not agents:
        fail("--agents needs at least one NAME=PATH")
    return agents


def load_tasks(selected):
    if not TASKS_DIR.is_dir():
        fail(f"missing tasks directory: {TASKS_DIR}")
    by_name = {}
    for path in sorted(TASKS_DIR.iterdir()):
        if not path.is_dir():
            continue
        for needed in (path / "prompt.txt", path / "verify.py", path / "files"):
            if not needed.exists():
                fail(f"task {path.name} is missing {needed.name}")
        by_name[path.name] = path
    if selected.strip():
        names = []
        for name in selected.split(","):
            name = name.strip()
            if not name:
                continue
            if name not in by_name:
                fail(f"unknown task {name!r}; choose from: {', '.join(sorted(by_name))}")
            if name not in names:
                names.append(name)
        if not names:
            fail("--tasks selected no tasks")
        return [by_name[name] for name in names]
    if not by_name:
        fail("no tasks found")
    return [by_name[name] for name in sorted(by_name)]


def task_language(task):
    for path in (task / "files").rglob("*"):
        if path.suffix == ".js":
            return "JavaScript"
    return "Python"


def task_files(task):
    return sum(1 for path in (task / "files").rglob("*") if path.is_file())


def adapter_command(adapter, path, model, prompt):
    if adapter == "fx":
        return [path, "ask", "--json", "--full-access", "--model", model, prompt]
    return [path, "ask", "--json", "--mode", "full", "--model", model, prompt]


def make_env(home, tmp, workspace, run_root):
    env = os.environ.copy()
    home = Path(home)
    env.update({
        "HOME": str(home),
        "TMPDIR": str(tmp),
        "PWD": str(workspace),
        "TERM": "dumb",
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "GIT_CEILING_DIRECTORIES": str(run_root),
    })
    for key in ("PYTHONPATH", "PYTHONHOME", "NODE_OPTIONS", "NODE_PATH"):
        env.pop(key, None)
    return env


def kill_group(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, AttributeError):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def invoke_agent(command, cwd, env, timeout):
    start = time.monotonic()
    try:
        proc = subprocess.Popen(
            command,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=True,
        )
    except OSError:
        return time.monotonic() - start, ""
    try:
        stdout, _stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_group(proc.pid)
        stdout, _stderr = proc.communicate()
    return time.monotonic() - start, stdout or ""


def parse_json_object(text):
    stripped = text.strip()
    if not stripped:
        return {}
    try:
        value = json.loads(stripped)
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        pass
    for line in reversed(stripped.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            value = json.loads(line)
            return value if isinstance(value, dict) else {}
        except (ValueError, TypeError):
            continue
    return {}


def as_number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    return None


def result_text(result):
    for key in ("final_output", "output", "assistant_output"):
        value = result.get(key)
        if isinstance(value, str) and value.strip():
            return value
    value = result.get("final_output")
    return value if isinstance(value, str) else ""


def parse_typ0(result):
    usage = result.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    micros = as_number(usage.get("cost"))
    return {
        "final": result_text(result),
        "requests": as_number(result.get("steps")),
        "input": as_number(usage.get("input")),
        "cached": as_number(usage.get("cached")),
        "output": as_number(usage.get("output")),
        "cost": None if micros is None else micros / 1_000_000.0,
    }


def parse_fx(result):
    usage = result.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    return {
        "final": result_text(result),
        "requests": as_number(result.get("steps")),
        "input": as_number(usage.get("input_tokens")),
        "cached": as_number(usage.get("cache_read_tokens")),
        "output": as_number(usage.get("output_tokens")),
        "cost": None,
    }


def run_verify(task, workspace, output_path, env):
    verify_env = env.copy()
    verify_env["EVAL_OUTPUT"] = str(output_path)
    try:
        proc = subprocess.Popen(
            [sys.executable, str(task / "verify.py")],
            cwd=str(workspace),
            env=verify_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=True,
        )
    except OSError:
        return False
    try:
        proc.communicate(timeout=VERIFY_TIMEOUT)
    except subprocess.TimeoutExpired:
        kill_group(proc.pid)
        proc.communicate()
        return False
    return proc.returncode == 0


def run_once(task, agent, model, run_index):
    name, path, adapter = agent
    prompt = (task / "prompt.txt").read_text(encoding="utf-8")
    run_root = Path(tempfile.mkdtemp(prefix="eval-run-"))
    try:
        workspace = run_root / "workspace"
        home = run_root / "home"
        tmp = run_root / "tmp"
        workspace.mkdir()
        home.mkdir()
        tmp.mkdir()
        shutil.copytree(task / "files", workspace, dirs_exist_ok=True)
        env = make_env(home, tmp, workspace, run_root)
        command = adapter_command(adapter, path, model, prompt)
        seconds, stdout = invoke_agent(command, workspace, env, AGENT_TIMEOUT)
        result = parse_json_object(stdout)
        parsed = parse_fx(result) if adapter == "fx" else parse_typ0(result)
        output_path = run_root / "final_output.txt"
        output_path.write_text(parsed["final"], encoding="utf-8")
        passed = run_verify(task, workspace, output_path, env)
        return {
            "agent": name,
            "task": task.name,
            "run": run_index,
            "passed": passed,
            "seconds": seconds,
            "requests": parsed["requests"],
            "input": parsed["input"],
            "cached": parsed["cached"],
            "output": parsed["output"],
            "cost": parsed["cost"],
        }
    finally:
        shutil.rmtree(run_root, ignore_errors=True)


def md_escape(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def median_of(records, key):
    values = [r[key] for r in records if r[key] is not None]
    return statistics.median(values) if values else None


def fmt_count(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int):
        return str(value)
    return f"{value:g}"


def fmt_seconds(value):
    return "" if value is None else f"{value:.2f}"


def fmt_cost(value):
    return "" if value is None else f"{value:.6f}"


def print_dry(tasks, agents, runs, model):
    total = len(tasks) * runs * len(agents)
    print(f"Dry run: {len(tasks)} tasks x {runs} runs x {len(agents)} agents = {total} runs")
    print()
    print("| Agent | Adapter | Path |")
    print("| --- | --- | --- |")
    for name, path, adapter in agents:
        print(f"| {md_escape(name)} | {adapter} | {md_escape(path)} |")
    print()
    print("| Task | Language | Files | Runs |")
    print("| --- | --- | ---: | ---: |")
    for task in tasks:
        print(f"| {md_escape(task.name)} | {task_language(task)} | {task_files(task)} | {runs} |")
    print()
    print(f"Model: {model}")


def print_report(records, tasks, agents):
    print("| Agent | Pass rate | Median seconds | Median requests | Median input tokens | Median cached tokens | Median output tokens | Median cost (USD) |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for name, _path, _adapter in agents:
        rs = [r for r in records if r["agent"] == name]
        passed = sum(1 for r in rs if r["passed"])
        rate = f"{passed}/{len(rs)} ({100.0 * passed / len(rs):.1f}%)" if rs else "0/0"
        print(
            f"| {md_escape(name)} | {rate} | {fmt_seconds(median_of(rs, 'seconds'))} | "
            f"{fmt_count(median_of(rs, 'requests'))} | {fmt_count(median_of(rs, 'input'))} | "
            f"{fmt_count(median_of(rs, 'cached'))} | {fmt_count(median_of(rs, 'output'))} | "
            f"{fmt_cost(median_of(rs, 'cost'))} |"
        )
    print()
    header = "| Task | " + " | ".join(md_escape(name) for name, _p, _a in agents) + " |"
    print(header)
    print("| --- | " + " | ".join("---:" for _ in agents) + " |")
    for task in tasks:
        cells = []
        for name, _path, _adapter in agents:
            rs = [r for r in records if r["agent"] == name and r["task"] == task.name]
            passed = sum(1 for r in rs if r["passed"])
            cells.append(f"{passed}/{len(rs)}")
        print(f"| {md_escape(task.name)} | " + " | ".join(cells) + " |")
    print()
    print("| Agent | Task | Run | Passed | Seconds | Requests | Input | Cached | Output | Cost |")
    print("| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for r in records:
        passed = "yes" if r["passed"] else "no"
        print(
            f"| {md_escape(r['agent'])} | {md_escape(r['task'])} | {r['run']} | {passed} | "
            f"{fmt_seconds(r['seconds'])} | {fmt_count(r['requests'])} | {fmt_count(r['input'])} | "
            f"{fmt_count(r['cached'])} | {fmt_count(r['output'])} | {fmt_cost(r['cost'])} |"
        )


def main():
    parser = argparse.ArgumentParser(description="Compare coding agents on small tasks.")
    parser.add_argument("--agents", required=True, help="comma-separated NAME=PATH entries")
    parser.add_argument("--model", required=True, help="model id passed to every agent")
    parser.add_argument("--runs", type=int, default=1, help="runs per task and agent")
    parser.add_argument("--tasks", default="", help="comma-separated task names")
    parser.add_argument("--dry", action="store_true", help="print the plan without running")
    args = parser.parse_args()
    if args.runs < 1:
        fail("--runs must be at least 1")
    model = args.model.strip()
    if not model:
        fail("--model must not be empty")
    agents = parse_agents(args.agents)
    tasks = load_tasks(args.tasks)
    if args.dry:
        print_dry(tasks, agents, args.runs, model)
        return
    records = []
    for run_index in range(1, args.runs + 1):
        for task in tasks:
            for agent in agents:
                records.append(run_once(task, agent, model, run_index))
    print_report(records, tasks, agents)


if __name__ == "__main__":
    main()
