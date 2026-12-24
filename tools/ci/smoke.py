#!/usr/bin/env python3
"""Runs a built typ0 against a scripted local gateway: one headless task and one interactive session.

usage: smoke.py PATH_TO_TYP0
"""
import http.server, json, os, pty, select, struct, subprocess, sys, tempfile, termios, threading, time, fcntl

binary = os.path.abspath(sys.argv[1])
requests = []


class Gateway(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def reply(self, kind, body):
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply("application/json", b'{"object":"list","data":[]}')

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        requests.append(body)
        answered = [m for m in body["messages"] if m["role"] == "tool"]
        if answered:
            deltas, finish = [{"content": "**Smoke** test "}, {"content": "finished."}], "stop"
        else:
            calls = [("write", {"path": "hello.txt", "content": "hello\n"}), ("bash", {"command": "echo from-the-shell"})]
            deltas = [{"tool_calls": [{"index": i, "id": f"call_{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}]}
                      for i, (n, a) in enumerate(calls)]
            finish = "tool_calls"
        events = [{"choices": [{"index": 0, "delta": d}]} for d in deltas]
        events.append({"choices": [{"index": 0, "delta": {}, "finish_reason": finish}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
        self.reply("text/event-stream", "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode() + b"data: [DONE]\n\n")


def check(ok, what, detail=""):
    if not ok:
        sys.exit(f"FAIL: {what}\n{detail}")
    print(f"ok: {what}")


def workspace(root, name):
    home, work = os.path.join(root, name, "home"), os.path.join(root, name, "work")
    os.makedirs(home)
    os.makedirs(work)
    env = {"HOME": home, "PWD": work, "PATH": "/usr/bin:/bin", "SHELL": "/bin/sh", "TERM": "xterm-256color", "LANG": "C.UTF-8",
           "AI_GATEWAY_API_KEY": "smoke", "TYP0_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1"}
    return work, env


def headless(root):
    work, env = workspace(root, "headless")
    run = subprocess.run([binary, "ask", "--mode", "full", "say hello"], cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    check(run.returncode == 0 and "finished." in run.stdout, "headless task answers", run.stdout + run.stderr)
    check(open(os.path.join(work, "hello.txt")).read() == "hello\n", "the write tool wrote the file")
    results = [m["content"] for m in requests[-1]["messages"] if m["role"] == "tool"]
    check(len(results) == 2 and "from-the-shell" in str(results[1]), "both tool results went back in order", str(results))


def interactive(root):
    work, env = workspace(root, "interactive")
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(work)
        os.execve(binary, [binary], env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
    seen = b""

    def wait_for(text, seconds=20):
        nonlocal seen
        end = time.time() + seconds
        while text not in seen and time.time() < end:
            if select.select([fd], [], [], 0.1)[0]:
                try:
                    seen += os.read(fd, 65536)
                except OSError:
                    break
        found = text in seen
        shown = seen[-2000:]
        seen = b""
        return found, shown

    found, shown = wait_for(b"/help")
    check(found, "the first frame shows", repr(shown))
    os.write(fd, b"/mode full\r")
    time.sleep(0.5)
    os.write(fd, b"say hello\r")
    found, shown = wait_for(b"finished.")
    check(found, "the interactive reply shows", repr(shown))
    time.sleep(0.5)
    os.write(fd, b"\x04")
    wait_for(b"\0never", 1)
    end = time.time() + 5
    status = (0, 0)
    while status[0] == 0 and time.time() < end:
        status = os.waitpid(pid, os.WNOHANG)
        time.sleep(0.05)
    check(status[0] == pid and os.waitstatus_to_exitcode(status[1]) == 0, "ctrl+d leaves with code 0", str(status))


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
threading.Thread(target=server.serve_forever, daemon=True).start()
with tempfile.TemporaryDirectory() as root:
    headless(root)
    interactive(root)
