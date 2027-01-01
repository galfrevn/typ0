"""Optional reduced MCP 2025-06-18 stdio server for a trusted local Monitor.

Tools are fixed: get, follow, delegate, cancel, answer. get is a project-scoped
authorized queue page snapshot. No identity or authority is taken from MCP
input.

MCP request cancellation (notifications/cancelled) stops only the wait for an
in-flight stdio response. It is not durable job cancellation. Use the cancel
tool for that, which returns only a pending receipt from the supplied Monitor.
A synchronous Monitor call is not interrupted by request cancellation. The
call runs to completion and keeps the single worker occupied until done.
initialize is not cancellable.

Limits: 32 KiB LF UTF-8 lines, 4 in-flight requests, one session, one
serialized monitor worker. get reads one queue page.
Unsupported: prompts, resources, sampling, roots, logging, progress, batching,
server-initiated requests, and capabilities beyond tools. No network or shell.
"""
import asyncio
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date

SUPPORTED = "2025-06-18"
MAX_LINE = 32768
MAX_INFLIGHT = 4
MAX_ARGS = 1024
MAX_TEXT = 3500
UINT_MAX = 10 ** 16 - 1
ERROR_TEXTS = frozenset((
    "Invalid request.", "Request too large.", "Unsupported version.",
    "Out of scope.", "Stale revision.", "Event gap.", "Conflict.", "Denied.",
    "Expired.", "Unsupported.", "Indeterminate.", "Unavailable.",
    "Invalid command.", "Unsupported command.", "Request rejected.",
))


def _tool(name, desc, props, required):
    return {
        "name": name,
        "description": desc,
        "inputSchema": {
            "type": "object",
            "properties": props,
            "required": required,
            "additionalProperties": False,
        },
    }


TOOLS = [
    _tool("get", "Read one page of the authorized project queue snapshot.",
          {"cursor": {"type": "integer", "minimum": 0}}, ["cursor"]),
    _tool("follow", "Read authorized job events.",
          {"job_id": {"type": "string", "minLength": 1},
           "cursor": {"type": "integer", "minimum": 0}},
          ["job_id", "cursor"]),
    _tool("delegate", "Delegate a fixed authorized input reference.",
          {"ref": {"type": "string", "minLength": 1}}, ["ref"]),
    _tool("cancel", "Request durable job cancellation.",
          {"job_id": {"type": "string", "minLength": 1},
           "revision": {"type": "integer", "minimum": 1},
           "idempotency_key": {"type": "string", "minLength": 1}},
          ["job_id", "revision", "idempotency_key"]),
    _tool("answer", "Submit an answer to a job question.",
          {"job_id": {"type": "string", "minLength": 1},
           "revision": {"type": "integer", "minimum": 1},
           "question_id": {"type": "string", "minLength": 1},
           "choice": {"type": "string", "minLength": 1},
           "idempotency_key": {"type": "string", "minLength": 1}},
          ["job_id", "revision", "question_id", "choice",
           "idempotency_key"]),
]
TOOL_NAMES = frozenset(t["name"] for t in TOOLS)


def _token(value):
    return (type(value) is str and 0 < len(value) <= MAX_ARGS
            and all(ord(ch) >= 33 and ord(ch) != 127 and not ch.isspace()
                    for ch in value))


def _uint(value):
    return type(value) is int and 0 <= value <= UINT_MAX


def _pos(value):
    return type(value) is int and 1 <= value <= UINT_MAX


def _command(name, args):
    if type(args) is not dict:
        return None
    keys = set(args)
    if name == "get":
        if keys != {"cursor"} or not _uint(args["cursor"]):
            return None
        cmd = "queue " + str(args["cursor"])
    elif name == "follow":
        if (keys != {"job_id", "cursor"} or not _token(args["job_id"])
                or not _uint(args["cursor"])):
            return None
        cmd = "follow %s %d" % (args["job_id"], args["cursor"])
    elif name == "delegate":
        if keys != {"ref"} or not _token(args["ref"]):
            return None
        cmd = "delegate " + args["ref"]
    elif name == "cancel":
        if (keys != {"job_id", "revision", "idempotency_key"}
                or not _token(args["job_id"]) or not _pos(args["revision"])
                or not _token(args["idempotency_key"])):
            return None
        cmd = "cancel %s %d %s" % (
            args["job_id"], args["revision"], args["idempotency_key"])
    elif name == "answer":
        if (keys != {"job_id", "revision", "question_id", "choice",
                     "idempotency_key"}
                or not _token(args["job_id"]) or not _pos(args["revision"])
                or not _token(args["question_id"])
                or not _token(args["choice"])
                or not _token(args["idempotency_key"])):
            return None
        cmd = "answer %s %d %s %s %s" % (
            args["job_id"], args["revision"], args["question_id"],
            args["choice"], args["idempotency_key"])
    else:
        return None
    return cmd if len(cmd) <= MAX_ARGS else None


class _Dup(Exception):
    pass


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise _Dup()
        obj[key] = value
    return obj


def _bad_const(value):
    raise ValueError()


def _load(text):
    return json.loads(text, object_pairs_hook=_pairs,
                      parse_constant=_bad_const)


def _valid_id(value):
    return type(value) is int or type(value) is str


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": code, "message": message}}


class _Rpc(Exception):
    def __init__(self, code, message):
        self.code = code
        self.msg = message


class _Session:
    def __init__(self, monitor, writer):
        self.monitor = monitor
        self.writer = writer
        self.state = "new"
        self.inflight = {}
        self.lock = asyncio.Lock()
        self._worker_busy = False
        self._worker_future = None
        self._executor = ThreadPoolExecutor(max_workers=1)

    def close(self):
        self._executor.shutdown(wait=False)

    def _worker_done(self, fut):
        if self._worker_future is fut:
            self._worker_future = None
        self._worker_busy = False
        if not fut.cancelled():
            try:
                fut.result()
            except BaseException:
                pass

    async def send(self, obj):
        line = json.dumps(obj, separators=(",", ":"), ensure_ascii=True) + "\n"
        async with self.lock:
            self.writer.write(line.encode("ascii"))
            await self.writer.drain()

    async def error(self, request_id, code, message):
        await self.send(_error(request_id, code, message))

    async def message(self, msg):
        if type(msg) is not dict or msg.get("jsonrpc") != "2.0":
            await self.error(None, -32600, "Invalid Request")
            return
        has_id = "id" in msg
        request_id = msg.get("id")
        if has_id and not _valid_id(request_id):
            await self.error(None, -32600, "Invalid Request")
            return
        allowed = {"jsonrpc", "method", "params"}
        if has_id:
            allowed.add("id")
        if set(msg) - allowed:
            await self.error(request_id if has_id else None,
                             -32600, "Invalid Request")
            return
        method = msg.get("method")
        if type(method) is not str or not method:
            await self.error(request_id if has_id else None,
                             -32600, "Invalid Request")
            return
        params = msg.get("params", {})
        if type(params) is not dict:
            if has_id:
                await self.error(request_id, -32602, "Invalid params")
            return
        if not has_id:
            await self.notification(method, params)
            return
        if request_id in self.inflight:
            await self.error(request_id, -32600, "Duplicate request id")
            return
        if len(self.inflight) >= MAX_INFLIGHT:
            await self.error(request_id, -32000, "Busy")
            return
        task = asyncio.create_task(self.request(method, params, request_id))
        self.inflight[request_id] = (method, task)
        task.add_done_callback(
            lambda done, key=request_id: self.inflight.pop(key, None))

    async def request(self, method, params, request_id):
        try:
            result = await self.dispatch(method, params)
            await self.send({"jsonrpc": "2.0", "id": request_id,
                             "result": result})
        except asyncio.CancelledError:
            return
        except _Rpc as exc:
            await self.error(request_id, exc.code, exc.msg)
        except Exception:
            await self.error(request_id, -32603, "Internal error")

    async def dispatch(self, method, params):
        if method == "initialize":
            if self.state != "new":
                raise _Rpc(-32600, "Already initialized")
            if set(params) != {"protocolVersion", "capabilities", "clientInfo"}:
                raise _Rpc(-32602, "Invalid params")
            protocol_version = params["protocolVersion"]
            if type(protocol_version) is not str:
                raise _Rpc(-32602, "Unsupported protocol version")
            try:
                offered = date.fromisoformat(protocol_version)
            except ValueError:
                raise _Rpc(-32602, "Unsupported protocol version")
            if offered.isoformat() != protocol_version:
                raise _Rpc(-32602, "Unsupported protocol version")
            if (type(params["capabilities"]) is not dict
                    or type(params["clientInfo"]) is not dict):
                raise _Rpc(-32602, "Invalid params")
            self.state = "initializing"
            return {
                "protocolVersion": SUPPORTED,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "local-mcp", "version": "1"},
            }
        if method == "notifications/initialized":
            raise _Rpc(-32600, "Invalid Request")
        if self.state != "ready":
            raise _Rpc(-32600, "Not initialized")
        if method == "ping":
            if params:
                raise _Rpc(-32602, "Invalid params")
            return {}
        if method == "tools/list":
            if params:
                raise _Rpc(-32602, "Invalid params")
            return {"tools": TOOLS}
        if method == "tools/call":
            if set(params) != {"name", "arguments"}:
                raise _Rpc(-32602, "Invalid params")
            name = params["name"]
            args = params["arguments"]
            if (type(name) is not str or type(args) is not dict
                    or name not in TOOL_NAMES):
                raise _Rpc(-32602, "Invalid params")
            command = _command(name, args)
            if command is None:
                raise _Rpc(-32602, "Invalid params")
            if self._worker_busy:
                return {"content": [{"type": "text",
                                     "text": "Unavailable."}],
                        "isError": True}
            loop = asyncio.get_running_loop()
            self._worker_busy = True
            try:
                fut = loop.run_in_executor(
                    self._executor, self.monitor, command)
            except Exception:
                self._worker_busy = False
                raise _Rpc(-32603, "Internal error")
            self._worker_future = fut
            fut.add_done_callback(self._worker_done)
            text = await asyncio.shield(fut)
            is_error = False
            if type(text) is not str:
                text = "Unavailable."
                is_error = True
            else:
                if len(text) > MAX_TEXT:
                    text = text[:MAX_TEXT - 3] + "..."
                is_error = text in ERROR_TEXTS
            return {"content": [{"type": "text", "text": text}],
                    "isError": is_error}
        if method == "notifications/cancelled":
            raise _Rpc(-32600, "Invalid Request")
        raise _Rpc(-32601, "Method not found")

    async def notification(self, method, params):
        if method == "notifications/initialized":
            if self.state == "initializing" and not params:
                self.state = "ready"
            return
        if method == "notifications/cancelled":
            if ("requestId" not in params
                    or set(params) - {"requestId", "reason"}):
                return
            if not _valid_id(params["requestId"]):
                return
            if ("reason" in params
                    and type(params["reason"]) is not str):
                return
            entry = self.inflight.get(params["requestId"])
            if entry is not None:
                req_method, task = entry
                if req_method != "initialize":
                    task.cancel()
            return


async def _serve(monitor):
    if not callable(monitor):
        raise TypeError("monitor must be callable")
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=MAX_LINE + 1)
    await loop.connect_read_pipe(
        lambda: asyncio.streams.StreamReaderProtocol(reader),
        sys.stdin.buffer)
    wt, wp = await loop.connect_write_pipe(
        asyncio.streams.FlowControlMixin, sys.stdout.buffer)
    writer = asyncio.StreamWriter(wt, wp, None, loop)
    session = _Session(monitor, writer)
    try:
        while True:
            try:
                line = await reader.readline()
            except ValueError:
                await session.error(None, -32700, "Parse error")
                continue
            if not line or not line.endswith(b"\n"):
                break
            body = line[:-1]
            if (not body or len(body) > MAX_LINE or b"\r" in body):
                await session.error(None, -32700, "Parse error")
                continue
            try:
                msg = _load(body.decode("utf-8"))
            except Exception:
                await session.error(None, -32700, "Parse error")
                continue
            await session.message(msg)
    finally:
        tasks = []
        for entry in list(session.inflight.values()):
            _, task = entry
            task.cancel()
            tasks.append(task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        worker = session._worker_future
        if worker is not None:
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        session.close()
        try:
            writer.close()
        except Exception:
            pass


def serve(monitor):
    asyncio.run(_serve(monitor))


async def serve_async(monitor):
    await _serve(monitor)


__all__ = ("serve", "serve_async")
