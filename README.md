<p align="center">
  <a href="https://typ0.sh"><img src=".github/assets/og.png" alt="typ0: a tiny coding agent written in Blood" width="100%"></a>
</p>

typ0 is a coding agent for your terminal. It reads your project, edits files, runs commands and checks its work, in one file of under 300 KB. It is written in [Blood](https://blood-lang.org), with a little C where it talks to the system.

## Install

```sh
curl -fsSL https://typ0.sh/install.sh | sh
```

For macOS 15 or later (Apple silicon) and Linux (x86_64 and arm64, with glibc and libcurl). `typ0 upgrade` brings the next release. Or [try it in your browser](https://typ0.sh) first.

## Use

```sh
cd your-project
typ0       # start
typ0 -c    # or pick up where you left off
```

The first start asks for a key of the [Vercel AI Gateway](https://vercel.com/ai-gateway). Models on your own machine need none: `typ0 -m ollama/qwen3-coder`. Then say what you want done. `@` adds a file, `!` runs a command, `/` lists the rest, and `ctrl+d` leaves.

From the shell:

```sh
git diff | typ0 ask "what could break here?"
typ0 commit                                             # writes the message for what is staged
typ0 pr                                                 # writes the pull request, creates it after a yes
ls src/*.py | typ0 each "add type hints to {}"          # one agent per line
typ0 race -n 3 --check "npm test" "fix the login bug"   # the first try that passes wins
typ0 doctor                                             # says what is wrong, and how to fix it
```

## What it does

- **Works on code**: searches, reads and edits files, looks at pictures and PDFs, and shows each diff.
- **Takes it back**: `/undo` restores what a turn changed, in a git repository also what its commands changed.
- **Fences commands in**: on macOS and Linux 6.2 or later, a command can write only to your project, temporary folders and build caches, and cannot read places like `~/.ssh`, unless you say yes. It can still use the network. `/sandbox` changes this.
- **Asks when it matters**: `auto` asks before risky steps, `--mode ask` before every edit and most commands, `--mode full` never.
- **Fits your setup**: `AGENTS.md`, [skills](https://agentskills.io), MCP servers, and editors that speak the [Agent Client Protocol](https://agentclientprotocol.com).

typ0 is young. Use it in a project under version control, and look over what it changes.

## How fast, how small

<p align="center">
  <a href=".github/assets/typ0.mp4"><img src=".github/assets/typ0.gif" alt="typ0 0.0.2 next to fx in the benchmarks, then rewriting a small app" width="100%"></a>
</p>

The video shows typ0 0.0.2. These are the medians of 0.1.0 against [fx](https://github.com/vercel-labs/fx) 0.0.21, on an Apple M3 Pro ([full results](https://typ0.sh/bench.txt)):

| | typ0 0.1.0 | fx |
| --- | ---: | ---: |
| File on disk | **296 KB** | 7.9 MB |
| First frame | **3.6 ms** | 5.7 ms |
| Each streamed word on screen | **0.6 ms** | 15.4 ms |
| Memory at rest | **2.0 MB** | 9.1 MB |

macOS gave both its fast cores in this run. On the slow ones, the first frame of both takes three to four times as long.

How: one loop that waits, handles and draws only what changed. A network library that loads at your first key press. And a compression of its own, so that most code stays packed until it runs.

## Build it

You need [Blood](https://blood-lang.org) 0.0.20 and LLVM 23. `tools/ci/setup.sh` shows what Linux needs on top.

```sh
git clone https://github.com/galfrevn/typ0 && cd typ0
tools/build.sh      # writes build/typ0
```

`src/` holds the agent, one file per topic. `csrc/` is the C side, `tools/` builds and packs the file. Found a bug? [Open an issue](https://github.com/galfrevn/typ0/issues).

## License

[Apache-2.0](LICENSE). [What comes from others](THIRD_PARTY.md).
