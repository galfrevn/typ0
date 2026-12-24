<p align="center">
  <a href="https://typ0.sh"><img src=".github/assets/og.png" alt="typ0: a tiny coding agent written in Blood" width="100%"></a>
</p>

typ0 is a coding agent for your terminal. It reads your project, edits files, runs commands and checks its work, and it all fits in one 214 KB file. It is written in [Blood](https://blood-lang.org), with a little C where it talks to the system.

<p align="center">
  <a href=".github/assets/typ0.mp4"><img src=".github/assets/typ0.gif" alt="typ0 next to fx in the benchmarks, then rewriting a small app" width="100%"></a>
</p>

> [!NOTE]
> typ0 is young. Use it in a project under version control, and look over what it changes.

## Install

```sh
curl -fsSL https://typ0.sh/install.sh | sh
```

It runs on macOS (Apple silicon) and Linux (x86_64 and arm64, with glibc and libcurl). You can also [try it in your browser](https://typ0.sh) first.

## Start

typ0 defaults to [Vercel AI Gateway](https://vercel.com/ai-gateway). You can also connect directly to OpenAI, Anthropic, Google Gemini, OpenRouter, Groq, DeepSeek, Mistral, Together, xAI, or a custom OpenAI-compatible endpoint. ChatGPT subscription access uses a separate Codex sign-in.

```sh
cd your-project
typ0       # start
typ0 -c    # or pick up where you left off
```

Type `/login` (or `/connect`) to choose a provider, select an authentication method, and connect. API keys use masked entry; ChatGPT sign-in stays inside the TUI. Choose a model, then say what you want done. `@` adds a file, `!` runs a command, `/` lists the rest, and `ctrl+d` leaves. In scripts, use `ask`:

```sh
typ0 ask "why does the build fail?"
typ0 ask --json "summarize the open TODOs"
```

Run `typ0 login` for the same provider/method wizard in your terminal, or use `typ0 login openai --method key` and `typ0 login openai --method oauth` as shortcuts. Successful login saves the default provider; start `typ0` to chat. Environment keys and `/provider <name>` also remain available. See [PROVIDERS.md](PROVIDERS.md) for connection checks, overrides, and authentication details.

See [providers and authentication](PROVIDERS.md) for key variables, custom endpoints, credential storage, and verification commands.

## What it does

- **Works on code**: searches, reads and edits files, shows each diff, and undoes a change with `/undo`.
- **Asks when it matters**: `auto` runs routine work and asks before risky steps. `--mode ask` asks before every edit and most commands, `--mode full` turns the checks off.
- **Splits big jobs**: subagents work in parallel, and long commands keep running in the background.
- **Fits your setup**: it follows your `AGENTS.md`, loads [skills](https://agentskills.io) from `.agents/skills`, and starts the MCP servers in `.mcp.json`.

## How fast, how small

Medians against [fx](https://github.com/vercel-labs/fx) 0.0.21, on an Apple M3 Pro ([full results](https://typ0.sh/bench.txt)):

| | typ0 0.0.2 | fx |
| --- | ---: | ---: |
| File on disk | **214 KB** | 7.9 MB |
| First frame | **3.3 ms** | 5.7 ms |
| Each streamed word on screen | **0.8 ms** | 15.2 ms |
| Memory at rest | **1.9 MB** | 9.4 MB |

Three ideas do most of the work:

1. **One loop.** The program waits for a key, the model or a command, handles it, and draws only what changed.
2. **Nothing before its time.** The network library loads at your first key press, not at the start.
3. **Its own compression.** The file unpacks itself in memory, and on macOS most code unpacks only when it first runs.

## Build it

You need [Blood](https://blood-lang.org) 0.0.20 and LLVM 21 or later.

```sh
git clone https://github.com/galfrevn/typ0 && cd typ0
tools/build.sh      # writes build/typ0
```

`src/` holds the agent, one file per topic. `csrc/` is the C side: terminal, network and processes. `tools/` builds and packs the file. Found a bug? [Open an issue](https://github.com/galfrevn/typ0/issues).

## License

[Apache-2.0](LICENSE)
