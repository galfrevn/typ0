"""Measure sandboxed command round trips through the Windows CLI and WinHTTP."""

import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from statistics import median
from time import perf_counter_ns


STEPS = [
    ("warmup", "echo amber>inside.txt && echo written", "written"),
    *[("echo", "echo violet", "violet"), ("type", "type inside.txt", "amber")] * 3,
    ("deny", r"echo blocked>..\outside.txt", None),
]


def response(i):
    if i == len(STEPS):
        delta, finish = {"content": "completed"}, "stop"
    else:
        args = {"command": STEPS[i][1], "timeout_ms": 5000}
        call = {"index": 0, "id": f"bench_{i}", "type": "function",
                "function": {"name": "bash", "arguments": json.dumps(args)}}
        delta, finish = {"tool_calls": [call]}, "tool_calls"
    events = ""
    for part, reason in [(delta, None), ({}, finish)]:
        choice = {"index": 0, "delta": part, "finish_reason": reason}
        events += "data: " + json.dumps({"choices": [choice]}) + "\n\n"
    return (events + "data: [DONE]\n\n").encode()


class Gateway(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def do_POST(self):
        now = perf_counter_ns()
        server = self.server
        i = len(server.samples)
        try:
            size = int(self.headers["Content-Length"])
            if self.path != "/v1/chat/completions" or not 0 < size <= 4194304:
                raise ValueError("unexpected request path or size")
            last = json.loads(self.rfile.read(size))["messages"][-1]
            if server.started:
                label, command, expected = STEPS[i]
                if last["role"] != "tool" or last["tool_call_id"] != f"bench_{i}":
                    raise ValueError(f"missing tool reply for {command!r}")
                text = last["content"].strip()
                valid = text.partition("\n")[0] == "Error: Exit 1" if expected is None else text == expected
                if not valid:
                    raise ValueError(f"{command!r} returned {text[:500]!r}")
                server.samples.append((label, (now - server.started) / 1e6))
            elif last["role"] != "user":
                raise ValueError("expected initial user prompt")
            data = response(len(server.samples))
        except Exception as exc:
            server.error = f"step {i}: {exc}"
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        server.started = perf_counter_ns()
        self.wfile.write(data)


def run(exe, root, server):
    project = root / "project"
    home = root / "home"
    project.mkdir()
    home.mkdir()
    keep = "OS SYSTEMROOT SYSTEMDRIVE WINDIR PROGRAMFILES PROGRAMFILES(X86) PROGRAMDATA PATH PATHEXT COMSPEC"
    env = {key: os.environ[key] for key in keep.split() if key in os.environ}
    for key in "HOME USERPROFILE APPDATA LOCALAPPDATA TMP TEMP".split():
        env[key] = str(home)
    env.update(BENCH_AGENT=str(exe), BENCH_PROJECT=str(project),
               BENCH_SCRIPT=str(Path(__file__).resolve().with_name("sandbox.ps1")),
               BENCH_BASE=f"http://127.0.0.1:{server.server_port}/v1",
               POWERSHELL_TELEMETRY_OPTOUT="1", POWERSHELL_UPDATECHECK="Off")
    script = ("& $env:BENCH_SCRIPT -Agent $env:BENCH_AGENT -Project $env:BENCH_PROJECT "
              "-Arguments @('ask','--mode','full','--base',$env:BENCH_BASE,'-m','local','go'); "
              "exit $LASTEXITCODE")
    server.samples, server.started, server.error = [], 0, ""
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    try:
        result = subprocess.run(["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
                                cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True)
    finally:
        server.shutdown()
    if (root / "outside.txt").exists():
        raise SystemExit("Sandbox wrote outside the checkout")
    if result.returncode or server.error or len(server.samples) != len(STEPS) or b"completed" not in result.stdout:
        sys.stderr.buffer.write(result.stdout + result.stderr)
        raise SystemExit(f"pwsh exit {result.returncode}, {len(server.samples)}/{len(STEPS)} replies. {server.error}")
    if (project / "inside.txt").read_bytes().strip() != b"amber":
        raise SystemExit("Unexpected checkout contents")
    timings = {label + "MedianMs": round(median(ms for name, ms in server.samples if name == label), 3)
               for label in ("echo", "type")}
    print(json.dumps(dict(timings, outsideWriteDenied=True)))


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.name != "nt":
        raise SystemExit("Run on Windows: python tools/windows/benchmark.py <agent.exe>")
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Gateway) as http:
        run(Path(sys.argv[1]).resolve(strict=True), Path(tmp), http)
