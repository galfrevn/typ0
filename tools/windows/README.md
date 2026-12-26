# Windows terminal preview

Build a standalone Windows 10+ console executable on macOS or Linux. Use the Blood version in [package.blood](../../package.blood), LLVM 23 and LLD. Set `LLVM_BIN` to the LLVM bin directory if needed. The linker can also use the `lld-link` shipped with Rust.

```sh
tools/windows/build.sh x64
tools/windows/build.sh arm64
```

Each command prints the executable path in `build/`. The default is x64. Each PE targets a generic CPU, imports only Windows system DLLs and must be smaller than 300,000 bytes. Copy the matching executable to Windows. The interactive agent and `ask` share it.

## Open a terminal session

In PowerShell, choose your architecture and start in a trusted project directory. Use Windows Terminal or a console that supports VT output. For AI Gateway, set `AI_GATEWAY_API_KEY` or `VERCEL_OIDC_TOKEN`. For a local OpenAI-compatible streaming server, set the port and model on the command line.

```powershell
$agent = (Get-Item .\*-windows-x64.exe).FullName
& $agent
& $agent --base http://127.0.0.1:8080/v1 -m local
```

- Type `/` to open the command menu. Use `/model [id]`, `/help`, `/clear` or `/exit`. Clearing the conversation also ends its background jobs.
- Up and Down recall earlier prompts. Ctrl+J inserts a line break. Esc or Ctrl+C cancels a request. Ctrl+D exits at an empty prompt.
- Review each proposed tool call. **F8 allows one call and Esc declines it.** By default, commands, including an optional command after an edit, run as your Windows account without a sandbox. Child processes inherit your environment. Tool output can reach the model.
- `--mode full` authorizes tools without individual prompts, including file changes, commands and network requests. Saving a memory still requires approval. Use this mode only with trusted inputs and tools.

## Sessions

The terminal saves completed turns as plain JSONL under the user's settings directory. Transcripts can contain prompts, tool output and file contents. Pass `--no-session` to skip saving. Headless `ask` does not record sessions.

- Use `-c` or `--continue` to load the last conversation for this directory and server.
- `/session` shows the current saved ID. `/resume` loads the latest conversation and `/resume ID` selects a saved one. The next completed turn starts a new file, leaving the original intact.
- `/clear` starts a fresh conversation. Saved files remain on disk. Sessions are limited to 8 MiB.

## Isolate commands

On a dedicated local NTFS checkout, place the executable and launcher **outside** the checkout. Run the launcher from PowerShell with the full executable path.

```powershell
& .\tools\windows\sandbox.ps1 -Agent $agent -Project C:\work\isolated
```

The launcher creates a fresh AppContainer profile without network capabilities and grants it access to the checkout. It rejects linked paths. `bash`, background `job` commands and the optional `then` command after an edit or write must launch with that profile or fail. The agent itself, including direct file tools and network requests, runs as your account. MCP is disabled in this mode. Keep secrets and unrelated data out of this checkout. The launcher removes its grant and profile on normal exit. Forcibly terminating PowerShell can leave both behind.

## Tools

| Tools | Behavior |
| --- | --- |
| `read`, `write`, `edit` | Project-relative UTF-8 text files up to 1 MiB. Supports outlines, line ranges, multiple replacements and staged writes. |
| `list`, `glob`, `grep` | Directory listing, file patterns and regular expressions. File access rejects traversal and reparse points. |
| `bash`, `job` | The model-facing shell tool uses `cmd.exe /d /s /c`. Jobs belong to this session. Windows Job Objects clean up process trees. |
| `fetch`, `search_web` | Fetch HTTPS or local HTTP as text. Search requires AI Gateway. |
| `skill`, `remember` | Read skills and save approved notes in the user's settings directory. |
| `ask_user`, `task` | Type answers interactively. Delegated tasks get fresh contexts, send up to eight model requests together and apply tool calls in task order. Tasks are read-only unless explicitly granted write access. |
| `mcp` | Pass `--mcp "command"` to enable one trusted local stdio server. Each invocation initializes it and lists or calls tools. |

## Ask about code

```powershell
& $agent ask --file .\src\main.rs "Suggest a patch that handles empty input"
git diff | & $agent ask "Review these changes for regressions" -
"Explain how a ring buffer works" | & $agent ask
```

By default, `ask` sends one request with the prompt and attachments. Each file or pipe accepts up to 128 KiB of UTF-8 without NULs. A trailing `-` reads stdin alongside a prompt. Use `--` before prompts beginning with flags. Only `ask --mode full` enables tools in scripts. Interactive questions and saving memory require the terminal.

Answers stream to stdout, diagnostics to stderr. Check `$LASTEXITCODE` before using partial output. Asynchronous WinHTTP connects directly to the gateway over HTTPS or `http://127.0.0.1:PORT/v1`. Local requests and fetched pages omit the gateway credential. Redirects are disabled. Responses are limited to 8 MiB including framing. If WinHTTP fails to release outstanding buffers within five seconds of closing a request, the agent restores console modes and exits with code 1.

## Verification and limits

The [Native previews workflow](../../.github/workflows/ports.yml) runs the terminal on x64 and ARM64 Windows. It discards one warmup, measures eleven launches to the first prompt and records the process working set after two seconds. The [streaming and command benchmark](benchmark.py) requires PowerShell 7 and a writable directory on local NTFS. It measures how long a chunk takes to reach stdout while the server holds the next chunk. It then times isolated commands in a temporary checkout and checks that writing to the parent directory fails.

```powershell
python tools/benchmark.py $agent
python tools/windows/benchmark.py $agent
```

The x64 tools were also exercised under Wine with local Qwen models. A separate build routed a public `search_web` query through a host relay to AI Gateway. This kept the credential outside Wine. Some chunked HTTP responses buffered until completion under Wine.

The terminal renders Markdown with syntax highlighting. This preview excludes image and PDF input, HTTP MCP, ACP and Fleet.
