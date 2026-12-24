<p align="center">
  <a href="https://typ0.sh"><img src=".github/assets/og.png" alt="typ0: a tiny coding agent written in Blood" width="100%"></a>
</p>

typ0 is a coding agent for your terminal. It reads your project, edits files, runs commands and checks its work, and it all fits in one file of under 300 KB. It is written in [Blood](https://blood-lang.org), with a little C where it talks to the system.

<p align="center">
  <a href=".github/assets/typ0.mp4"><img src=".github/assets/typ0.gif" alt="typ0 next to fx in the benchmarks, then rewriting a small app" width="100%"></a>
</p>

> [!NOTE]
> typ0 is young. Use it in a project under version control, and look over what it changes.

## Install

```sh
curl -fsSL https://typ0.sh/install.sh | sh
```

It runs on macOS 15 or later (Apple silicon) and Linux (x86_64 and arm64, with glibc and libcurl). You can also [try it in your browser](https://typ0.sh) first. From 0.1.0 on, `typ0 upgrade` brings the newest release; before that, run the line above again.

## Start

typ0 talks to models through the [Vercel AI Gateway](https://vercel.com/ai-gateway), so you need a key from there. Models on your own machine need none: `typ0 -m ollama/qwen3-coder`.

```sh
cd your-project
typ0       # start
typ0 -c    # or pick up where you left off
```

The first time, it asks for your key and checks it; `/login` takes another one later. Then say what you want done. `@` adds a file, `!` runs a command, `/` lists the rest, and `ctrl+d` leaves. In scripts, use `ask`:

```sh
git diff | typ0 ask "what could break here?"
typ0 ask --json --max-cost 0.10 "summarize the open TODOs"
typ0 commit                      # writes the message for what is staged
typ0 pr                          # writes the pull request of this branch, and creates it after a yes
typ0 doctor                      # says what is wrong when something does not work
```

Many small jobs, or one hard one:

```sh
ls src/*.py | typ0 each "add type hints to {}"          # one agent per line
typ0 race -n 3 --check "npm test" "fix the login bug"   # the first try that passes wins
```

## What it does

- **Works on code**: searches, reads and edits files, looks at pictures and PDFs, and shows each diff.
- **Takes it back**: `/undo` restores what a turn changed, and in a git repository also what its commands changed. `/redo` brings it back.
- **Asks when it matters**: `auto` runs routine work and asks before risky steps. `--mode ask` asks before every edit and most commands, `--mode full` turns the checks off.
- **Fences commands in**: on macOS, and on Linux 6.2 or later, the system itself keeps a command to your project, temporary folders and build caches, and away from places like `~/.ssh`. Commands can still use the network. `/sandbox` changes this.
- **Splits big jobs**: subagents work in parallel, and long commands keep running in the background.
- **Fits your setup**: it follows your `AGENTS.md`, loads [skills](https://agentskills.io) from `.agents/skills`, starts the MCP servers in `.mcp.json` once you say yes, and works inside editors that speak the [Agent Client Protocol](https://agentclientprotocol.com) with `typ0 acp`.

## How fast, how small

Medians against [fx](https://github.com/vercel-labs/fx) 0.0.21, on an Apple M3 Pro ([full results](https://typ0.sh/bench.txt)). In this run macOS gave both its fast cores; on the slow ones the first frame of both takes three to four times as long.

| | typ0 0.1.0 | fx |
| --- | ---: | ---: |
| File on disk | **296 KB** | 7.9 MB |
| First frame | **3.6 ms** | 5.7 ms |
| Each streamed word on screen | **0.6 ms** | 15.4 ms |
| Memory at rest | **2.0 MB** | 9.1 MB |

Three ideas do most of the work:

1. **One loop.** The program waits for a key, the model or a command, handles it, and draws only what changed.
2. **Nothing before its time.** The network library loads at your first key press, not at the start.
3. **Its own compression.** The file unpacks itself in memory, and on macOS most code stays packed until it runs or you send your first prompt.

## Build it

You need [Blood](https://blood-lang.org) 0.0.20 and LLVM 23, on Linux also clang and lld of that LLVM and the headers of libcurl. `tools/ci/setup.sh` is how the CI installs them.

```sh
git clone https://github.com/galfrevn/typ0 && cd typ0
tools/build.sh      # writes build/typ0
```

`src/` holds the agent, one file per topic. `csrc/` is the C side: terminal, network and processes. `tools/` builds and packs the file. Found a bug? [Open an issue](https://github.com/galfrevn/typ0/issues).

## License

[Apache-2.0](LICENSE). [What comes from others](THIRD_PARTY.md).
