import json, re, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        b = b'{"object":"list","data":[]}'; self.send_response(200); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        msgs = body["messages"]; users = [m["content"] if isinstance(m["content"], str) else "".join(c.get("text", "") for c in m["content"]) for m in msgs if m["role"] == "user"]
        first = next((u for u in users if "FILE:" in u), ""); f = (re.search(r"FILE:(\S+)", first) or [0, "none"])[1]
        bash = (re.search(r"BASH:(.+)", first) or [0, "true"])[1]
        last = max(i for i, m in enumerate(msgs) if m["role"] == "user"); step = sum(m["role"] == "assistant" for m in msgs[last + 1:])
        word = "wrong" if "FAILALWAYS" in first or ("FAILFIRST" in first and len(users) < 2) else "done"
        seq = [("read", {"path": f}), ("write", {"path": f, "content": f"{word} {f}\n"}), ("bash", {"command": bash})]
        out = []
        def ev(d, fin=None): out.append({"choices": [{"index": 0, "delta": d, "finish_reason": fin}]})
        ev({"content": "ok"})
        if step < 3: ev({"tool_calls": [{"index": 0, "id": f"c{time.time_ns()}", "type": "function", "function": {"name": seq[step][0], "arguments": json.dumps(seq[step][1])}}]})
        ev({}, "tool_calls" if step < 3 else "stop"); out.append({"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10, "cost": 0.001}})
        time.sleep(.2); b = b"".join(b"data: " + json.dumps(o).encode() + b"\n\n" for o in out) + b"data: [DONE]\n\n"
        self.send_response(200); self.send_header("content-type", "text/event-stream"); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
