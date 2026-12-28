"""Run a headless request, optionally consuming progress as it arrives."""

import json
import os
import subprocess


def ask(prompt, *, binary=None, cwd=None, flags=(), on_event=None):
    """Return the CLI result, including failures. Pass trusted CLI options in flags."""
    binary = binary or os.environ.get("AGENT_BIN")
    if not binary or not os.path.isabs(binary):
        raise ValueError("Set AGENT_BIN or binary to an absolute executable path")
    if not isinstance(prompt, str) or not prompt.strip() or "\0" in prompt:
        raise ValueError("Expected a nonempty text prompt")
    mode = "--json-stream" if on_event else "--json"
    args = [binary, "ask", mode, *flags, "-"]
    result = None
    with subprocess.Popen(args, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            try:
                with proc.stdin:
                    proc.stdin.write(prompt.encode("utf-8"))
            except BrokenPipeError:
                pass  # Invalid options or credentials can end the process before input.
            for line in proc.stdout:
                event = json.loads(line)
                if result is not None or not isinstance(event, dict):
                    raise ValueError("Unexpected agent event")
                if event.get("type") == "result":
                    result = event
                elif on_event:
                    on_event(event)
            code = proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
    if result is None or result.get("exit_code") != code:
        raise RuntimeError(f"Agent exited with status {code} without a matching result")
    return result
