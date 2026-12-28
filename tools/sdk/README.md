# Run the agent from another program

The Python, Node and POSIX C adapters launch the native executable once per request. They use standard libraries, carry no provider code and add no bytes to the native build. They require a local executable. The process boundary keeps terminal, network and session state separate from your application's memory.

Set `AGENT_BIN` to its absolute path. From a built checkout you can run the examples in this directory after the following setup.

```sh
name=$(sed -n 's/^pub const NAME: str = "\([^"]*\)"$/\1/p' src/main.blood)
export AGENT_BIN="$PWD/build/$name"
cd tools/sdk
```

Configure a model in the native CLI first. A request can read project files, call tools and incur provider charges. Pass only trusted CLI options and working directories. The examples use `--mode ask`, so operations requiring approval are refused during a headless run.

## Python

Copy [agent.py](agent.py) alongside your application.

```python
from agent import ask

result = ask("Where are retries handled?",
             flags=["--mode", "ask", "--max-time", "30s", "--no-save"],
             on_event=lambda event: print(event["type"]))
if not result["ok"]:
    raise RuntimeError(result["error"])
print(result["final_output"])
```

## Node

Import [agent.mjs](agent.mjs) as an ES module.

```js
import { ask } from "./agent.mjs"

const result = await ask("Where are retries handled?", {
  flags: ["--mode", "ask", "--max-time", "30s", "--no-save"],
  onEvent: event => console.log(event.type),
})
if (!result.ok) throw new Error(result.error)
console.log(result.final_output)
```

Both functions accept `binary` and `cwd`. Omit the callback to request just the final object. The callbacks receive progress only. Node awaits async callbacks. Check the returned `ok` flag even when the process exits normally. Invalid input, spawn errors, malformed streams and missing or inconsistent exit statuses raise exceptions. Diagnostics go to the parent's stderr.

## POSIX C

Include [agent.h](agent.h) in a POSIX.1-2008 program. This example reads the entire prompt from standard input, so pipe text or send EOF.

```c
#define _POSIX_C_SOURCE 200809L
#include "agent.h"

static int show(const char *json, size_t length, void *context) {
    (void)length;
    (void)context;
    puts(json);
    return 0;
}

int main(int argc, char **argv, char **envp) {
    (void)argc;
    (void)argv;
    char *flags[] = {"--mode", "ask", "--max-time", "30s", "--no-save", NULL};
    int code = agent_ask(getenv("AGENT_BIN"), STDIN_FILENO, flags, envp, show, NULL);
    if (code < 0) { perror("agent_ask"); return 1; }
    return code;
}
```

The synchronous function uses `posix_spawn` without a shell. Supply a readable file descriptor positioned at the prompt, a null-terminated options array or NULL and an explicit environment. Close unrelated descriptors on exec. For pipes, close the writer at EOF and mark it close-on-exec. Keep ownership of the input descriptor and let the adapter reap its child.

The callback receives each UTF-8 JSON line including the result. Its borrowed string excludes the newline and is NUL-terminated. Return nonzero to interrupt the child and receive `-1` with `errno == ECANCELED`. The function returns the process status, 128 plus the signal number or `-1` with errno for local errors. The caller parses JSON.

## Protocol for other languages

Launch `"$AGENT_BIN" ask --json-stream -` with your working directory and send a UTF-8 prompt to stdin, closing it at EOF. The CLI's usual limits for piped input apply. Reserve stdout for newline-delimited JSON. Allow additional fields and event types.

| Event | Main fields |
| --- | --- |
| `start` | `session_id`, `model`, `cwd` |
| `text` | `text` fragment, possibly from an intermediate step |
| `tool_start` | `tool`, `label` |
| `tool_end` | `tool`, `label`, `ok`, optional `path`, `added`, `removed` |
| `result` | `ok`, `exit_code`, `final_output`, `usage`, `cost_usd`, `files_changed`, `tool_calls`, optional `error` or schema-validated `value` |

Use `--json` to get just the result. Early configuration and argument errors can terminate the process before any event. Check exit status and the final object. Statuses are 0 for success, 1 for failure, 2 for usage, 3 for step limit, 4 for reported cost limit, 5 for timeout, 6 for schema failure and 130 for interruption. A provider may omit cost data.

## Editors

- **Neovim**. Put [agent.lua](editors/agent.lua) in your config's `plugin/` directory and run `:Agent`. It opens a terminal split using [jobstart](https://neovim.io/doc/user/vimfn.html#jobstart()).
- **VS Code**. Merge [tasks.json](editors/tasks.json) into `.vscode/tasks.json` and run **Tasks: Run Task** → **Start coding agent**. The [process task](https://code.visualstudio.com/docs/debugtest/tasks) launches the TUI in a dedicated terminal.
- **Zed**. Merge [zed.json](editors/zed.json) into your [custom agent settings](https://zed.dev/docs/ai/external-agents#custom-agents). Replace the example path and start a new external agent thread. The `acp` command speaks JSON-RPC over stdio.

Launch Neovim and VS Code with `AGENT_BIN` exported. Editors started from a desktop launcher may need the absolute path in their settings instead.
