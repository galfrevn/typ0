<p align="center">
  <a href="https://typ0.sh"><img src=".github/assets/og.png" alt="typ0: a tiny coding agent written in Blood" width="100%"></a>
</p>

typ0 is a coding agent for your terminal. It reads your project, edits files, runs commands and checks its work, in one file of under 350 KB. It is written in [Blood](https://blood-lang.org), with a little C where it talks to the system.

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

The first start shows whose models you can use: the [Vercel AI Gateway](https://vercel.com/ai-gateway), OpenAI, Anthropic, Google, xAI, DeepSeek, Mistral, OpenRouter, Groq, Ollama or LM Studio on your own machine, or any other server that speaks OpenAI's API. `/connect` brings that list back, and one line does the same: `typ0 login openai KEY`, or `typ0 login --url https://llm.example.com/v1 --name work KEY`. With a ChatGPT subscription you need no key: `typ0 login chatgpt` signs you in with your browser, and requests count against your plan.

Then say what you want done. `@` adds a file, `!` runs a command, `/` lists the rest, and `ctrl+d` leaves.

From the shell:

```sh
git diff | typ0 ask "what could break here?"

# writes the message for what is staged; writes the pull request of the branch
typ0 commit
typ0 pr

# one agent per line
ls src/*.py | typ0 each "add type hints to {}"

# several tries, the first that passes wins
typ0 race -n 3 --check "npm test" "fix the login bug"

# says what is wrong, and how to fix it
typ0 doctor

# the agent in a browser, on 127.0.0.1:4096; --host listens everywhere and prints a token
typ0 serve --web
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

The video shows typ0 0.0.2. These are the medians of 0.2.0 against [fx](https://github.com/vercel-labs/fx) 0.0.21, on an Apple M3 Pro ([full results](https://typ0.sh/bench.txt)):

| | typ0 0.2.0 | fx |
| --- | ---: | ---: |
| File on disk | **299 KB** | 7.9 MB |
| First frame | **4.8 ms** | 7.8 ms |
| Each streamed word on screen | **0.9 ms** | 14.5 ms |
| Memory at rest | **2.0 MB** | 9.6 MB |
| Memory at the peak of a long session | **3.1 MB** | 15.1 MB |

The Mac was in everyday use during this run, which slows both. The long session talks to a local server without encryption; with it, typ0 needs about 1 MB more. On Linux typ0 needs more there, as it still uses the system's libcurl.

How: one loop that waits, handles and draws only what changed. A network client of our own on macOS, and on Linux a library that loads at your first key press. And a compression of its own, so that most code stays packed until it runs.

## Build it

You need [Blood](https://blood-lang.org) 0.0.20 and LLVM 23. `tools/ci/setup.sh` shows what Linux needs on top.

```sh
git clone https://github.com/galfrevn/typ0 && cd typ0
tools/build.sh      # writes build/typ0
```

`src/` holds the agent, one file per topic. `csrc/` is the C side, `tools/` builds and packs the file. Found a bug? [Open an issue](https://github.com/galfrevn/typ0/issues).

## License

[Apache-2.0](LICENSE). [What comes from others](THIRD_PARTY.md).
