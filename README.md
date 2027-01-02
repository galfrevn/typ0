# [![typ0](.github/assets/banner.webp)](https://typ0.sh)

<p align="center">
  <b>A lightweight, open-source coding agent for your terminal.</b><br>
  Explore your code, try fixes in parallel and review the changes before you commit.
</p>

<p align="center">
  <a href="LICENSE"><img alt="Apache 2.0 license" src="https://shieldcn.dev/badge/license-Apache_2.0.svg?size=xs&amp;variant=secondary"></a>
  <a href="#install"><img alt="Linux and macOS" src="https://shieldcn.dev/badge/platform-Linux_%26_macOS.svg?size=xs&amp;variant=secondary"></a>
  <a href="https://blood-lang.org"><img alt="Written in Blood" src="https://shieldcn.dev/badge/written_in-Blood.svg?size=xs&amp;variant=secondary"></a>
  <a href="https://blood.so/project/galfrevn--typ0/?utm_source=github&amp;utm_medium=badge"><img alt="Listed on blood.so" src="https://blood.so/badges/galfrevn--typ0.svg"></a>
  <a href="https://bloodpkg.org/pkg/galfrevn/typ0/"><img alt="BloodPkg" src="https://bloodpkg.org/badge/galfrevn/typ0.svg"></a>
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

[Latest release · v0.2.11](https://github.com/galfrevn/typ0/releases/tag/v0.2.11) · [Changelog](CHANGELOG.md)

```sh
curl -fsSL https://typ0.sh/install.sh | sh
```

On macOS and Linux, the [installer](tools/install.sh) verifies the download and installs to `~/.local/bin`. Make sure that directory is on your `PATH`. Run `typ0 upgrade` to update.

See [system requirements](site/public/install.md#check-the-target) or try a preview build for [Alpine Linux](tools/README.md#alpine-linux), [Android](tools/android/) or [Windows](tools/windows/).

## Quick start

```sh
cd your-project
typ0
```

If prompted on first launch, choose a model provider. Try asking **“How do I run the tests for this project?”**

Use `@` to add a file, `!` to run a command and `/help` to explore. Press `Ctrl+D` to exit and run `typ0 -c` to pick up where you left off.

### Connect a model

With a key such as `OPENAI_API_KEY` in the environment, or with Ollama or LM Studio running, it starts without a question; the guide has [the order](GUIDE.md#connect-a-model).

Use `/connect` to switch providers or run a local model with Ollama or LM Studio. With a ChatGPT subscription, run `typ0 login chatgpt` to sign in through your browser.

## Features

![The 0.3 MB executable fits on a floppy disk.](.github/assets/features.webp)

- **Explore a codebase.** Search files, trace how a feature works or ask a subagent to investigate a question.
- **Compare fixes.** Give `race` a failing test. Agents work in separate copies of your project so you can review the first patch that passes.
- **Review with fresh eyes.** `/review` has agents look for bugs in your changes and others refute them. You see what holds up.
- **Hold it to your tests.** Set `/check npm test`. After each turn with changes the command runs, and the agent repairs what fails, up to three times.
- **Keep working while it runs.** Slow commands go on in the background, and the agent picks up again when they end.
- **See type errors at once.** An installed language server checks each file that the agent changes.
- **Take it back.** Look through edits with `/diff`. `Esc Esc` undoes your last message with its file changes, and `/redo` restores them.
- **Control access.** Choose when to approve edits and commands, and set [rules](GUIDE.md#rules) such as `/rules deny git push` and [hooks](GUIDE.md#hooks). Use `/sandbox` to check file and network access on your system.
- **Keep an eye on costs.** `/cost 5` stops and asks at five dollars. `/context` shows what fills the window.

The [guide](GUIDE.md) explains these and more, such as `/loop` and subagents in the background.

The agent is experimental. Use version control and review changes before committing. On [Windows and Android](tools/README.md#installation), commands run without a sandbox by default.

## From the shell

```sh
# Review an unstaged diff
git diff | typ0 ask "What might break here?"

# Fix it until the tests pass
typ0 ask --check "npm test" "Fix the failing tests"

# Run one agent per file
git ls-files '*.py' | typ0 each "Add type hints to {}"

# Look for bugs in this branch; exit code 7 when there is something important
typ0 review

# Review the first patch that passes the check
typ0 race -n 3 --check "npm test" "fix the login bug"
```

Use `typ0 commit` to generate a commit message and commit staged changes. Run `typ0 pr` to open or update a GitHub pull request.

## Integrations

- **Editors and automation.** Connect an [ACP](https://agentclientprotocol.com) client, [write a script](tools/sdk/) or run the agent in [GitHub Actions](tools/setup/).
- **Project instructions.** Add project rules to `AGENTS.md` and [skills](https://agentskills.io) to `.agents/skills/`.
- **Tools.** Connect MCP servers through `.mcp.json` or add [local extensions](tools/extensions/).

In `.mcp.json`, `${API_BASE:-https://api.example.com}/mcp` uses the default when `API_BASE` is unset or empty. Defaults are literal, not expanded again. A required `${VAR}` that is unset or empty, or an invalid HTTP header after expansion, stops only that server from starting. Run `typ0 doctor` to see why.

[Explore more integrations](tools/README.md), including remote workspaces, containers and browser embedding.

## Benchmarks

In our seven-agent comparison with DeepSeek Flash, **typ0 had the highest pass rate, fastest median time and lowest cost per solve**.

[![Compare time, cost and success rate across coding agents](.github/assets/benchmarks.webp)](https://typ0.sh/#bench)

On macOS, typ0 measured **338 KB** on disk, reached its first screen in **5.3 ms** and used **2.5 MB** of idle memory.

[Interactive charts](https://typ0.sh/#bench) · [How we measured](https://typ0.sh/benchmarks/) · [Task results](site/bench/tasks.csv)

## Build from source

You'll need [Blood](https://blood-lang.org) 0.0.30 and LLVM 23. On Apple Silicon, use Apple Clang 17 or newer. See [the Linux setup script](tools/ci/setup.sh) for system dependencies.

```sh
git clone https://github.com/galfrevn/typ0 && cd typ0
blood check
tools/build.sh
./build/typ0 --help
```

## Contribute

[Report a bug](https://github.com/galfrevn/typ0/issues) or send a pull request. We especially welcome help with Linux testing, terminal rendering and performance. The [contributing guide](CONTRIBUTING.md) lists good first tasks and local checks you can run without a model key.

## Sponsor

Sponsorship helps cover model calls and testing across platforms. [Email the maintainer](mailto:work@galfrevn.com?subject=Project%20sponsorship) to discuss supporting the project.

## License

[Apache 2.0](LICENSE) · [Third-party notices](THIRD_PARTY.md)
