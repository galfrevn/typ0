"""Translate a supervised native ask process into bounded, non-authoritative observations."""

import asyncio
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
import os

from . import protocol


@dataclass(frozen=True)
class Outcome:
    status: str
    returncode: int = None
    cost_status: str = "unknown"
    cost_microusd: int = None
    declined: int = None
    value: object = None


def _number(token):
    if len(token) > 64:
        raise ValueError
    value = Decimal(token)
    if not value.is_finite() or abs(value.as_tuple().exponent) > 64:
        raise ValueError
    return value


def _integer(token):
    if len(token) > 21:
        raise ValueError
    return int(token)


def _check_unicode(value):
    if isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, dict):
        for key, item in value.items():
            key.encode("utf-8")
            _check_unicode(item)
    elif isinstance(value, list):
        for item in value:
            _check_unicode(item)


def _native(line):
    # Native frames have decimal costs and no v1 envelope. Share only the structural guards.
    protocol._bound_containers(line)
    event = json.loads(line.decode("utf-8"), object_pairs_hook=protocol._unique,
                       parse_float=_number, parse_constant=_number, parse_int=_integer)
    if type(event) is not dict or type(event.get("type")) is not str or not event["type"]:
        raise ValueError
    if b"\\u" in line:
        _check_unicode(event)
    return event


def _count(value):
    return type(value) is int and 0 <= value < 2**64


def _price(result):
    status = result.get("cost_status")
    amount = result.get("cost_usd")
    if status not in ("reported", "estimated", "partial") or amount is None:
        return "unknown", None
    usage = result.get("usage")
    cost = usage.get("cost") if type(usage) is dict else None
    if not _count(cost) or type(amount) not in (int, Decimal) or amount != Decimal(cost).scaleb(-6):
        raise ValueError
    return status, cost


def _finish(result, code, check_value):
    if code < 0:
        return Outcome("signal", code)
    if result is None:
        return Outcome("no_result", code)
    if (not _count(result.get("exit_code")) or result["exit_code"] != code
            or result.get("ok") is not (code == 0) or code not in (0, 1, 2, 3, 4, 5, 6, 130)):
        return Outcome("incompatible", code)
    output = result.get("final_output")
    if type(output) is not str or (not code and not output.strip()):
        return Outcome("incompatible", code)
    calls = result.get("calls")
    declined = calls.get("declined") if type(calls) is dict else None
    if not _count(declined):
        return Outcome("incompatible", code)
    try:
        price, cost = _price(result)
    except ValueError:
        return Outcome("incompatible", code)
    value = None
    if "still_running" in result:
        status = "detached"
    elif declined:
        status = "denied"
    elif code:
        status = {1: "indeterminate", 2: "usage", 3: "step_limit", 4: "cost_limit",
                  5: "timeout", 6: "invalid_schema", 130: "cancelled"}[code]
    elif check_value is None:
        status = "completed" if "value" not in result else "incompatible"
    elif "value" not in result or check_value(result["value"]) is not True:
        status = "invalid_schema"
    else:
        status, value = "typed", result["value"]
    return Outcome(status, code, price, cost, declined, value)


async def _exchange(child, data, check_value, on_progress):
    child.stdin.write(data)
    child.stdin.close()
    identity = result = None
    total = frames = 0
    while True:
        try:
            line = await child.stdout.readuntil(b"\n")
        except asyncio.IncompleteReadError as eof:
            code = await child.wait()
            if eof.partial and code >= 0:
                return Outcome("truncated", code)
            return _finish(result, code, check_value)
        except asyncio.LimitOverrunError:
            return Outcome("output_limit")
        total += len(line)
        frames += 1
        if not frames % 64:
            await asyncio.sleep(0)
        if len(line) > protocol.MAX_LINE or total > 4 * 1024 * 1024:
            return Outcome("output_limit")
        if result is not None:
            return Outcome("invalid_stream")
        try:
            event = _native(line)
        except (ValueError, InvalidOperation):
            return Outcome("invalid_stream")
        kind = event["type"]
        if kind == "start":
            identity_fields = event.get("session_id"), event.get("model")
            if identity or not all(type(s) is str and 0 < len(s) <= 256 for s in identity_fields):
                return Outcome("invalid_stream")
            identity = identity_fields
        elif identity is None:
            return Outcome("invalid_stream")
        elif kind == "result":
            if (event.get("session_id"), event.get("model")) != identity:
                return Outcome("incompatible")
            result = event
            continue
        elif kind == "text":
            if type(event.get("text")) is not str:
                return Outcome("invalid_stream")
        elif kind in ("tool_start", "tool_end"):
            if (type(event.get("tool")) is not str or type(event.get("label")) is not str
                    or kind == "tool_end" and type(event.get("ok")) is not bool):
                return Outcome("invalid_stream")
        else:
            continue
        if on_progress:
            on_progress(kind, event["ok"] if kind == "tool_end" else None)


async def ask(launch, binary, prompt, *, steps, seconds, schema=None, check_value=None, on_progress=None):
    """Use a trusted async launch context that isolates and retires the whole attempt."""
    if (type(binary) is not str or not os.path.isabs(binary) or "\0" in binary
            or type(prompt) is not str or not 0 < len(prompt) <= protocol.MAX_LINE
            or "\0" in prompt or not prompt.strip()
            or type(steps) is not int or not 0 < steps <= 2**31 - 1
            or type(seconds) is not int or not 0 < seconds <= 2**31 - 1):
        raise ValueError("Invalid request")
    data = prompt.encode("utf-8")
    if len(data) > protocol.MAX_LINE:
        raise ValueError("Prompt exceeds the native inline limit")
    argv = [binary, "ask", "--json-stream", "--no-save", "--mode", "ask",
            "--max-steps", str(steps), "--max-time", f"{seconds}s"]
    if schema is not None or check_value is not None:
        if (type(schema) is not str or not os.path.isabs(schema) or "\0" in schema
                or not callable(check_value)):
            raise ValueError("Expected an absolute schema path and a trusted value check")
        argv.extend(("--schema", schema))
    argv.append("-")
    async with launch(argv) as child:
        try:
            return await asyncio.wait_for(_exchange(child, data, check_value, on_progress), seconds)
        except asyncio.TimeoutError:
            return Outcome("timeout")
        except (BrokenPipeError, ConnectionResetError):
            return Outcome("indeterminate")
