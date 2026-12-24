#!/usr/bin/env python3
"""Deterministic end-to-end provider tests for the compiled typ0 binary.

Only the Python standard library is used. Each test starts a local HTTP server
that stands in for a provider, then runs the real binary in a fresh temporary
HOME and workspace with synthetic keys (no network, no real credentials).

Usage:
    python3 tools/ci/provider_e2e.py [--binary PATH] [-v] [--keep-temp]

Wire/CLI contract assumed by these tests (see module header for details):
  * Global option `--provider <name>`, subcommands `providers`,
    `login [provider] [key]`, `logout [provider]`, and legacy `login [key]`.
  * Environment `TYP0_PROVIDER`, `TYP0_API_KEY`, `TYP0_BASE_URL`, `TYP0_MODEL`.
    `TYP0_API_KEY` overrides any saved/gateway key for the selected provider.
    `TYP0_BASE_URL` is a prefix to which the adapter appends the provider's
    endpoint path (e.g. `/chat/completions`, `/v1/messages`,
    `/v1beta/models/<model>:streamGenerateContent`).
  * OpenAI-compatible providers POST `<base>/chat/completions` with
    `Authorization: Bearer <key>` and stream SSE chat-completion chunks.
  * Native Anthropic POSTs `<base>[/v1]/messages` with `x-api-key`,
    `anthropic-version` and streams Anthropic Messages SSE events.
  * Native Gemini POSTs `<base>[/v1beta]/models/<model>:streamGenerateContent`
    with `x-goog-api-key` (or `?key=`) and streams `data: <json>` SSE.
"""

import argparse
import json
import os
import pty
import re
import select
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import fcntl
import termios
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_BINARY = os.path.join(ROOT, "build", "typ0-raw")

# Logical provider -> accepted names in `typ0 providers` output.
PROVIDER_ALIASES = {
    "gateway": ("gateway",),
    "openai": ("openai",),
    "anthropic": ("anthropic",),
    "gemini": ("gemini", "google", "google-gemini"),
    "codex": ("codex", "chatgpt", "openai-codex"),
    "responses": ("responses",),
    "openrouter": ("openrouter",),
    "groq": ("groq",),
    "deepseek": ("deepseek",),
    "mistral": ("mistral",),
    "together": ("together",),
    "xai": ("xai", "x-ai"),
    "custom": ("custom", "openai-compatible", "compatible"),
}
OPENAI_COMPATIBLE = (
    "openai", "openrouter", "groq", "deepseek", "mistral", "together", "xai", "custom",
)

# Synthetic secrets only. Nothing in this file reads real credentials.
GATEWAY_CANARY = "test-gateway-canary-0e1f2d3c4b5a"
OIDC_CANARY = "test-vercel-oidc-canary-11223344"
KEY_GATEWAY = "test-gateway-key-a1b2c3"
KEY_ANTHROPIC = "test-anthropic-key-d4e5f6"
KEY_GEMINI = "test-google-key-789abc"

MARKER_GATEWAY = "from-the-shell"
MARKER_OPENAI = "provider-tool-marker-7f3a"
MARKER_ANTHROPIC = "anthropic-tool-marker-91c2"
MARKER_GEMINI = "gemini-tool-marker-5b8e"
MARKER_CODEX = "codex-tool-marker-3d6c"

FINAL_GATEWAY = "Smoke final answer."
FINAL_OPENAI = "FINAL_OPENAI_ANSWER_42"
FINAL_ANTHROPIC = "FINAL_ANTHROPIC_ANSWER_77"
FINAL_GEMINI = "FINAL_GEMINI_ANSWER_88"
FINAL_CODEX = "FINAL_CODEX_ANSWER_99"


def fake_key(logical):
    return "test-%s-key-fake-5566" % logical.replace("-", "")


# --------------------------------------------------------------------------- #
# Local scripted provider server
# --------------------------------------------------------------------------- #

class Reply:
    def __init__(self, status=200, body="", content_type="text/event-stream",
                 truncate=False):
        self.status = status
        self.body = body
        self.content_type = content_type
        self.truncate = truncate


class Record:
    def __init__(self, method, target, headers, body):
        self.method = method
        self.target = target
        pairs = headers.items() if hasattr(headers, "items") else headers
        self.headers = {k.lower(): v for k, v in pairs}
        self.body = body
        self.path = urlparse(target).path
        self.query = parse_qs(urlparse(target).query)
        try:
            self.json = json.loads(body) if body else None
        except ValueError:
            self.json = None

    def dump(self):
        return json.dumps({
            "method": self.method,
            "target": self.target,
            "headers": self.headers,
            "body": self.body,
        }, sort_keys=True)


class ProviderServer:
    """Records every request and independently validates the wire contract."""

    def __init__(self, replies, validator=None):
        self.replies = list(replies)
        self.validator = validator
        self.records = []
        self.errors = []
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

            def _handle(self):
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b""
                body = raw.decode("utf-8", "replace")
                rec = Record(self.command, self.path, list(self.headers.items()), body)
                with outer.lock:
                    outer.records.append(rec)
                    index = len(outer.records)
                    if outer.validator is not None:
                        try:
                            outer.validator(rec, index)
                        except Exception:
                            outer.errors.append((index, traceback.format_exc()))
                    if outer.replies:
                        reply = outer.replies.pop(0)
                    else:
                        reply = Reply(500, '{"error":{"message":"unexpected extra request"}}',
                                      "application/json")
                data = reply.body.encode("utf-8")
                try:
                    self.send_response(reply.status)
                    self.send_header("Content-Type", reply.content_type)
                    self.send_header("Connection", "close")
                    if reply.truncate:
                        # A complete chunk followed by EOF without the terminating
                        # 0-chunk: libcurl reports a partial stream.
                        self.send_header("Transfer-Encoding", "chunked")
                        self.end_headers()
                        self.wfile.write(("%x\r\n" % len(data)).encode("ascii"))
                        self.wfile.write(data)
                        self.wfile.write(b"\r\n")
                        self.wfile.flush()
                        self.connection.shutdown(socket.SHUT_WR)
                    else:
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        if data:
                            self.wfile.write(data)
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                self.close_connection = True

            do_GET = _handle
            do_POST = _handle
            do_PUT = _handle

        class Server(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        self.httpd = Server(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base_url(self):
        return "http://127.0.0.1:%d" % self.port

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)

    def assert_clean(self, label):
        if self.errors:
            detail = "\n".join("request #%d:\n%s" % (i, tb) for i, tb in self.errors)
            raise AssertionError("%s: server wire assertions failed:\n%s" % (label, detail))


# --------------------------------------------------------------------------- #
# Independent wire assertions
# --------------------------------------------------------------------------- #

def need(cond, message):
    if not cond:
        raise AssertionError(message)


def check_bearer(rec, key, label):
    auth = rec.headers.get("authorization", "")
    need(auth.lower().startswith("bearer ") and auth[7:].strip() == key,
         "%s: expected Authorization 'Bearer %s', got %r" % (label, key, auth))


def check_json_object(rec, label):
    need(rec.method == "POST", "%s: expected POST, got %s" % (label, rec.method))
    need("application/json" in rec.headers.get("content-type", ""),
         "%s: expected JSON content type, got %r" % (label, rec.headers.get("content-type")))
    need(isinstance(rec.json, dict), "%s: request body is not a JSON object" % label)
    return rec.json


def check_openai_request(rec, index, key, model, expect_tools=True):
    label = "openai request #%d" % index
    need(rec.path.endswith("/chat/completions"),
         "%s: expected .../chat/completions, got %s" % (label, rec.path))
    check_bearer(rec, key, label)
    body = check_json_object(rec, label)
    need(body.get("model") == model,
         "%s: expected model %r, got %r" % (label, model, body.get("model")))
    need(body.get("stream") is True, "%s: expected stream=true" % label)
    need(isinstance(body.get("messages"), list) and body["messages"],
         "%s: expected non-empty messages array" % label)
    if expect_tools:
        tools = body.get("tools")
        need(isinstance(tools, list) and any(
            isinstance(t, dict) and isinstance(t.get("function"), dict)
            and t["function"].get("name") for t in tools),
            "%s: expected OpenAI function tools" % label)
    return body


def check_anthropic_request(rec, index, key, model):
    label = "anthropic request #%d" % index
    need(rec.path.endswith("/messages"),
         "%s: expected .../messages, got %s" % (label, rec.path))
    need(rec.headers.get("x-api-key") == key,
         "%s: expected x-api-key %r, got %r" % (label, key, rec.headers.get("x-api-key")))
    need(rec.headers.get("anthropic-version"),
         "%s: missing anthropic-version header" % label)
    body = check_json_object(rec, label)
    need(body.get("model") == model,
         "%s: expected model %r, got %r" % (label, model, body.get("model")))
    need(body.get("stream") is True, "%s: expected stream=true" % label)
    need(isinstance(body.get("max_tokens"), int) and body["max_tokens"] > 0,
         "%s: expected positive max_tokens" % label)
    need(isinstance(body.get("messages"), list) and body["messages"],
         "%s: expected non-empty messages array" % label)
    return body


def check_gemini_request(rec, index, key, model):
    label = "gemini request #%d" % index
    need("/models/" in rec.path and (":streamGenerateContent" in rec.path or
                                     ":generateContent" in rec.path),
         "%s: expected .../models/<model>:streamGenerateContent, got %s" % (label, rec.path))
    need(model in rec.path, "%s: model %r not in path %s" % (label, model, rec.path))
    auth = (rec.headers.get("x-goog-api-key") == key or
            rec.headers.get("authorization", "").lower() == "bearer " + key or
            rec.query.get("key") == [key])
    need(auth, "%s: expected fake Google key %r in header or query" % (label, key))
    body = check_json_object(rec, label)
    need(isinstance(body.get("contents"), list) and body["contents"],
         "%s: expected non-empty contents array" % label)
    return body


def check_responses_request(rec, index, key, model):
    label = "responses request #%d" % index
    need(rec.path.endswith("/responses"),
         "%s: expected .../responses, got %s" % (label, rec.path))
    check_bearer(rec, key, label)
    body = check_json_object(rec, label)
    need(body.get("model") == model,
         "%s: expected model %r, got %r" % (label, model, body.get("model")))
    need(body.get("stream") is True, "%s: expected stream=true" % label)
    need(isinstance(body.get("input"), list) and body["input"],
         "%s: expected non-empty input array" % label)
    return body


def has_tool_message(body, tool_call_id, marker):
    """Independent check that a tool result came back with the local tool output."""
    blob = json.dumps(body)
    for msg in body.get("messages", []):
        if msg.get("role") == "tool" and msg.get("tool_call_id") == tool_call_id:
            content = msg.get("content", "")
            text = content if isinstance(content, str) else json.dumps(content)
            return marker in text or marker in blob
    return False


def has_anthropic_tool_result(body, tool_use_id, marker):
    blob = json.dumps(body)
    for msg in body.get("messages", []):
        content = msg.get("content", [])
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        for part in content if isinstance(content, list) else []:
            if isinstance(part, dict) and part.get("type") == "tool_result" \
                    and part.get("tool_use_id") == tool_use_id:
                text = part.get("content", "")
                text = text if isinstance(text, str) else json.dumps(text)
                return marker in text or marker in blob
    return False


def has_gemini_function_response(body, name, marker):
    blob = json.dumps(body)
    for entry in body.get("contents", []):
        for part in entry.get("parts", []) if isinstance(entry, dict) else []:
            if isinstance(part, dict) and isinstance(part.get("functionResponse"), dict):
                fr = part["functionResponse"]
                if fr.get("name") == name:
                    return marker in json.dumps(fr.get("response", {})) or marker in blob
    return False


def has_responses_tool_output(body, call_id, marker):
    for item in body.get("input", []):
        if isinstance(item, dict) and item.get("type") == "function_call_output" \
                and item.get("call_id") == call_id:
            return marker in json.dumps(item.get("output", ""))
    return False


# --------------------------------------------------------------------------- #
# SSE fixtures
# --------------------------------------------------------------------------- #

def sse(data, event=None):
    lines = []
    if event:
        lines.append("event: %s" % event)
    lines.append("data: " + json.dumps(data, separators=(",", ":")))
    return "\n".join(lines) + "\n\n"


def sse_done():
    return "data: [DONE]\n\n"


def openai_tool_call_sse(call_id, name, args, finish="tool_calls"):
    return (
        sse({"choices": [{"index": 0, "delta": {"tool_calls": [{
            "index": 0, "id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, separators=(",", ":"))},
        }]}}]})
        + sse({"choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
               "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
        + sse_done()
    )


def openai_text_sse(text, finish="stop"):
    return (
        sse({"choices": [{"index": 0, "delta": {"content": text[:len(text) // 2]}}]})
        + sse({"choices": [{"index": 0, "delta": {"content": text[len(text) // 2:]}}]})
        + sse({"choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
               "usage": {"prompt_tokens": 12, "completion_tokens": 7}})
        + sse_done()
    )


def openai_gateway_tool_sse():
    def call(index, call_id, name, args):
        return sse({"choices": [{"index": 0, "delta": {"tool_calls": [{
            "index": str(index), "id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, separators=(",", ":"))},
        }]}}]})
    return (
        call(0, "call_write_0", "write", {"path": "hello.txt", "content": "hello\n"})
        + call(1, "call_bash_1", "bash", {"command": "echo " + MARKER_GATEWAY})
        + sse({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
               "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
        + sse_done()
    )


def anthropic_sse(events):
    return "".join(sse(payload, event=name) for name, payload in events)


def anthropic_tool_sse(tool_use_id, command):
    args = json.dumps({"command": command}, separators=(",", ":"))
    return anthropic_sse([
        ("message_start", {"type": "message_start", "message": {
            "id": "msg_e2e_1", "type": "message", "role": "assistant",
            "model": "claude-test-1", "content": [], "stop_reason": None,
            "usage": {"input_tokens": 11, "output_tokens": 1}}}),
        ("content_block_start", {"type": "content_block_start", "index": 0,
                                 "content_block": {"type": "tool_use", "id": tool_use_id,
                                                   "name": "bash", "input": {}}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                 "delta": {"type": "input_json_delta", "partial_json": args}}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta",
                           "delta": {"stop_reason": "tool_use", "stop_sequence": None},
                           "usage": {"output_tokens": 16}}),
        ("message_stop", {"type": "message_stop"}),
    ])


def anthropic_text_sse(text):
    return anthropic_sse([
        ("message_start", {"type": "message_start", "message": {
            "id": "msg_e2e_2", "type": "message", "role": "assistant",
            "model": "claude-test-1", "content": [], "stop_reason": None,
            "usage": {"input_tokens": 20, "output_tokens": 1}}}),
        ("content_block_start", {"type": "content_block_start", "index": 0,
                                 "content_block": {"type": "text", "text": ""}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                 "delta": {"type": "text_delta", "text": text}}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta",
                           "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                           "usage": {"output_tokens": 8}}),
        ("message_stop", {"type": "message_stop"}),
    ])


def gemini_function_sse(name, args):
    return sse({"candidates": [{"content": {"role": "model", "parts": [
        {"functionCall": {"name": name, "args": args},
         "thoughtSignature": "opaque-fixture-signature-no-crypto"}]}, "finishReason": "STOP"}]})


def gemini_text_sse(text):
    return sse({"candidates": [{"content": {"role": "model", "parts": [
        {"text": text}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5}})


def responses_tool_sse(call_id, command):
    args = json.dumps({"command": command}, separators=(",", ":"))
    return "".join([
        sse({"type": "response.created", "response": {"id": "resp_1", "status": "in_progress"}}),
        sse({"type": "response.output_item.added", "output_index": 0, "item": {
            "type": "function_call", "id": "fc_1", "call_id": call_id,
            "name": "bash", "arguments": ""}}),
        sse({"type": "response.function_call_arguments.delta", "output_index": 0,
             "item_id": "fc_1", "delta": args}),
        sse({"type": "response.function_call_arguments.done", "output_index": 0,
             "item_id": "fc_1", "arguments": args}),
        sse({"type": "response.output_item.done", "output_index": 0, "item": {
            "type": "function_call", "id": "fc_1", "call_id": call_id,
            "name": "bash", "arguments": args}}),
        sse({"type": "response.completed", "response": {"id": "resp_1", "status": "completed"}}),
    ])


def responses_text_sse(text):
    return "".join([
        sse({"type": "response.created", "response": {"id": "resp_2", "status": "in_progress"}}),
        sse({"type": "response.output_text.delta", "output_index": 0, "item_id": "msg_1",
             "delta": text}),
        sse({"type": "response.output_text.done", "output_index": 0, "item_id": "msg_1",
             "text": text}),
        sse({"type": "response.completed", "response": {"id": "resp_2", "status": "completed"}}),
    ])


# --------------------------------------------------------------------------- #
# Runner
# --------------------------------------------------------------------------- #

class Harness:
    def __init__(self, binary, verbose=False, keep_temp=False):
        self.binary = os.path.abspath(binary)
        self.verbose = verbose
        self.keep_temp = keep_temp
        self.tmp = tempfile.mkdtemp(prefix="typ0-provider-e2e-")
        self.case = 0

    def close(self):
        if self.keep_temp:
            print("temp dir kept: %s" % self.tmp, file=sys.stderr)
        else:
            shutil.rmtree(self.tmp, ignore_errors=True)

    def case_dirs(self, label):
        self.case += 1
        tag = "%02d-%s" % (self.case, re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-"))
        base = os.path.join(self.tmp, tag)
        home = os.path.join(base, "home")
        work = os.path.join(base, "work")
        os.makedirs(home, mode=0o700)
        os.makedirs(work, mode=0o700)
        return home, work

    def env(self, home, work, **overrides):
        """Build an isolated environment containing only synthetic credentials."""
        env = {
            "HOME": home,
            "PWD": work,
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "SHELL": "/bin/sh",
            "TERM": "xterm-256color",
            "LANG": "C.UTF-8",
            "CI": "1",
            "NO_COLOR": "1",
        }
        for key, value in overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = str(value)
        return env

    def run(self, args, env, work, timeout=60):
        try:
            proc = subprocess.run([self.binary] + list(args), env=env, cwd=work,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise AssertionError("timed out after %ss running: %s" % (timeout, " ".join(args))) from exc
        if self.verbose:
            print("  $ %s -> rc=%d" % (" ".join(args), proc.returncode), file=sys.stderr)
            if proc.stderr:
                print("  stderr: %s" % proc.stderr.strip()[:600], file=sys.stderr)
        return proc

    def ask(self, env, work, prompt="say hello", options=(), timeout=60):
        args = list(options) + ["ask", "--mode", "full", "--json", prompt]
        return self.run(args, env, work, timeout=timeout)

    def expect_answer(self, proc, marker):
        need(proc.returncode == 0,
             "expected exit 0, got %d\nstdout: %s\nstderr: %s" %
             (proc.returncode, proc.stdout[:1000], proc.stderr[:1000]))
        out = proc.stdout.strip()
        try:
            result = json.loads(out)
        except ValueError as exc:
            raise AssertionError("expected --json output on stdout, got %r (stderr: %r)" %
                                 (out[:600], proc.stderr[:600])) from exc
        need(result.get("ok") is True, "ask reported ok=false: %s" % out[:600])
        final = result.get("final_output", "")
        need(marker in final, "expected %r in final_output, got %r" % (marker, final[:600]))
        return result


def report(name, fn):
    try:
        fn()
    except Exception as exc:
        print("FAIL %s: %s" % (name, exc), file=sys.stderr)
        raise
    print("ok   %s" % name)
    return True


def resolve_providers(listing):
    tokens = set(re.findall(r"[a-z0-9][a-z0-9._-]*", listing.lower()))
    found = {}
    for logical, aliases in PROVIDER_ALIASES.items():
        for alias in aliases:
            if alias in tokens:
                found[logical] = alias
                break
    return found


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #

def test_cli_help_and_providers(h, available, expected_literals):
    home, work = h.case_dirs("cli-help")
    env = h.env(home, work)
    server = ProviderServer([], validator=lambda r, i: need(False, "unexpected HTTP request"))
    server.start()
    try:
        env["TYP0_BASE_URL"] = server.base_url
        proc = h.run(["--help"], env, work)
        need(proc.returncode == 0, "--help failed: %s" % proc.stderr)
        text = proc.stdout.lower()
        for flag in ("--provider", "providers", "login", "logout"):
            need(flag in text, "--help is missing %s" % flag)

        proc = h.run(["providers"], env, work)
        need(proc.returncode == 0, "providers failed: %s" % proc.stderr)
        need(proc.stdout.strip(), "providers printed nothing")
        tokens = set(re.findall(r"[a-z0-9][a-z0-9._-]*", proc.stdout.lower()))
        for logical in expected_literals:
            aliases = PROVIDER_ALIASES.get(logical, (logical,))
            need(logical in available or any(a in tokens for a in aliases),
                 "`providers` output is missing %s (accepted: %s); output was %r" %
                 (logical, aliases, proc.stdout[:1200]))

        # Unknown provider must fail cleanly without touching the network.
        proc = h.run(["--provider", "no-such-provider-e2e", "ask", "--mode", "full", "hi"],
                     env, work)
        need(proc.returncode != 0, "unknown provider should fail")
        diagnostic = (proc.stdout + proc.stderr).lower()
        need("provider" in diagnostic, "unknown provider diagnostic is unclear: %r" % diagnostic[:400])
        need(len(server.records) == 0,
             "unknown provider sent %d HTTP requests" % len(server.records))
        server.assert_clean("cli-help")
    finally:
        server.stop()


def test_missing_key_diagnostics(h, available):
    home, work = h.case_dirs("missing-key")
    env = h.env(home, work)
    server = ProviderServer([], validator=lambda r, i: need(False, "unexpected HTTP request"))
    server.start()
    try:
        env["TYP0_BASE_URL"] = server.base_url
        env["TYP0_MODEL"] = "test-model"
        cases = [("gateway", None)] + [
            (name, available[name]) for name in ("openai", "anthropic", "gemini", "groq")
            if name in available
        ]
        for logical, name in cases:
            case_env = dict(env)
            case_env.pop("TYP0_API_KEY", None)
            if name:
                case_env["TYP0_PROVIDER"] = name
            args = (["--provider", name] if name else []) + ["ask", "--mode", "full", "hi"]
            proc = h.run(args, case_env, work)
            diagnostic = (proc.stdout + proc.stderr).strip().lower()
            need(proc.returncode != 0, "%s: missing key should fail" % logical)
            need(bool(diagnostic), "%s: missing key produced no diagnostic" % logical)
            need(any(word in diagnostic for word in ("key", "login", "auth", "credential", "provider")),
                 "%s: diagnostic does not mention a key or provider: %r" % (logical, diagnostic[:400]))
            need(len(server.records) == 0,
                 "%s: missing key sent %d HTTP requests" % (logical, len(server.records)))
        server.assert_clean("missing-key")
    finally:
        server.stop()


def test_gateway_regression(h):
    home, work = h.case_dirs("gateway-regression")
    key = KEY_GATEWAY
    model = "test-gateway-model"

    def validator(rec, index):
        body = check_openai_request(rec, index, key, model)
        if index == 2:
            need(has_tool_message(body, "call_write_0", "hello.txt"),
                 "gateway: write tool result missing")
            need(has_tool_message(body, "call_bash_1", MARKER_GATEWAY),
                 "gateway: bash tool result missing")

    server = ProviderServer([
        Reply(200, openai_gateway_tool_sse()),
        Reply(200, openai_text_sse(FINAL_GATEWAY)),
    ], validator=validator).start()
    try:
        env = h.env(home, work, TYP0_BASE_URL=server.base_url + "/v1",
                    TYP0_API_KEY=key, TYP0_MODEL=model)
        proc = h.ask(env, work)
        h.expect_answer(proc, FINAL_GATEWAY)
        need(len(server.records) == 2, "gateway: expected 2 requests, got %d" % len(server.records))
        hello = os.path.join(work, "hello.txt")
        with open(hello, "r", encoding="utf-8") as fh:
            need(fh.read() == "hello\n", "gateway: write tool did not write hello.txt")
        server.assert_clean("gateway-regression")
    finally:
        server.stop()


def openai_tool_loop_case(h, logical, provider_name, use_env_only=False):
    home, work = h.case_dirs("openai-" + logical + ("-env" if use_env_only else ""))
    key = fake_key(logical)
    model = "test-%s-model" % logical
    call_id = "call_%s_1" % logical

    def validator(rec, index):
        body = check_openai_request(rec, index, key, model)
        if index == 2:
            need(has_tool_message(body, call_id, MARKER_OPENAI),
                 "%s: tool result with local output missing from second request" % logical)

    server = ProviderServer([
        Reply(200, openai_tool_call_sse(call_id, "bash", {"command": "echo " + MARKER_OPENAI})),
        Reply(200, openai_text_sse(FINAL_OPENAI)),
    ], validator=validator).start()
    try:
        env = h.env(home, work, TYP0_BASE_URL=server.base_url + "/v1",
                    TYP0_API_KEY=key, TYP0_MODEL=model)
        options = []
        if use_env_only:
            env["TYP0_PROVIDER"] = provider_name
        else:
            options = ["--provider", provider_name]
        proc = h.ask(env, work, options=options)
        h.expect_answer(proc, FINAL_OPENAI)
        need(len(server.records) == 2,
             "%s: expected 2 requests, got %d" % (logical, len(server.records)))
        server.assert_clean("openai-" + logical)
    finally:
        server.stop()


def test_openai_compatible(h, available):
    for logical in OPENAI_COMPATIBLE:
        if logical not in available:
            raise AssertionError("missing OpenAI-compatible provider in `providers`: %s" % logical)
        openai_tool_loop_case(h, logical, available[logical])
        if logical == "openai":
            openai_tool_loop_case(h, logical, available[logical], use_env_only=True)


def test_anthropic_native(h, available):
    name = available.get("anthropic")
    need(name, "missing anthropic provider")
    home, work = h.case_dirs("anthropic-native")
    key = KEY_ANTHROPIC
    model = "claude-test-1"
    tool_use_id = "toolu_e2e_1"

    def validator(rec, index):
        body = check_anthropic_request(rec, index, key, model)
        if index == 2:
            need(has_anthropic_tool_result(body, tool_use_id, MARKER_ANTHROPIC),
                 "anthropic: tool_result with local output missing from second request")

    server = ProviderServer([
        Reply(200, anthropic_tool_sse(tool_use_id, "echo " + MARKER_ANTHROPIC)),
        Reply(200, anthropic_text_sse(FINAL_ANTHROPIC)),
    ], validator=validator).start()
    try:
        env = h.env(home, work, TYP0_BASE_URL=server.base_url,
                    TYP0_API_KEY=key, TYP0_MODEL=model)
        proc = h.ask(env, work, options=["--provider", name])
        h.expect_answer(proc, FINAL_ANTHROPIC)
        need(len(server.records) == 2,
             "anthropic: expected 2 requests, got %d" % len(server.records))
        server.assert_clean("anthropic-native")
    finally:
        server.stop()


def test_gemini_native(h, available):
    name = available.get("gemini")
    need(name, "missing gemini/google provider")
    home, work = h.case_dirs("gemini-native")
    key = KEY_GEMINI
    model = "gemini-test-1"

    def validator(rec, index):
        body = check_gemini_request(rec, index, key, model)
        if index >= 2:
            need(has_gemini_function_response(body, "bash", MARKER_GEMINI),
                  "gemini: functionResponse with local output missing from second request")
            parts = [part for message in body["contents"] for part in message.get("parts", [])]
            need(any(part.get("functionCall", {}).get("name") == "bash"
                     and part.get("thoughtSignature") == "opaque-fixture-signature-no-crypto"
                     for part in parts), "Gemini function-call signature was not replayed verbatim")

    server = ProviderServer([
        Reply(200, gemini_function_sse("bash", {"command": "echo " + MARKER_GEMINI})),
        Reply(200, gemini_text_sse(FINAL_GEMINI)),
        Reply(200, gemini_text_sse(FINAL_GEMINI)),
    ], validator=validator).start()
    try:
        env = h.env(home, work, TYP0_BASE_URL=server.base_url,
                    TYP0_API_KEY=key, TYP0_MODEL=model)
        proc = h.ask(env, work, options=["--provider", name])
        h.expect_answer(proc, FINAL_GEMINI)
        proc = h.ask(env, work, options=["--provider", name, "--continue"], prompt="continue")
        h.expect_answer(proc, FINAL_GEMINI)
        need(len(server.records) == 3,
             "gemini: expected 3 requests including session resume, got %d" % len(server.records))
        server.assert_clean("gemini-native")
    finally:
        server.stop()


def test_responses_native(h, available):
    """OpenAI Responses with an API key; ChatGPT OAuth is tested separately."""
    name = available.get("responses")
    need(name, "missing codex/responses provider")
    home, work = h.case_dirs("codex-responses")
    key = fake_key("responses")
    model = "codex-test-model"
    call_id = "call_codex_1"

    def validator(rec, index):
        body = check_responses_request(rec, index, key, model)
        if index == 2:
            need(has_responses_tool_output(body, call_id, MARKER_CODEX),
                 "codex: function_call_output with local output missing from second request")

    server = ProviderServer([
        Reply(200, responses_tool_sse(call_id, "echo " + MARKER_CODEX)),
        Reply(200, responses_text_sse(FINAL_CODEX)),
    ], validator=validator).start()
    try:
        env = h.env(home, work, TYP0_BASE_URL=server.base_url + "/v1",
                    TYP0_API_KEY=key, TYP0_MODEL=model, TYP0_PROVIDER=name)
        proc = h.ask(env, work, options=["--provider", name])
        h.expect_answer(proc, FINAL_CODEX)
        need(len(server.records) == 2,
             "codex: expected 2 requests, got %d" % len(server.records))
        server.assert_clean("codex-responses")
    finally:
        server.stop()


def test_login_logout(h, available):
    home, work = h.case_dirs("login-logout")
    gateway_key = "test-compat-gateway-key-2468"
    openai_key = "test-saved-openai-key-1357"
    model = "test-login-model"

    def validator(rec, index, key):
        check_openai_request(rec, index, key, model, expect_tools=False)

    # Legacy `login [key]` saves the gateway key; behavior is checked over the wire.
    server = ProviderServer([Reply(200, openai_text_sse(FINAL_OPENAI))],
                            validator=lambda r, i: validator(r, i, gateway_key)).start()
    try:
        env = h.env(home, work, TYP0_BASE_URL=server.base_url + "/v1", TYP0_MODEL=model)
        proc = h.run(["login", gateway_key], env, work)
        need(proc.returncode == 0, "login [key] failed: %s" % proc.stderr)
        proc = h.ask(env, work)
        h.expect_answer(proc, FINAL_OPENAI)
        need(len(server.records) == 1, "login [key]: expected 1 request")
        server.assert_clean("login-compat")
    finally:
        server.stop()

    # `logout` removes the gateway key: subsequent ask must diagnose without network.
    server = ProviderServer([], validator=lambda r, i: need(False, "unexpected HTTP request"))
    server.start()
    try:
        env = h.env(home, work, TYP0_BASE_URL=server.base_url + "/v1", TYP0_MODEL=model)
        proc = h.run(["logout", available.get("gateway", "gateway")], env, work)
        need(proc.returncode == 0, "logout [provider] failed: %s" % proc.stderr)
        proc = h.ask(env, work)
        need(proc.returncode != 0, "logout did not remove the gateway key")
        need(len(server.records) == 0, "logout: unexpected HTTP request")
        server.assert_clean("logout-gateway")
    finally:
        server.stop()

    if "openai" not in available:
        return
    name = available["openai"]

    # `login [provider] [key]` saves a provider-scoped key.
    server = ProviderServer([Reply(200, openai_text_sse(FINAL_OPENAI))],
                            validator=lambda r, i: validator(r, i, openai_key)).start()
    try:
        env = h.env(home, work, TYP0_BASE_URL=server.base_url + "/v1",
                    TYP0_MODEL=model, TYP0_PROVIDER=name)
        proc = h.run(["login", name, openai_key], env, work)
        need(proc.returncode == 0, "login [provider] [key] failed: %s" % proc.stderr)
        proc = h.ask(env, work, options=["--provider", name])
        h.expect_answer(proc, FINAL_OPENAI)
        need(len(server.records) == 1, "login [provider] [key]: expected 1 request")
        server.assert_clean("login-provider")
    finally:
        server.stop()

    # `logout [provider]` removes only that provider's key.
    server = ProviderServer([], validator=lambda r, i: need(False, "unexpected HTTP request"))
    server.start()
    try:
        env = h.env(home, work, TYP0_BASE_URL=server.base_url + "/v1",
                    TYP0_MODEL=model, TYP0_PROVIDER=name)
        proc = h.run(["logout", name], env, work)
        need(proc.returncode == 0, "logout [provider] failed: %s" % proc.stderr)
        proc = h.ask(env, work, options=["--provider", name])
        need(proc.returncode != 0, "logout [provider] did not remove the key")
        need(len(server.records) == 0, "logout [provider]: unexpected HTTP request")
        server.assert_clean("logout-provider")
    finally:
        server.stop()


def test_errors_and_truncated_stream(h, available):
    name = available.get("openai", "gateway")
    key = fake_key("openai-errors")
    model = "test-error-model"

    # HTTP 401: clear failure, no retry storm.
    server = ProviderServer([
        Reply(401, '{"error":{"message":"test rejected key"}}', "application/json")
    ] * 5, validator=lambda r, i: check_openai_request(r, i, key, model, expect_tools=False)).start()
    try:
        home, work = h.case_dirs("http-401")
        env = h.env(home, work, TYP0_BASE_URL=server.base_url + "/v1",
                    TYP0_API_KEY=key, TYP0_MODEL=model, TYP0_PROVIDER=name)
        proc = h.ask(env, work)
        need(proc.returncode != 0, "HTTP 401 should fail")
        diag = (proc.stdout + proc.stderr).lower()
        need(any(w in diag for w in ("key", "401", "accept", "auth", "error")),
             "HTTP 401 diagnostic is unclear: %r" % diag[:400])
        need(1 <= len(server.records) <= 5, "HTTP 401 made too many requests")
        server.assert_clean("http-401")
    finally:
        server.stop()

    # HTTP 429: retryable, must still terminate with a diagnostic.
    server = ProviderServer([
        Reply(429, '{"error":{"message":"test rate limit"}}', "application/json")
    ] * 6, validator=lambda r, i: check_openai_request(r, i, key, model, expect_tools=False)).start()
    try:
        home, work = h.case_dirs("http-429")
        env = h.env(home, work, TYP0_BASE_URL=server.base_url + "/v1",
                    TYP0_API_KEY=key, TYP0_MODEL=model, TYP0_PROVIDER=name)
        proc = h.ask(env, work, timeout=45)
        need(proc.returncode != 0, "HTTP 429 should fail")
        diag = (proc.stdout + proc.stderr).lower()
        need(any(w in diag for w in ("rate", "429", "limit", "error")),
             "HTTP 429 diagnostic is unclear: %r" % diag[:400])
        need(1 <= len(server.records) <= 6, "HTTP 429 made too many requests")
        server.assert_clean("http-429")
    finally:
        server.stop()

    # Truncated SSE stream: chunked body closed without its terminating chunk.
    partial = sse({"choices": [{"index": 0, "delta": {"content": "partial-before-cut"}}]})
    server = ProviderServer([Reply(200, partial, truncate=True)] * 5,
                            validator=lambda r, i: check_openai_request(r, i, key, model,
                                                                        expect_tools=False)).start()
    try:
        home, work = h.case_dirs("truncated-stream")
        env = h.env(home, work, TYP0_BASE_URL=server.base_url + "/v1",
                    TYP0_API_KEY=key, TYP0_MODEL=model, TYP0_PROVIDER=name)
        proc = h.ask(env, work, timeout=35)
        need(proc.returncode != 0, "truncated stream should fail")
        need(1 <= len(server.records) <= 5, "truncated stream made too many requests")
        server.assert_clean("truncated-stream")
    finally:
        server.stop()


def test_credential_isolation(h, available):
    """Gateway credentials must never be sent to a selected non-gateway provider."""
    name = available.get("openai")
    need(name, "missing openai provider")
    home, work = h.case_dirs("credential-isolation")
    selected_key = fake_key("openai-isolation")
    model = "test-isolation-model"

    # Seed a saved gateway key via the CLI (no config format assumptions).
    setup_env = h.env(home, work)
    proc = h.run(["login", GATEWAY_CANARY], setup_env, work)
    need(proc.returncode == 0, "could not seed gateway key: %s" % proc.stderr)

    def validator(rec, index):
        check_openai_request(rec, index, selected_key, model)
        blob = rec.dump().lower()
        for canary in (GATEWAY_CANARY, OIDC_CANARY):
            need(canary.lower() not in blob,
                 "credential leak: gateway canary appeared in request #%d" % index)

    server = ProviderServer([
        Reply(200, openai_tool_call_sse("call_iso_1", "bash",
                                        {"command": "echo " + MARKER_OPENAI})),
        Reply(200, openai_text_sse(FINAL_OPENAI)),
    ], validator=validator).start()
    try:
        env = h.env(home, work, TYP0_BASE_URL=server.base_url + "/v1",
                    TYP0_API_KEY=selected_key, TYP0_MODEL=model,
                    TYP0_PROVIDER=name,
                    AI_GATEWAY_API_KEY=GATEWAY_CANARY,
                    VERCEL_OIDC_TOKEN=OIDC_CANARY)
        proc = h.ask(env, work, options=["--provider", name])
        h.expect_answer(proc, FINAL_OPENAI)
        need(len(server.records) == 2,
             "credential isolation: expected 2 requests, got %d" % len(server.records))
        server.assert_clean("credential-isolation")
    finally:
        server.stop()


def test_configuration_boundaries(h, available):
    home, work = h.case_dirs("configuration-boundaries")
    server = ProviderServer([], validator=lambda r, i: need(False, "unexpected HTTP request")).start()
    try:
        os.makedirs(os.path.join(home, ".typ0"), exist_ok=True)
        config_path = os.path.join(home, ".typ0", "config.json")
        with open(config_path, "w", encoding="utf-8") as fh:
            json.dump({"api_key": GATEWAY_CANARY, "custom_setting": {"keep": True}}, fh)
        env = h.env(home, work, TYP0_PROVIDER="openai", TYP0_MODEL="test-model",
                    TYP0_BASE_URL=server.base_url + "/v1",
                    AI_GATEWAY_API_KEY=GATEWAY_CANARY, VERCEL_OIDC_TOKEN=OIDC_CANARY)
        # Without an OpenAI credential, a gateway key must not be used as fallback.
        proc = h.ask(env, work)
        need(proc.returncode != 0, "gateway credential was reused for OpenAI")
        need(len(server.records) == 0, "credential fallback made an HTTP request")
        need(GATEWAY_CANARY not in proc.stdout + proc.stderr, "diagnostic exposed a saved key")

        for url in (
            "http://example.com/v1", "http://localhost@example.com/v1",
            "http://127.0.0.1:0/v1", "http://localhost:65536/v1",
            "https://example.com/v1?redirect=other", "https://user:pass@example.com/v1",
            "https://example.com/v1\nInjected: yes",
        ):
            invalid_env = dict(env, TYP0_BASE_URL=url, TYP0_API_KEY=fake_key("invalid-base"))
            proc = h.ask(invalid_env, work, timeout=10)
            need(proc.returncode != 0, "invalid base URL was accepted: %r" % url)
            need("base" in proc.stderr.lower(), "invalid base URL diagnostic is missing: %s" % proc.stderr)
        need(len(server.records) == 0, "invalid configuration sent an HTTP request")

        proc = h.run(["login", "openai", fake_key("saved-mode")], env, work)
        need(proc.returncode == 0, "saving a provider key failed")
        credential = os.path.join(home, ".typ0", "providers", "openai.json")
        need(stat.S_IMODE(os.stat(credential).st_mode) == 0o600, "provider credential is not mode 0600")
        with open(config_path, encoding="utf-8") as fh:
            need(json.load(fh)["custom_setting"] == {"keep": True}, "login damaged unrelated configuration")
        server.assert_clean("configuration-boundaries")
    finally:
        server.stop()


def test_tui_provider_lifecycle(h, available):
    """PTY regression for provider switching, environment logout and settings saves."""
    home, work = h.case_dirs("tui-provider-lifecycle")
    os.makedirs(os.path.join(home, ".typ0"))
    config_path = os.path.join(home, ".typ0", "config.json")
    saved = {"provider": "openai", "model": "saved-model",
             "base_url": "https://api.openai.com/v1", "custom": {"preserve": True}}
    with open(config_path, "w", encoding="utf-8") as fh:
        json.dump(saved, fh)
    calls = []
    errors = []
    key = fake_key("tui-env")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def respond(self, data, kind):
            try:
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                # Switching providers deliberately cancels in-flight catalog requests.
                pass

        def do_GET(self):
            self.respond(b'{"data":[{"id":"temporary-model","context_window":128000}]}',
                         "application/json")

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                need(self.path == "/v1/chat/completions", "TUI used the wrong protocol")
                need(self.headers.get("Authorization") == "Bearer " + key, "TUI sent another provider's credential")
                need(body["model"] == "temporary-model", "TUI lost its effective model")
                need(all(t["function"]["name"] != "search_web" for t in body["tools"]),
                     "direct-provider TUI advertised an unavailable search tool")
            except Exception as exc:
                errors.append(str(exc))
            calls.append(body)
            self.respond(openai_text_sse("TUI_PROVIDER_REPLY_OK").encode(), "text/event-stream")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 120, 0, 0))
    env = h.env(home, work, TYP0_PROVIDER="openai", OPENAI_API_KEY=key,
                AI_GATEWAY_API_KEY=GATEWAY_CANARY, TYP0_MODEL="temporary-model",
                TYP0_BASE_URL="http://127.0.0.1:%d/v1" % server.server_port)
    proc = subprocess.Popen([h.binary], env=env, cwd=work, stdin=slave, stdout=slave,
                            stderr=slave, close_fds=True)
    os.close(slave)

    def until(marker, timeout=15):
        data = b""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], max(0, deadline - time.monotonic()))
            if not ready:
                break
            try:
                part = os.read(master, 65536)
            except OSError:
                break
            if not part:
                break
            data += part
            clean = re.sub(rb"\x1b\[[0-?]*[ -/]*[@-~]", b"", data).decode("utf-8", "replace")
            if marker in clean:
                return clean
        raise AssertionError("TUI did not show %r; output: %r" % (marker, data[-1600:]))

    try:
        until("/help")
        os.write(master, b"/mode full\r/status\r")
        until("full access")
        with open(config_path, encoding="utf-8") as fh:
            persisted = json.load(fh)
        need(persisted["base_url"] == saved["base_url"], "temporary endpoint leaked into saved settings")
        need(persisted["model"] == saved["model"], "temporary model leaked into saved settings")
        need(persisted["custom"] == saved["custom"], "settings save lost an unknown field")
        os.write(master, b"/logout\r")
        until("environment credential is still active")
        os.write(master, b"hello\r")
        until("TUI_PROVIDER_REPLY_OK")
        os.write(master, b"/provider anthropic\r")
        until("No API key for anthropic")
        need(len(calls) == 1, "switching provider unexpectedly made an inference request")
        os.write(master, b"/provider openai\r")
        until("Provider: openai")
        os.write(master, b"/new\rhello\r")
        until("TUI_PROVIDER_REPLY_OK")
        need(len(calls) == 2 and not errors, "TUI lifecycle wire errors: %r" % errors)
        os.write(master, b"/quit\r")
        need(proc.wait(timeout=10) == 0, "TUI quit returned nonzero")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(master)
        server.shutdown()
        server.server_close()
        thread.join()


def test_environment_key_precedence(h, available):
    home, work = h.case_dirs("environment-key-precedence")
    for provider in ("gateway", "google"):
        proc = h.run(["login", provider, fake_key("stale-saved")], h.env(home, work), work)
        need(proc.returncode == 0, "could not seed the saved %s key" % provider)
    for provider, variable in (
        ("gateway", "VERCEL_OIDC_TOKEN"), ("gateway", "AI_GATEWAY_API_KEY"),
        ("google", "GOOGLE_API_KEY"), ("google", "GEMINI_API_KEY"),
        ("google", "GOOGLE_GENERATIVE_AI_API_KEY"),
    ):
        selected = fake_key(variable.lower())
        validator = check_gemini_request if provider == "google" else check_openai_request
        answer = gemini_text_sse(FINAL_GEMINI) if provider == "google" else openai_text_sse(FINAL_OPENAI)
        server = ProviderServer([Reply(200, answer)],
                                validator=lambda r, i, key=selected, check=validator:
                                check(r, i, key, "test-alias-model")).start()
        try:
            env = h.env(home, work, TYP0_PROVIDER=provider, TYP0_BASE_URL=server.base_url,
                        TYP0_MODEL="test-alias-model", **{variable: selected})
            proc = h.ask(env, work)
            h.expect_answer(proc, FINAL_GEMINI if provider == "google" else FINAL_OPENAI)
            need(len(server.records) == 1, "environment credential caused unexpected requests")
            server.assert_clean(variable)
        finally:
            server.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--binary", default=DEFAULT_BINARY,
                        help="path to the compiled typ0 binary (default: build/typ0-raw)")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--keep-temp", action="store_true")
    parser.add_argument("--expect-providers", default="",
                        help="comma-separated override of required provider names")
    args = parser.parse_args()

    binary = args.binary
    if not os.path.isfile(binary) and binary == DEFAULT_BINARY:
        fallback = os.path.join(ROOT, "build", "typ0")
        if os.path.isfile(fallback):
            binary = fallback
    if not os.path.isfile(binary) or not os.access(binary, os.X_OK):
        print("compiled binary not found or not executable: %s" % binary, file=sys.stderr)
        return 2

    expected_literals = ([s.strip().lower() for s in args.expect_providers.split(",") if s.strip()]
                         if args.expect_providers else list(PROVIDER_ALIASES))

    h = Harness(binary, verbose=args.verbose, keep_temp=args.keep_temp)
    try:
        # Discover the provider names the binary advertises before running scenarios.
        home, work = h.case_dirs("discover")
        listing = h.run(["providers"], h.env(home, work), work)
        if listing.returncode != 0:
            print("FAIL providers: exit %d: %s" % (listing.returncode, listing.stderr),
                  file=sys.stderr)
            return 1
        listing_tokens = set(re.findall(r"[a-z0-9][a-z0-9._-]*", listing.stdout.lower()))
        available = resolve_providers(listing.stdout)
        missing = [name for name in expected_literals if name not in listing_tokens
                   and not (name in PROVIDER_ALIASES and name in available)]
        if missing:
            print("FAIL providers: missing %s; output was:\n%s" %
                  (", ".join(missing), listing.stdout), file=sys.stderr)
            return 1

        tests = [
            ("cli-help-and-selection", lambda: test_cli_help_and_providers(h, available, expected_literals)),
            ("missing-key-diagnostics", lambda: test_missing_key_diagnostics(h, available)),
            ("gateway-regression", lambda: test_gateway_regression(h)),
            ("openai-compatible-tool-loop", lambda: test_openai_compatible(h, available)),
            ("anthropic-native-tool-result", lambda: test_anthropic_native(h, available)),
            ("gemini-native-tool-result", lambda: test_gemini_native(h, available)),
            ("login-logout-compatibility", lambda: test_login_logout(h, available)),
            ("errors-and-truncated-stream", lambda: test_errors_and_truncated_stream(h, available)),
            ("credential-isolation", lambda: test_credential_isolation(h, available)),
            ("configuration-security-boundaries", lambda: test_configuration_boundaries(h, available)),
            ("responses-api-tool-result", lambda: test_responses_native(h, available)),
            ("tui-provider-lifecycle", lambda: test_tui_provider_lifecycle(h, available)),
            ("environment-key-precedence", lambda: test_environment_key_precedence(h, available)),
        ]

        passed = 0
        for name, fn in tests:
            report(name, fn)
            passed += 1
        print("\n%d/%d provider E2E checks passed against %s" % (passed, len(tests), binary))
        return 0
    except Exception:
        print("\nprovider E2E failed", file=sys.stderr)
        return 1
    finally:
        h.close()


if __name__ == "__main__":
    sys.exit(main())
