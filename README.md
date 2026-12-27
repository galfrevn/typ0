# [![typ0](.github/assets/banner.webp)](https://typ0.sh)

<p align="center">
  <b>A lightweight, open-source coding agent for your terminal.</b><br>
  Explore your code, try fixes in parallel and review the changes before you commit.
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
  <a href="#benchmarks">Benchmarks</a> ·
  <a href="#contribute">Contribute</a> ·
  <a href="#sponsor">Sponsor</a>
</p>

## Install

```sh
curl -fsSL https://typ0.sh/install.sh | sh
```

On macOS and Linux, the [installer](tools/install.sh) verifies the download and installs to `~/.local/bin`. Make sure that directory is on your `PATH`. Run `typ0 upgrade` to update.

See [system requirements](site/public/install.md#check-the-target) or try a preview build for [Alpine Linux](tools/README.md#alpine-linux), [Android](tools/android/) or [Windows](tools/windows/). The Windows release asset is a small cross-compiled preview; for the full typ0 on Windows, build from source instead (see [Windows (plain build)](#windows-plain-build)).

## Quick start

```sh
cd your-project
typ0
```

Choose a model provider on first launch. Try asking **“How do I run the tests for this project?”**

Use `@` to add a file, `!` to run a command and `/help` to explore. Press `Ctrl+D` to exit and run `typ0 -c` to pick up where you left off.

### Connect a model

Use `/connect` to switch providers or run a local model with Ollama or LM Studio. With a ChatGPT subscription, run `typ0 login chatgpt` to sign in through your browser.

## Features

- **Explore a codebase.** Search files, trace how a feature works or ask a subagent to investigate a question.
- **Compare fixes.** Give `race` a failing test. Agents work in separate copies of your project so you can review the first patch that passes.
- **Review changes.** Inspect edits with `/diff`, revert them with `/undo` or restore them with `/redo`.
- **Control access.** Choose when to approve edits and commands. Use `/sandbox` to check file and network access on your system.

The agent is experimental. Use version control and review changes before committing. On [Windows and Android](tools/README.md#installation), commands run without a sandbox by default.

## From the shell

```sh
# Review an unstaged diff
git diff | typ0 ask "What might break here?"

# Run one agent per file
git ls-files '*.py' | typ0 each "Add type hints to {}"

# Review the first patch that passes the check
typ0 race -n 3 --check "npm test" "fix the login bug"
```

Use `typ0 commit` to generate a commit message and commit staged changes. Run `typ0 pr` to open or update a GitHub pull request.

## Integrations

- **Editors and automation.** Connect an [ACP](https://agentclientprotocol.com) client, [write a script](tools/sdk/) or run the agent in [GitHub Actions](tools/setup/).
- **Project instructions.** Add project rules to `AGENTS.md` and [skills](https://agentskills.io) to `.agents/skills/`.
- **Tools.** Connect MCP servers through `.mcp.json` or add [local extensions](tools/extensions/).

[Explore more integrations](tools/README.md), including remote workspaces, containers and browser embedding.

## Benchmarks

We tested six terminal coding agents on macOS. Our build had the smallest executable and reached the first screen in **6.5 ms**, the fastest in the group.

<details>
<summary>Compare size, startup time and memory use</summary>

| Agent | Version | Executable | First screen | RSS after 2 s |
| --- | --- | ---: | ---: | ---: |
| **typ0** | **0.2.1** | **299.8 KB** | **6.5 ms** | **2.36 MB** |
| fx | 0.0.21 | 7.91 MB | 12.9 ms | 26.1 MB |
| Pi | 1.12.0 | 103.9 MB | 310.7 ms | 117.3 MB |
| OpenCode | 2.4.5 | 235.8 MB | 1489.7 ms | 241.5 MB |
| Codex | 0.174.0 | 279.1 MB | 95.6 ms | 80.1 MB |
| Claude Code | 2.1.358 | 339.7 MB | 104.9 ms | 113.5 MB |

Time and memory are medians of 11 launches with fresh profiles on an Apple M3 Pro running macOS. Measurements cover the native executable and main process only. Setup screens count. No prompts were sent.

</details>

[Explore the charts](https://typ0.sh/#bench) · [Reproduce the comparison](site/README.md#benchmarks) · [Raw data](site/bench/compare.json)

## Build from source

You'll need [Blood](https://blood-lang.org) 0.0.20 and LLVM 23. See [the Linux setup script](tools/ci/setup.sh) for system dependencies.

```sh
git clone https://github.com/galfrevn/typ0 && cd typ0
blood check
tools/build.sh
./build/typ0 --help
```

Use the executable in `build/` to try your changes. Your shell may still find an older release on `PATH`.

### Windows (plain build)

`tools/build.sh` and its self-extracting packer are POSIX-only, so on Windows use the PowerShell equivalent, [tools/build.ps1](tools/build.ps1): a plain `blood build --release --opt z --lto full`, the same flags `build.sh` falls back to without LLVM. You'll need Blood 0.0.23, the toolchain pinned in `package.blood`: download the `windows-x86_64` build from the [Blood releases](https://github.com/anomalyco/blood/releases/tag/v0.0.23) and put `blood.exe` on your `PATH` or in `%LOCALAPPDATA%\Programs\Blood\bin\` (or set `$env:BLOOD` to its full path). If Windows execution policy blocks scripts, run the build as `pwsh -ExecutionPolicy Bypass -File tools\build.ps1` — `Bypass` applies only to that process and does not change your system policy.

```powershell
git clone https://github.com/galfrevn/typ0; cd typ0
pwsh -ExecutionPolicy Bypass -File tools\build.ps1
.\build\typ0.exe --version
.\build\typ0.exe models
```

`build.ps1` runs `blood check` first, accepts `-Output` (default `build\typ0.exe`) and prints the version and size. The result is an unpacked `typ0.exe` — about 1.9 MB in testing on this branch, not the packed POSIX binary — and there is no Windows sandbox yet, so work under version control as above. To install that build for your user, run `.\tools\install-local.ps1`: it copies `build\typ0.exe` to `%LOCALAPPDATA%\Programs\typ0`, adds that folder to the user `PATH` if needed and verifies `--version` (open a new terminal afterwards; re-run it after rebuilding to update). The build defines `TYP0_NATIVE` automatically via `package.blood`, so no extra flags are needed. The [windows workflow](.github/workflows/windows.yml) runs on every pull request and on manual dispatch, builds the same way and uploads `typ0-windows-x86_64.exe` as an artifact; it does not publish a release (releases carry the cross-compiled preview from [tools/windows/](tools/windows/) instead).

## Contribute

[Report a bug](https://github.com/galfrevn/typ0/issues) or send a pull request. We especially welcome help with Linux testing, terminal rendering and performance. The [contributing guide](CONTRIBUTING.md) lists good first tasks and local checks you can run without a model key.

## Sponsor

Sponsorship helps cover model calls and testing across platforms. [Email the maintainer](mailto:work@galfrevn.com?subject=Project%20sponsorship) to discuss supporting the project.

## License

[Apache 2.0](LICENSE) · [Third-party notices](THIRD_PARTY.md)
