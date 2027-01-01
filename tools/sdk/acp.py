"""Reduced ACP v1 local process server over bounded JSON-RPC 2.0 stdio.

At most four monitor calls execute concurrently across all sessions. A
session/cancel notification replies cancelled promptly and suppresses any
session/update, but the session stays busy until the executing monitor call
has actually finished. Running mutations may complete and need explicit job
cancellation. Duplicate concurrent request ids are rejected.
"""

import asyncio
import concurrent.futures
import inspect
import json
import os
import sys

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
NOT_INITIALIZED = -32000
UNAUTHORIZED = -32001
SESSION_BUSY = -32002
LIMIT_REACHED = -32003

MAX_LINE = 16384
READ_CHUNK = 4096
MAX_CWD = 4096
MAX_PROMPT = 1024
MAX_SCOPE = 256
MAX_SESSION_ID = 128
MAX_METHOD = 64
MAX_AGENT_TEXT = 4096
MAX_SESSIONS_DEFAULT = 64
MAX_SESSIONS_LIMIT = 1024
MAX_MONITORS = 4

_COMMANDS = frozenset(("queue", "follow", "delegate", "answer", "cancel"))
_TOO_LONG = object()


class _RpcError(Exception):
    __slots__ = ("code", "message")

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class _Session:
    __slots__ = ("id", "project", "monitor", "active", "cancel_event")

    def __init__(self, session_id, project, monitor):
        self.id = session_id
        self.project = project
        self.monitor = monitor
        self.active = False
        self.cancel_event = None


def _object_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key")
        obj[key] = value
    return obj


def _reject_constant(_value):
    raise ValueError("invalid constant")


def _valid_scope(value):
    return (
        type(value) is str
        and 0 < len(value) <= MAX_SCOPE
        and all(33 <= ord(ch) <= 126 for ch in value)
    )


def _valid_agent_text(value):
    return (
        type(value) is str
        and 0 < len(value) <= MAX_AGENT_TEXT
        and all(32 <= ord(ch) <= 126 for ch in value)
    )


def _valid_cwd(value):
    if type(value) is not str or not value or len(value) > MAX_CWD:
        return False
    if "\x00" in value:
        return False
    try:
        if len(value.encode("utf-8")) > MAX_CWD:
            return False
    except UnicodeEncodeError:
        return False
    return os.path.isabs(value)


async def _iter_frames(reader):
    buf = bytearray()
    discarding = False
    while True:
        while True:
            idx = buf.find(b"\n")
            if idx < 0:
                break
            line = bytes(buf[:idx])
            del buf[:idx + 1]
            if discarding:
                discarding = False
                yield _TOO_LONG
            elif len(line) > MAX_LINE:
                yield _TOO_LONG
            else:
                yield line
        if len(buf) > MAX_LINE:
            discarding = True
            buf.clear()
        chunk = await reader.read(READ_CHUNK)
        if not chunk:
            return
        if discarding:
            idx = chunk.find(b"\n")
            if idx < 0:
                continue
            discarding = False
            tail = chunk[idx + 1:]
            if tail:
                buf.extend(tail)
            yield _TOO_LONG
        else:
            buf.extend(chunk)


class AcpServer:
    def __init__(self, resolver, monitor_for, max_sessions=MAX_SESSIONS_DEFAULT):
        if not callable(resolver):
            raise ValueError("resolver required")
        if not callable(monitor_for):
            raise ValueError("monitor required")
        if (
            type(max_sessions) is not int
            or max_sessions < 1
            or max_sessions > MAX_SESSIONS_LIMIT
        ):
            raise ValueError("invalid session limit")
        self._resolver = resolver
        if hasattr(monitor_for, "project"):
            self._fixed_monitor = monitor_for
            self._monitor_factory = None
        else:
            self._fixed_monitor = None
            self._monitor_factory = monitor_for
        self._max_sessions = max_sessions
        self._initialized = False
        self._sessions = {}
        self._pending_new = 0
        self._pending_ids = set()
        self._tasks = set()
        self._writer = None
        self._write_lock = None
        self._monitor_semaphore = None
        self._executor = None

    async def _send(self, obj):
        if self._writer is None or self._write_lock is None:
            return False
        try:
            data = json.dumps(
                obj,
                ensure_ascii=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("ascii") + b"\n"
            async with self._write_lock:
                self._writer.write(data)
                await self._writer.drain()
            return True
        except Exception:
            return False

    async def _send_result(self, request_id, result):
        await self._send({
            "jsonrpc": "2.0",
            "id": request_id,
            "result": result,
        })

    async def _send_error(self, request_id, code, message):
        await self._send({
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": code, "message": message},
        })

    def _spawn(self, coro):
        task = asyncio.create_task(coro)
        self._tasks.add(task)

        def done(finished):
            self._tasks.discard(finished)
            try:
                if not finished.cancelled():
                    finished.exception()
            except BaseException:
                pass

        task.add_done_callback(done)
        return task

    async def _call_maybe(self, fn, arg):
        loop = asyncio.get_running_loop()
        executor = self._executor or None
        value = await loop.run_in_executor(executor, fn, arg)
        if inspect.isawaitable(value):
            value = await value
        return value

    async def _resolve_project(self, cwd):
        try:
            project = await self._call_maybe(self._resolver, cwd)
        except Exception:
            raise _RpcError(UNAUTHORIZED, "Unauthorized.")
        if not _valid_scope(project):
            raise _RpcError(UNAUTHORIZED, "Unauthorized.")
        return project

    async def _get_monitor(self, project):
        if self._fixed_monitor is not None:
            monitor = self._fixed_monitor
        else:
            try:
                monitor = await self._call_maybe(self._monitor_factory, project)
            except Exception:
                raise _RpcError(UNAUTHORIZED, "Unauthorized.")
        if not callable(monitor):
            raise _RpcError(UNAUTHORIZED, "Unauthorized.")
        try:
            monitor_project = getattr(monitor, "project")
        except Exception:
            raise _RpcError(UNAUTHORIZED, "Unauthorized.")
        if monitor_project != project:
            raise _RpcError(UNAUTHORIZED, "Unauthorized.")
        return monitor

    def _new_session_id(self):
        for _ in range(8):
            session_id = os.urandom(24).hex()
            if session_id not in self._sessions:
                return session_id
        raise _RpcError(INTERNAL_ERROR, "Internal error.")

    async def _handle_initialize(self, request_id, params):
        try:
            if self._initialized:
                raise _RpcError(INVALID_REQUEST, "Already initialized.")
            if type(params) is not dict:
                raise _RpcError(INVALID_PARAMS, "Invalid params.")
            allowed = {"protocolVersion", "clientCapabilities", "clientInfo"}
            if set(params) - allowed:
                raise _RpcError(INVALID_PARAMS, "Invalid params.")
            protocol_version = params.get("protocolVersion")
            if type(protocol_version) is not int or protocol_version != 1:
                raise _RpcError(INVALID_PARAMS, "Unsupported protocol version.")
            for key in ("clientCapabilities", "clientInfo"):
                if key in params and type(params[key]) is not dict:
                    raise _RpcError(INVALID_PARAMS, "Invalid params.")
            self._initialized = True
            await self._send_result(request_id, {
                "protocolVersion": 1,
                "agentCapabilities": {},
            })
        except _RpcError as exc:
            await self._send_error(request_id, exc.code, exc.message)
        except Exception:
            await self._send_error(request_id, INTERNAL_ERROR, "Internal error.")

    async def _request_new_session(self, request_id, params):
        if not self._initialized:
            await self._send_error(request_id, NOT_INITIALIZED, "Not initialized.")
            return None
        try:
            if type(params) is not dict or set(params) != {"cwd", "mcpServers"}:
                raise _RpcError(INVALID_PARAMS, "Invalid params.")
            cwd = params["cwd"]
            if not _valid_cwd(cwd):
                raise _RpcError(INVALID_PARAMS, "Invalid params.")
            mcp_servers = params["mcpServers"]
            if type(mcp_servers) is not list or len(mcp_servers) != 0:
                raise _RpcError(INVALID_PARAMS, "Invalid params.")
            if len(self._sessions) + self._pending_new >= self._max_sessions:
                raise _RpcError(LIMIT_REACHED, "Limit reached.")
        except _RpcError as exc:
            await self._send_error(request_id, exc.code, exc.message)
            return None
        self._pending_new += 1
        return self._spawn(self._handle_new_session(request_id, cwd))

    async def _handle_new_session(self, request_id, cwd):
        try:
            project = await self._resolve_project(cwd)
            monitor = await self._get_monitor(project)
            if len(self._sessions) >= self._max_sessions:
                raise _RpcError(LIMIT_REACHED, "Limit reached.")
            session_id = self._new_session_id()
            self._sessions[session_id] = _Session(session_id, project, monitor)
            await self._send_result(request_id, {"sessionId": session_id})
        except _RpcError as exc:
            await self._send_error(request_id, exc.code, exc.message)
        except asyncio.CancelledError:
            raise
        except Exception:
            await self._send_error(request_id, INTERNAL_ERROR, "Internal error.")
        finally:
            self._pending_new -= 1

    def _parse_prompt(self, params):
        if type(params) is not dict or set(params) != {"sessionId", "prompt"}:
            raise _RpcError(INVALID_PARAMS, "Invalid params.")
        session_id = params["sessionId"]
        if (
            type(session_id) is not str
            or not 0 < len(session_id) <= MAX_SESSION_ID
        ):
            raise _RpcError(INVALID_PARAMS, "Invalid params.")
        blocks = params["prompt"]
        if type(blocks) is not list or len(blocks) != 1:
            raise _RpcError(INVALID_PARAMS, "Invalid params.")
        block = blocks[0]
        if type(block) is not dict or set(block) != {"type", "text"}:
            raise _RpcError(INVALID_PARAMS, "Invalid params.")
        if block["type"] != "text":
            raise _RpcError(INVALID_PARAMS, "Invalid params.")
        text = block["text"]
        if type(text) is not str or not 0 < len(text) <= MAX_PROMPT:
            raise _RpcError(INVALID_PARAMS, "Invalid params.")
        if any(ord(ch) < 32 or ord(ch) > 126 for ch in text):
            raise _RpcError(INVALID_PARAMS, "Invalid params.")
        parts = text.strip().split()
        if not parts or parts[0] not in _COMMANDS:
            raise _RpcError(INVALID_PARAMS, "Invalid params.")
        return text, session_id

    async def _request_prompt(self, request_id, params):
        if not self._initialized:
            await self._send_error(request_id, NOT_INITIALIZED, "Not initialized.")
            return None
        try:
            text, session_id = self._parse_prompt(params)
        except _RpcError as exc:
            await self._send_error(request_id, exc.code, exc.message)
            return None
        session = self._sessions.get(session_id)
        if session is None:
            await self._send_error(request_id, INVALID_PARAMS, "Invalid session.")
            return None
        if session.active:
            await self._send_error(request_id, SESSION_BUSY, "Session busy.")
            return None
        event = asyncio.Event()
        session.active = True
        session.cancel_event = event
        try:
            return self._spawn(self._handle_prompt(request_id, session, text, event))
        except Exception:
            session.active = False
            session.cancel_event = None
            await self._send_error(request_id, INTERNAL_ERROR, "Internal error.")
            return None

    async def _acquire_monitor(self, event):
        """Acquire a monitor slot, racing against the session cancel event.

        Returns an acquire task that has completed successfully when the
        caller may proceed, or None when cancelled.
        """
        acquire_task = asyncio.ensure_future(self._monitor_semaphore.acquire())
        cancel_task = asyncio.ensure_future(event.wait())
        try:
            await asyncio.wait(
                (acquire_task, cancel_task),
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            if not cancel_task.done():
                cancel_task.cancel()
        if event.is_set():
            if not acquire_task.done():
                acquire_task.cancel()
            try:
                await acquire_task
            except asyncio.CancelledError:
                pass
            except BaseException:
                pass
            else:
                self._monitor_semaphore.release()
            return None
        if not acquire_task.done():
            acquire_task.cancel()
            try:
                await acquire_task
            except BaseException:
                pass
            return None
        try:
            acquire_task.result()
        except BaseException:
            return None
        return acquire_task

    async def _handle_prompt(self, request_id, session, text, event):
        cancel_task = None
        executor_future = None
        sem_acquired = False
        try:
            if event.is_set():
                await self._send_result(request_id, {"stopReason": "cancelled"})
                return
            cancel_task = asyncio.ensure_future(event.wait())
            acquired = await self._acquire_monitor(event)
            if acquired is None:
                await self._send_result(request_id, {"stopReason": "cancelled"})
                return
            sem_acquired = True
            if event.is_set():
                self._monitor_semaphore.release()
                sem_acquired = False
                await self._send_result(request_id, {"stopReason": "cancelled"})
                return
            loop = asyncio.get_running_loop()
            executor_future = loop.run_in_executor(
                self._executor,
                session.monitor,
                text,
            )
            await asyncio.wait(
                (executor_future, cancel_task),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if event.is_set():
                await self._send_result(request_id, {"stopReason": "cancelled"})
                if not executor_future.done():
                    try:
                        await executor_future
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        pass
                return
            try:
                result = executor_future.result()
            except Exception:
                raise _RpcError(INTERNAL_ERROR, "Internal error.")
            if not _valid_agent_text(result):
                raise _RpcError(INTERNAL_ERROR, "Internal error.")
            if event.is_set():
                await self._send_result(request_id, {"stopReason": "cancelled"})
                return
            await self._send({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": session.id,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": result},
                    },
                },
            })
            await self._send_result(request_id, {"stopReason": "end_turn"})
        except _RpcError as exc:
            await self._send_error(request_id, exc.code, exc.message)
        except asyncio.CancelledError:
            raise
        except Exception:
            await self._send_error(request_id, INTERNAL_ERROR, "Internal error.")
        finally:
            if cancel_task is not None and not cancel_task.done():
                cancel_task.cancel()
            if sem_acquired:
                self._monitor_semaphore.release()
            session.active = False
            session.cancel_event = None

    def _cancel_notification(self, params):
        if type(params) is not dict or set(params) != {"sessionId"}:
            return
        session_id = params.get("sessionId")
        if (
            type(session_id) is not str
            or not 0 < len(session_id) <= MAX_SESSION_ID
        ):
            return
        session = self._sessions.get(session_id)
        if (
            session is not None
            and session.active
            and session.cancel_event is not None
        ):
            session.cancel_event.set()

    async def _dispatch_request(self, request_id, method, params):
        if method == "initialize":
            await self._handle_initialize(request_id, params)
            return None
        if method == "session/new":
            return await self._request_new_session(request_id, params)
        if method == "session/prompt":
            return await self._request_prompt(request_id, params)
        if method == "session/cancel":
            await self._send_error(request_id, INVALID_REQUEST, "Invalid request.")
            return None
        await self._send_error(request_id, METHOD_NOT_FOUND, "Method not found.")
        return None

    async def _dispatch_frame(self, line):
        if b"\r" in line:
            await self._send_error(None, PARSE_ERROR, "Parse error.")
            return
        try:
            text = line.decode("utf-8")
            obj = json.loads(
                text,
                object_pairs_hook=_object_pairs,
                parse_constant=_reject_constant,
            )
        except (UnicodeDecodeError, ValueError, RecursionError):
            await self._send_error(None, PARSE_ERROR, "Parse error.")
            return
        if type(obj) is not dict:
            await self._send_error(None, INVALID_REQUEST, "Invalid request.")
            return
        has_id = "id" in obj
        raw_id = obj.get("id")
        id_ok = (
            has_id
            and (type(raw_id) is int or type(raw_id) is str)
        )
        if obj.get("jsonrpc") != "2.0":
            await self._send_error(
                raw_id if id_ok else None,
                INVALID_REQUEST,
                "Invalid request.",
            )
            return
        if has_id and not id_ok:
            await self._send_error(None, INVALID_REQUEST, "Invalid request.")
            return
        method = obj.get("method")
        if type(method) is not str or not method or len(method) > MAX_METHOD:
            await self._send_error(
                raw_id if has_id else None,
                INVALID_REQUEST,
                "Invalid request.",
            )
            return
        allowed = {"jsonrpc", "id", "method", "params"}
        if set(obj) - allowed:
            if has_id:
                await self._send_error(raw_id, INVALID_REQUEST, "Invalid request.")
            return
        params_present = "params" in obj
        params = obj.get("params")
        if not has_id:
            if method == "session/cancel" and params_present and type(params) is dict:
                self._cancel_notification(params)
            return
        if params_present and type(params) is not dict:
            await self._send_error(raw_id, INVALID_PARAMS, "Invalid params.")
            return
        if raw_id in self._pending_ids:
            await self._send_error(None, INVALID_REQUEST, "Duplicate request ID.")
            return
        self._pending_ids.add(raw_id)
        try:
            task = await self._dispatch_request(
                raw_id,
                method,
                params if params_present else None,
            )
        except Exception:
            self._pending_ids.discard(raw_id)
            await self._send_error(raw_id, INTERNAL_ERROR, "Internal error.")
            return
        if task is not None:
            task.add_done_callback(
                lambda _t, rid=raw_id: self._pending_ids.discard(rid)
            )
        else:
            self._pending_ids.discard(raw_id)

    async def serve(self, reader, writer):
        self._writer = writer
        self._write_lock = asyncio.Lock()
        self._monitor_semaphore = asyncio.Semaphore(MAX_MONITORS)
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=MAX_MONITORS,
            thread_name_prefix="acp-monitor",
        )
        try:
            async for frame in _iter_frames(reader):
                if frame is _TOO_LONG:
                    await self._send_error(None, PARSE_ERROR, "Parse error.")
                else:
                    await self._dispatch_frame(frame)
        finally:
            tasks = list(self._tasks)
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            self._tasks.clear()
            self._pending_ids.clear()
            self._writer = None
            self._write_lock = None
            if self._executor is not None:
                self._executor.shutdown(wait=False)
                self._executor = None
            self._monitor_semaphore = None


async def _run_stdio(resolver, monitor_for):
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    read_protocol = asyncio.StreamReaderProtocol(reader)
    read_transport, _ = await loop.connect_read_pipe(
        lambda: read_protocol,
        sys.stdin.buffer,
    )
    write_transport, write_protocol = await loop.connect_write_pipe(
        lambda: asyncio.streams.FlowControlMixin(loop=loop),
        sys.stdout.buffer,
    )
    writer = asyncio.StreamWriter(write_transport, write_protocol, None, loop)
    server = AcpServer(resolver, monitor_for)
    try:
        await server.serve(reader, writer)
    finally:
        writer.close()
        if read_transport is not None:
            read_transport.close()


def run_stdio(resolver, monitor_for):
    asyncio.run(_run_stdio(resolver, monitor_for))


def serve_stdio(resolver, monitor_for):
    run_stdio(resolver, monitor_for)
