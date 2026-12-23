#!/usr/bin/env python3
"""Benchmark coding agents on small repository tasks.

usage: run.py --agents typ0=PATH,fx=PATH,pikachu=PATH --model ID --runs 3
              [--tasks a,b] [--task-dir DIR]... [--dry] [--yes]
"""
import argparse
import concurrent.futures
import json
import math
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TASKS_DIR = ROOT / "tasks"
AGENT_TIMEOUT = 600.0
VERIFY_TIMEOUT = 120.0
EST_REQUESTS_PER_RUN = 10
EST_CONTEXT_TOKENS = 8000
EST_OUTPUT_TOKENS = 1000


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
        lowered = name.lower()
        if lowered == "fx" or lowered.startswith("fx-"):
            adapter = "fx"
        elif "pikachu" in lowered:
            adapter = "pikachu"
        else:
            adapter = "typ0"
        agents.append((name, resolved, adapter))
    if not agents:
        fail("--agents needs at least one NAME=PATH")
    return agents


def classify_task_dir(root, name, path, require_complete):
    if (path / "prompt.txt").exists():
        for needed in (path / "prompt.txt", path / "verify.py", path / "files"):
            if not needed.exists():
                fail(f"task {name} is missing {needed.name}")
        return {
            "name": name,
            "path": path,
            "format": "eval",
            "prompt": path / "prompt.txt",
            "verify": path / "verify.py",
            "files": path / "files",
        }
    if (path / "README.md").exists():
        for needed in (path / "README.md", path / "verify.sh"):
            if not needed.exists():
                fail(f"task {name} is missing {needed.name}")
        return {
            "name": name,
            "path": path,
            "format": "pikachu",
            "prompt": path / "README.md",
            "verify": path / "verify.sh",
            "files": None,
        }
    if require_complete:
        fail(f"task {name} has neither prompt.txt nor README.md")
    return None


def load_tasks(selected, task_dirs):
    roots = []
    for raw in task_dirs or [str(TASKS_DIR)]:
        root = Path(os.path.abspath(os.path.expanduser(raw)))
        if not root.is_dir():
            fail(f"missing tasks directory: {root}")
        roots.append(root)
    by_name = {}
    for root in roots:
        for path in sorted(root.iterdir()):
            if not path.is_dir():
                continue
            task = classify_task_dir(root, path.name, path, root == TASKS_DIR)
            if task is None:
                continue
            if task["name"] in by_name:
                fail(f"duplicate task name {task['name']!r} in {root}")
            by_name[task["name"]] = task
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


def task_start_files(task):
    if task["format"] == "eval":
        base = task["files"]
        return [p for p in base.rglob("*") if p.is_file()]
    base = task["path"]
    skip = {"README.md", "verify.sh"}
    return [
        p
        for p in base.rglob("*")
        if p.is_file() and p.relative_to(base).as_posix() not in skip
    ]


def task_language(task):
    for path in task_start_files(task):
        if path.suffix == ".js":
            return "JavaScript"
        if path.suffix == ".py":
            return "Python"
    return "Python" if task["format"] == "eval" else "Shell"


def task_files(task):
    return len(task_start_files(task))


def task_bytes(task):
    total = task["prompt"].stat().st_size
    for path in task_start_files(task):
        total += path.stat().st_size
    return total


def copy_task_files(task, workspace):
    if task["format"] == "eval":
        shutil.copytree(task["files"], workspace, dirs_exist_ok=True)
        return
    base = task["path"]
    skip = {"README.md", "verify.sh"}
    for path in task_start_files(task):
        relative = path.relative_to(base)
        if relative.as_posix() in skip:
            continue
        target = workspace / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def adapter_command(adapter, path, model, prompt):
    if adapter == "fx":
        return [path, "ask", "--json", "--full-access", "--model", model, prompt]
    if adapter == "pikachu":
        return [
            path,
            "-p",
            "vercel",
            "-m",
            model,
            "-e",
            "default",
            "-y",
            "--no-save",
            "--no-undo",
            "--no-mcp",
            "--plain",
            prompt,
        ]
    return [path, "ask", "--json", "--mode", "full", "--model", model, prompt]


def make_env(home, tmp, workspace, run_root, adapter, usage_log):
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
        "FX_DISABLE_KEYCHAIN": "1",
        "FX_AUTO_UPGRADE": "0",
        "FX_SOUND": "0",
        "FX_HERDR": "0",
    })
    if adapter == "pikachu":
        env.update({
            "PIKACHU_USAGE_LOG": str(usage_log),
            "PIKACHU_TEAM": "off",
            "PIKACHU_UI": "plain",
            "PIKACHU_APPROVALS": "yolo",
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


def as_float(value):
    number = as_number(value)
    if number is not None:
        return float(number)
    if isinstance(value, str):
        try:
            result = float(value)
        except ValueError:
            return None
        return result if math.isfinite(result) else None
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
        "cache_write": 0,
        "output": as_number(usage.get("output")),
        "reported_cost": None if micros is None else micros / 1_000_000.0,
    }


def parse_fx(result):
    usage = result.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    return {
        "final": result_text(result),
        "requests": as_number(result.get("steps")),
        "input": as_number(usage.get("input_tokens")),
        "cached": as_number(usage.get("cache_read_tokens")),
        "cache_write": as_number(usage.get("cache_write_tokens")) or 0,
        "output": as_number(usage.get("output_tokens")),
        "reported_cost": None,
    }


def clean_pikachu_output(text):
    lines = text.splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    if lines and re.match(r"^\s*[\d.]+s\s+·\s+\d+\s+request", lines[-1]):
        lines.pop()
    while lines and lines[0].startswith("saving a first copy of this project"):
        lines.pop(0)
    return "\n".join(lines)


def parse_pikachu(stdout, usage_path):
    entries = []
    if usage_path.is_file():
        for line in usage_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except (ValueError, TypeError):
                continue
            if isinstance(value, dict):
                entries.append(value)
    raw_input = 0
    cached = 0
    cache_write = 0
    output = 0
    for entry in entries:
        raw_input += as_number(entry.get("input")) or 0
        cached += as_number(entry.get("cache_read")) or 0
        cache_write += as_number(entry.get("cache_write")) or 0
        output += as_number(entry.get("output")) or 0
    has_usage = bool(entries)
    return {
        "final": clean_pikachu_output(stdout),
        "requests": len(entries) if has_usage else None,
        "input": raw_input + cached + cache_write if has_usage else None,
        "cached": cached if has_usage else None,
        "cache_write": cache_write,
        "output": output if has_usage else None,
        "reported_cost": None,
    }


def gateway_models_url():
    base = os.environ.get("AI_GATEWAY_BASE_URL", "").strip().rstrip("/")
    if not base:
        return "https://ai-gateway.vercel.sh/v1/models"
    if base.endswith("/models"):
        return base
    if base.endswith("/v1"):
        return base + "/models"
    return base + "/v1/models"


def fetch_model_pricing(model):
    url = gateway_models_url()
    headers = {"accept": "application/json"}
    key = os.environ.get("AI_GATEWAY_API_KEY", "").strip()
    if key:
        headers["authorization"] = f"Bearer {key}"
    try:
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except (OSError, ValueError, urllib.error.URLError) as error:
        return None, f"could not read gateway model prices from {url}: {error}"
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None, f"gateway model list at {url} has no data array"
    match = None
    for row in rows:
        if isinstance(row, dict) and row.get("id") == model:
            match = row
            break
    if match is None:
        short = model.split("/")[-1].lower()
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                continue
            if row["id"].split("/")[-1].lower() == short:
                match = row
                break
    if match is None:
        return None, f"model {model!r} is not listed by {url}"
    pricing = match.get("pricing")
    if not isinstance(pricing, dict):
        return None, f"model {model!r} has no gateway pricing"
    input_price = as_float(pricing.get("input"))
    output_price = as_float(pricing.get("output"))
    if input_price is None or output_price is None:
        return None, f"model {model!r} is missing input or output pricing"
    cache_read = as_float(pricing.get("input_cache_read"))
    cache_write = as_float(pricing.get("input_cache_write"))
    return {
        "input": input_price,
        "output": output_price,
        "cache_read": input_price if cache_read is None else cache_read,
        "cache_write": input_price if cache_write is None else cache_write,
    }, None


def compute_cost(pricing, parsed):
    if pricing is None:
        return None
    total_input = parsed.get("input")
    output = parsed.get("output")
    if total_input is None or output is None:
        return None
    cached = parsed.get("cached") or 0
    cache_write = parsed.get("cache_write") or 0
    uncached = max(0, total_input - cached - cache_write)
    return (
        uncached * pricing["input"]
        + cached * pricing["cache_read"]
        + cache_write * pricing["cache_write"]
        + output * pricing["output"]
    )


def run_verify(task, workspace, output_path, env):
    verify_env = env.copy()
    verify_env["EVAL_OUTPUT"] = str(output_path)
    command = (
        [sys.executable, str(task["verify"])]
        if task["format"] == "eval"
        else ["bash", str(task["verify"])]
    )
    try:
        proc = subprocess.Popen(
            command,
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


def run_once(task, agent, model, run_index, pricing):
    name, path, adapter = agent
    prompt = task["prompt"].read_text(encoding="utf-8")
    run_root = Path(tempfile.mkdtemp(prefix="eval-run-"))
    try:
        workspace = run_root / "workspace"
        home = run_root / "home"
        tmp = run_root / "tmp"
        workspace.mkdir()
        home.mkdir()
        tmp.mkdir()
        copy_task_files(task, workspace)
        usage_log = run_root / "pikachu-usage.jsonl"
        env = make_env(home, tmp, workspace, run_root, adapter, usage_log)
        command = adapter_command(adapter, path, model, prompt)
        seconds, stdout = invoke_agent(command, workspace, env, AGENT_TIMEOUT)
        if adapter == "pikachu":
            parsed = parse_pikachu(stdout, usage_log)
        else:
            result = parse_json_object(stdout)
            parsed = parse_fx(result) if adapter == "fx" else parse_typ0(result)
        cost = compute_cost(pricing, parsed)
        if cost is None:
            cost = parsed.get("reported_cost")
        output_path = run_root / "final_output.txt"
        output_path.write_text(parsed["final"], encoding="utf-8")
        passed = run_verify(task, workspace, output_path, env)
        return {
            "agent": name,
            "task": task["name"],
            "run": run_index,
            "passed": passed,
            "seconds": seconds,
            "requests": parsed["requests"],
            "input": parsed["input"],
            "cached": parsed["cached"],
            "output": parsed["output"],
            "cost": cost,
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
    return "n/a" if value is None else f"{value:.6f}"


def estimate_cost(tasks, agents, runs, pricing):
    if pricing is None:
        return None
    total = 0.0
    for task in tasks:
        task_tokens = max(1, task_bytes(task) // 4)
        per_request_input = EST_CONTEXT_TOKENS + task_tokens
        input_tokens = EST_REQUESTS_PER_RUN * per_request_input
        output_tokens = EST_REQUESTS_PER_RUN * EST_OUTPUT_TOKENS
        total += runs * len(agents) * (input_tokens * pricing["input"] + output_tokens * pricing["output"])
    return total


def print_estimate(tasks, agents, runs, pricing, pricing_error):
    estimate = estimate_cost(tasks, agents, runs, pricing)
    print(
        "Cost estimate (rough): "
        + ("n/a" if estimate is None else f"${estimate:.4f}")
        + f" for {len(tasks)} tasks x {runs} runs x {len(agents)} agents"
    )
    if pricing is None:
        print(f"Pricing: n/a ({pricing_error})")
    else:
        print(
            "Pricing: gateway rates "
            f"input ${pricing['input'] * 1_000_000:g}/M, output ${pricing['output'] * 1_000_000:g}/M; "
            f"assumes {EST_REQUESTS_PER_RUN} requests, {EST_CONTEXT_TOKENS} context tokens and "
            f"{EST_OUTPUT_TOKENS} output tokens per request"
        )


def print_dry(tasks, agents, runs, model, pricing, pricing_error):
    total = len(tasks) * runs * len(agents)
    print(f"Dry run: {len(tasks)} tasks x {runs} runs x {len(agents)} agents = {total} runs")
    print()
    print("| Agent | Adapter | Path |")
    print("| --- | --- | --- |")
    for name, path, adapter in agents:
        print(f"| {md_escape(name)} | {adapter} | {md_escape(path)} |")
    print()
    print("| Task | Format | Language | Files | Runs |")
    print("| --- | --- | --- | ---: | ---: |")
    for task in tasks:
        print(
            f"| {md_escape(task['name'])} | {task['format']} | {task_language(task)} | "
            f"{task_files(task)} | {runs} |"
        )
    print()
    print(f"Model: {model}")
    print_estimate(tasks, agents, runs, pricing, pricing_error)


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
            rs = [r for r in records if r["agent"] == name and r["task"] == task["name"]]
            passed = sum(1 for r in rs if r["passed"])
            cells.append(f"{passed}/{len(rs)}")
        print(f"| {md_escape(task['name'])} | " + " | ".join(cells) + " |")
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
    parser.add_argument(
        "--task-dir",
        action="append",
        default=None,
        help="task directory (repeatable); default is tools/eval/tasks",
    )
    parser.add_argument("--jobs", type=int, default=8, help="runs at the same time (default 8)")
    parser.add_argument("--dry", action="store_true", help="print the plan without running")
    parser.add_argument("--yes", action="store_true", help="confirm the estimated cost and run")
    args = parser.parse_args()
    if args.runs < 1:
        fail("--runs must be at least 1")
    if args.jobs < 1:
        fail("--jobs must be at least 1")
    model = args.model.strip()
    if not model:
        fail("--model must not be empty")
    agents = parse_agents(args.agents)
    tasks = load_tasks(args.tasks, args.task_dir)
    pricing, pricing_error = fetch_model_pricing(model)
    if args.dry:
        print_dry(tasks, agents, args.runs, model, pricing, pricing_error)
        return
    print_estimate(tasks, agents, args.runs, pricing, pricing_error)
    if not args.yes:
        fail("refusing to run without --yes after reviewing the cost estimate")
    if not os.environ.get("AI_GATEWAY_API_KEY", "").strip():
        fail("AI_GATEWAY_API_KEY is not set")
    plan = [(task, agent, run) for run in range(1, args.runs + 1) for task in tasks for agent in agents]
    records = []
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        jobs = [pool.submit(run_once, task, agent, model, run, pricing) for task, agent, run in plan]
        for job in concurrent.futures.as_completed(jobs):
            r = job.result()
            records.append(r)
            print(f"[{len(records)}/{len(plan)}] {r['agent']} {r['task']} {'yes' if r['passed'] else 'no'} {fmt_seconds(r['seconds'])}s", flush=True)
    print()
    print_report(records, tasks, agents)


if __name__ == "__main__":
    main()
