# [![typ0](.github/assets/banner.webp)](https://typ0.sh)

<p align="center">
  <b>An open-source terminal coding agent under <a href=".github/workflows/build.yml">300 KB</a>.</b><br>
  Try several fixes in parallel and review the first patch that passes your tests.
</p>

<p align="center">
  <a href="LICENSE"><img alt="Apache 2.0 license" src="https://shieldcn.dev/badge/license-Apache_2.0.svg?size=xs&amp;variant=secondary"></a>
  <a href="#install"><img alt="Linux, macOS and Windows (Windows: plain/unpacked build, no sandbox, no installer release yet)" src="https://shieldcn.dev/badge/platform-Linux%2C_macOS_%26_Windows_plain_build.svg?size=xs&amp;variant=secondary"></a>
  <a href="https://blood-lang.org"><img alt="Written in Blood" src="https://shieldcn.dev/badge/written_in-Blood.svg?size=xs&amp;variant=secondary"></a>
</p>

<p align="center">
  <b><a href="https://typ0.sh">Try it in your browser</a></b> ·
  <a href="#install">Install</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#features">Features</a> ·
  <a href="#integrations">Integrations</a> ·
  <a href="#benchmarks">Benchmarks</a>
</p>

<p align="center">
  We're looking for <a href="#contribute">contributors</a> and <a href="#sponsor">sponsors</a>.
</p>

## Install

```sh
curl -fsSL https://typ0.sh/install.sh | sh
```

The [installer](tools/install.sh) puts the latest release in `~/.local/bin`. Make sure that directory is on your `PATH`. Supported platforms are Apple silicon with macOS 15 or later and Linux x86_64 or arm64 with glibc and libcurl. Run `typ0 upgrade` to update. Windows has no release download or installer yet: build it from source instead (see [Windows (plain build)](#windows-plain-build-no-packer-yet)) and optionally install that build with `tools\install.ps1`.

## Quick start

```sh
cd your-project
typ0
```

Choose a provider on first launch. Try asking **“Find where this project handles expired sessions and show me the tests.”**

Use `@` to add a file, `!` to run a command, `/help` to explore and `Ctrl+D` to leave. Run `typ0 -c` to continue later.

### Connect a model

Open `/connect` to switch between [Vercel AI Gateway](https://vercel.com/ai-gateway), OpenAI, Anthropic, Google, xAI, DeepSeek, Mistral, OpenRouter and Groq. For local models, choose Ollama or LM Studio.

With a ChatGPT subscription, `typ0 login chatgpt` signs you in through your browser. For a custom OpenAI Chat Completions endpoint, use `typ0 login --url https://llm.example.com/v1 --name work KEY`.

## Features

- **Compare fixes.** Give `race` a failing test. Each agent works in a separate copy of your project. Use `--smallest` to wait for the smallest passing patch.
- **Explore a codebase.** Search files, inspect images and PDFs, read URLs and delegate tasks to subagents.
- **Review a turn.** Use `/diff` to inspect edits, `/undo` to restore files and `/redo` to bring changes back. In a Git repository, undo also tracks changes made by commands.
- **Choose when to approve actions.** The default `auto` mode asks before risky steps. Use `--mode ask` for every edit and most commands. `--mode full` skips approval prompts.
- **Control command access.** On supported macOS and Linux 6.2+ systems, the default sandbox limits writes to the project, temporary folders and build caches. It also restricts reads of sensitive paths such as `~/.ssh`. Network access is on by default. Use `/sandbox` to change it.

This project is experimental. Work under version control and review changes before committing.

## From the shell

```sh
# Review an unstaged diff
git diff | typ0 ask "What might break here?"

# Run one agent per file
git ls-files '*.py' | typ0 each "Add type hints to {}"

# Review the first patch that passes the check
typ0 race -n 3 --check "npm test" "fix the login bug"
```

Use `typ0 commit` to commit staged changes with a generated message. On a feature branch, `typ0 pr` asks before pushing and creating or updating a GitHub pull request. For setup problems, run `typ0 doctor`.

### Verify and replay a repair

**Requires a [build from this branch](#build-from-source).** The v0.2.1 release predates `--prove` and `--replay`. Start in the source directory after building, then switch to a project with a failing `check.sh`.

```sh
export AGENT_BIN="$PWD/build/typ0"
REPAIR_HELPER="$PWD/tools/repair.sh"
cd /path/to/project
patch=$(mktemp)
"$AGENT_BIN" race --prove -n 2 --check 'sh check.sh' 'fix the parser' > "$patch"
cat "$patch"
```

The check must exit with code 1 twice on the original project and 0 twice after applying the candidate patch. Each run starts from a fresh copy. The verifier rejects edits to common test paths and scripts. Use a focused regression check and review the diff, since an exit code alone cannot tell you why the check failed.

To verify a saved patch without calling a model, run the same check with `--replay`.

```sh
"$AGENT_BIN" race --prove --check 'sh check.sh' --replay "$patch"
```

For recurring failures, use the [repair helper](tools/repair.sh) in place of the two commands above. On the first run it asks a model for a fix and saves the verified patch. On subsequent runs with the same check and prompt, it tries the saved patch first. It writes the patch to standard output for review.

Run the helper from a clean Git root. Choose a private store outside the checkout, one per project.

```sh
export REPAIR_STORE="$HOME/.local/state/repairs/my-parser"
"$REPAIR_HELPER" 'sh check.sh' 'fix the parser' -n 2
```

## Integrations

| Where | How |
| --- | --- |
| Scripts and CI | Read `final_output` from `ask --json` or follow events with `ask --json-stream`. Limit a run with `--max-cost`, `--max-steps` or `--max-time`. |
| Editors | Start the `acp` subcommand over stdio from an [Agent Client Protocol](https://agentclientprotocol.com) client. |
| Project instructions | Put rules in `AGENTS.md` and [skills](https://agentskills.io) in `.agents/skills/`. |
| External tools | Connect MCP servers over stdio or HTTP using `.mcp.json`. |
| Cloudflare | Use [Workers AI locally](tools/worker/#use-workers-ai-from-a-local-checkout) or run the [source build](#build-from-source) in a Linux container on your account. The experimental [Worker](tools/worker/) lets you start, inspect or cancel repairs and retrieve patches over MCP. |

## Benchmarks

<p align="center">
  <a href=".github/assets/typ0.mp4"><img src=".github/assets/typ0.gif" alt="typ0 0.0.2 next to fx in the benchmarks, then rewriting a small app" width="100%"></a>
</p>

The demo shows version 0.0.2. The table compares version 0.2.0 with [fx](https://github.com/vercel-labs/fx) 0.0.21 on an Apple M3 Pro. See the [full results](site/bench/results.md) for sample counts, medians and p95 timings.

| | typ0 0.2.0 | fx |
| --- | ---: | ---: |
| File on disk | **299 KB** | 7.9 MB |
| First frame | **4.8 ms** | 7.8 ms |
| Each streamed word on screen | **0.9 ms** | 14.5 ms |
| Idle memory (RSS) | **1.95 MiB** | 9.11 MiB |
| Peak memory over 150 steps (RSS) | **2.94 MiB** | 14.41 MiB |

The timings are medians. Each memory figure comes from one run. The long session used a local HTTP server. TLS added about 1 MB in the macOS measurements. Linux uses the system's libcurl and can use more memory. The streamed word timings measure the delay between receiving a word and showing it on screen.

## Build from source

You'll need [Blood](https://blood-lang.org) 0.0.20 and LLVM 23. See [the Linux setup script](tools/ci/setup.sh) for system dependencies.

```sh
git clone https://github.com/galfrevn/typ0 && cd typ0
blood check
tools/build.sh
./build/typ0 --help
```

Use the executable in `build/` to try your changes. Your shell may still find an older release on `PATH`.

### Windows (plain build, no packer yet)

`tools/build.sh` and its self-extracting packer are POSIX-only, so on Windows use the PowerShell equivalent, [tools/build.ps1](tools/build.ps1): a plain `blood build --release --opt z --lto full`, the same flags `build.sh` falls back to without LLVM. You'll need Blood 0.0.23, the toolchain pinned in `package.blood`: download the `windows-x86_64` build from the [Blood releases](https://github.com/anomalyco/blood/releases/tag/v0.0.23) and put `blood.exe` on your `PATH` or in `%LOCALAPPDATA%\Programs\Blood\bin\` (or set `$env:BLOOD` to its full path). If Windows execution policy blocks scripts, run the build as `pwsh -ExecutionPolicy Bypass -File tools\build.ps1` — `Bypass` applies only to that process and does not change your system policy.

```powershell
git clone https://github.com/galfrevn/typ0; cd typ0
pwsh -ExecutionPolicy Bypass -File tools\build.ps1
.\build\typ0.exe --version
.\build\typ0.exe models
```

`build.ps1` runs `blood check` first, accepts `-Output` (default `build\typ0.exe`) and prints the version and size. The result is an unpacked `typ0.exe` — about 1.9 MB in testing on this branch, not the packed POSIX binary — and there is no Windows sandbox yet, so work under version control as above. To install that build for your user, run `.\tools\install.ps1`: it copies `build\typ0.exe` to `%LOCALAPPDATA%\Programs\typ0`, adds that folder to the user `PATH` if needed and verifies `--version` (open a new terminal afterwards; re-run it after rebuilding to update). The [windows workflow](.github/workflows/windows.yml) runs weekly (Mondays 06:00 UTC) and on manual dispatch, builds the same way and uploads `typ0-windows-x86_64.exe` as an artifact; it does not publish a release.

## Contribute

A good first contribution is a small reproduction of a terminal glitch. Include your OS, terminal, window size and the shortest sequence of keystrokes that triggers it. [Open an issue](https://github.com/galfrevn/typ0/issues) or send a pull request. We're especially interested in Linux testing, Markdown rendering and ways to reduce startup time or binary size.

Before opening a pull request, read [AGENTS.md](AGENTS.md), [build your changes](#build-from-source) and describe how you verified them. For performance changes, include before and after measurements on the same machine.

The agent lives in [src/](src/). The [C code](csrc/) handles system calls and networking. The [packer](tools/pack/) compresses the executable and, on macOS, unpacks code as it runs.

## Sponsor

We welcome individual and company sponsors. Sponsorship helps cover model calls for evaluations and testing across platforms. [Email the maintainer](mailto:work@galfrevn.com?subject=Project%20sponsorship) to discuss supporting the project.

## License

[Apache 2.0](LICENSE) · [Third-party notices](THIRD_PARTY.md)
