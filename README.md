# [![typ0](.github/assets/banner.webp)](https://typ0.sh)

<p align="center">
  <b>An open-source terminal coding agent under <a href=".github/workflows/build.yml">300 KiB</a>.</b><br>
  Try several fixes in parallel and review the first patch that passes your tests.
</p>

<p align="center">
  <a href="LICENSE"><img alt="Apache 2.0 license" src="https://shieldcn.dev/badge/license-Apache_2.0.svg?size=xs&amp;variant=secondary"></a>
  <a href="#install"><img alt="Linux and macOS" src="https://shieldcn.dev/badge/platform-Linux_%26_macOS.svg?size=xs&amp;variant=secondary"></a>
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

The [shell installer](tools/install.sh) verifies the release checksum and installs into `~/.local/bin`. Put that directory on your `PATH`. The standard builds support Apple silicon with macOS 15 or later and Linux x86_64 or ARM64 with glibc and libcurl. Run `typ0 upgrade` to update.

On this branch, the built-in updater pins one release, checks the installer against the SHA-256 digest in its GitHub release metadata, then stages the executable and checks its version before replacement. A missing digest stops the update. Both downloads rely on GitHub. See [release verification and recovery](CONTRIBUTING.md#release-verification-and-recovery) for independent checks.

**Native previews.** Build [Alpine Linux](tools/README.md#alpine-linux), [Android ARM64 in Termux](tools/android/) or [Windows x64 and ARM64](tools/windows/) from source until the latest release lists your target in `SHA256SUMS`. Once published, use the shell installer above on Alpine and Termux. On Windows, run the [PowerShell installer](tools/install.ps1) from a checkout with `.\tools\install.ps1` or download `install.ps1` from the same release.

The Windows preview includes the interactive terminal and `ask`. It uses AI Gateway or a local streaming endpoint. Commands run as your account by default. Review the [Windows isolation options](tools/windows/) before enabling tools. Android requires Termux and has no command sandbox.

## Quick start

These examples use the standard macOS and Linux builds. See the [platform guide](tools/README.md#native-previews) for preview capabilities and installation.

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

**Check the effective policy with `/sandbox`.** When the default sandbox is unavailable, model commands require approval to run as your account. Offline commands and unattended checks that require an unavailable sandbox stop. Offline limits commands. Inference still uses the configured provider. Full access disables the command sandbox. Project MCP servers require trust separately. The diagnostic reads a fresh configuration and skips those servers. Use regular UTF-8 files up to 2,000,000 bytes for MCP configuration. Symlinks are skipped.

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

### Script behavior on this branch

- `ask -c --no-save` and `ask --resume ID --no-save` read the saved conversation and use a separate temporary session. The saved undo history stays intact. Edits to the working directory still take effect. A warning about unsaved undo history means recovery may only work until you quit.
- `ask` and `each` reject standard input above 64 MiB. The Unix agent stops a model response above 32 MiB, an event or tool argument above 8 MiB, or more than 256 calls in one response. ACP accepts up to 32 MiB per line and resumes at the next line after an oversized message.
- Check the exit status as well as JSON. A closed output stream can fail after a tool has already changed files. Progress and warnings use standard error. With `race --json`, a row describes one candidate. Use the process status and the application message on standard error to determine the final outcome.
- `cost_status` distinguishes `reported` (including zero), `unknown`, `partial` and, for replay, `not_requested`. Numeric fields retain the sum of reported costs. A time limit, interrupted response or missing provider price can leave usage uncounted. Set billing limits with the provider.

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

The base tree identifies the indexed files. Ignored files, caches and the check’s network access can affect the outcome. A timeout or cost stop during a comparison returns a nonzero status and leaves any winning patch for review. Applying requires a readable backup of each target. If application fails, inspect the working tree and the reported patch path. Earlier contents of changed files go into a private `.patch.before` directory beside the patch when possible. Later edits stay in place.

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

[Choose a smaller build or extend the agent](tools/README.md). Build just the commands you use, connect to a remote workspace, install a local extension or embed the terminal in a browser.

| Where | How |
| --- | --- |
| Scripts and CI | Read `final_output` from `ask --json` or follow events with `ask --json-stream`. Limit a run with `--max-cost`, `--max-steps` or `--max-time`. |
| Editors | Start the `acp` subcommand over stdio from an [Agent Client Protocol](https://agentclientprotocol.com) client. |
| Project instructions | Put rules in `AGENTS.md` and [skills](https://agentskills.io) in `.agents/skills/`. |
| External tools | Connect MCP servers over stdio or HTTP using `.mcp.json`. |
| Cloudflare | Use [Workers AI locally](tools/worker/#use-workers-ai-from-a-local-checkout) or run the [source build](#build-from-source) in a Linux container on your account. The experimental [Worker](tools/worker/) lets you start, inspect or cancel repairs and retrieve patches over MCP. |

## Benchmarks

**Six terminal coding agents on one Apple M3 Pro.** The 0.2.1 release fits in 300 KB and showed its first screen in 6.5 ms. For comparison, Codex took 95.6 ms and Claude Code took 104.9 ms.

| Agent | Version | Executable | First screen | RSS after 2 s |
| --- | --- | ---: | ---: | ---: |
| **typ0** | **0.2.1** | **299.8 KB** | **6.5 ms** | **2.36 MB** |
| fx | 0.0.21 | 7.91 MB | 12.9 ms | 26.1 MB |
| Pi | 1.12.0 | 103.9 MB | 310.7 ms | 117.3 MB |
| OpenCode | 2.4.5 | 235.8 MB | 1489.7 ms | 241.5 MB |
| Codex | 0.174.0 | 279.1 MB | 95.6 ms | 80.1 MB |
| Claude Code | 2.1.358 | 339.7 MB | 104.9 ms | 113.5 MB |

Time and memory are medians of 11 launches per agent on macOS with fresh profiles. Setup and sign-in screens count. We measured the native executable and main process only, excluding extra files and child processes such as OpenCode’s server. No prompts were sent.

[Explore the charts](https://typ0.sh/#bench) · [Reproduce the comparison](site/README.md#benchmarks) · [Raw samples and binary hashes](site/bench/compare.json)

<details>
<summary>Earlier fx comparison and demo</summary>

The [0.2.0 run against fx](site/bench/results.md) also measured streaming with a local server. Median delay from receiving a word to displaying it was **0.9 ms** versus **14.5 ms** for fx. Peak RSS over one 150-step session was **2.94 MiB** versus **14.41 MiB**. The demo below shows version 0.0.2.

<p align="center">
  <a href=".github/assets/typ0.mp4"><img src=".github/assets/typ0.gif" alt="typ0 0.0.2 next to fx in the benchmarks, then rewriting a small app" width="100%"></a>
</p>

</details>

## Build from source

You'll need [Blood](https://blood-lang.org) 0.0.20 and LLVM 23. See [the Linux setup script](tools/ci/setup.sh) for system dependencies.

```sh
git clone https://github.com/galfrevn/typ0 && cd typ0
blood check
tools/build.sh
./build/typ0 --help
```

Use the executable in `build/` to try your changes. Your shell may still find an older release on `PATH`.

## Contribute

A good first contribution is a small reproduction of a terminal glitch. Include your OS, terminal, window size and the shortest sequence of keystrokes that triggers it. [Open an issue](https://github.com/galfrevn/typ0/issues) or send a pull request. We're especially interested in Linux testing, Markdown rendering and ways to reduce startup time or binary size.

The [contributing guide](CONTRIBUTING.md) has first tasks, local checks that work without a model key, and tips for reporting results.

The agent lives in [src/](src/). The [C code](csrc/) handles system calls and networking. The [packer](tools/pack/) compresses the executable and, on macOS, unpacks code as it runs.

## Sponsor

We welcome individual and company sponsors. Sponsorship helps cover model calls for evaluations and testing across platforms. [Email the maintainer](mailto:work@galfrevn.com?subject=Project%20sponsorship) to discuss supporting the project.

## License

[Apache 2.0](LICENSE) · [Third-party notices](THIRD_PARTY.md)
