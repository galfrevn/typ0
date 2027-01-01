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

[Latest release · v0.2.10](https://github.com/galfrevn/typ0/releases/tag/v0.2.10) · [Changelog](CHANGELOG.md)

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

[Explore more integrations](tools/README.md), including remote workspaces, containers and browser embedding.

## Benchmarks

### Coding tasks

With DeepSeek V4.1 Flash 1214, **typ0 tied Pikachu for the most solves (95.5%) and had the fastest median time and lowest cost per solve**. We ran each agent six times on 21 local coding exercises and five Terminal-Bench 2.1 environments. This local comparison covers 780 attempts and uses [bfb6daa](https://github.com/galfrevn/typ0/commit/bfb6daa534b2dd88b8367db5b3311a541aa86d83), the agent code immediately before the v0.2.10 version bump.

[![Pareto chart of median task time and API cost per solve for five coding agents](.github/assets/benchmarks.webp)](https://typ0.sh/#bench)

| Agent | Solved | Median time | USD per solve |
| --- | ---: | ---: | ---: |
| **typ0** | **149/156** | **16.80 s** | **$0.002519** |
| Pikachu | **149/156** | 17.58 s | $0.002648 |
| Pi | 148/156 | 19.92 s | $0.002767 |
| OpenCode | 147/156 | 26.49 s | $0.003343 |
| fx | 144/156 | 25.12 s | $0.005255 |

Time and cost include failed attempts. Eleven runs hit the request limit on a spectrum-fitting task that no agent solved. We count them as failures and use a lower bound for their duration. Exclude that task in the chart and **Pi is cheapest** ($0.001743 per solve, versus $0.001818 for typ0). typ0 keeps the fastest median and ties Pikachu at 149/150.

In **Solves**, choose a time limit to compare how many attempts passed by then. At 30 seconds, typ0 had 123 solves, Pikachu had 121 and Pi had 117 out of 156 each.

[Interactive charts](https://typ0.sh/#bench) · [Method and versions](site/README.md#coding-tasks) · [All 780 attempts](site/bench/tasks.csv)

### Native startup

We measured six terminal coding agents on macOS. The v0.2.10 build was the smallest, reached the first screen fastest and used the least resident memory after two seconds.

<details>
<summary>Compare size, startup time and memory use</summary>

| Agent | Version | Executable | First screen | RSS after 2 s |
| --- | --- | ---: | ---: | ---: |
| **typ0** | **0.2.10** | **338.2 KB** | **6.03 ms** | **2.47 MB** |
| fx | 0.0.21 | 7.91 MB | 12.12 ms | 26.4 MB |
| Pi | 1.12.0 | 103.9 MB | 229.19 ms | 117.4 MB |
| OpenCode | 2.4.5 | 235.8 MB | 1375.75 ms | 243.4 MB |
| Codex | 0.174.0 | 279.1 MB | 83.79 ms | 79.8 MB |
| Claude Code | 2.1.358 | 339.7 MB | 85.45 ms | 114.0 MB |

Time and memory are medians of 11 shuffled launches per agent on an Apple M3 Pro with fresh profiles, warm executable caches and no Docker containers running. Setup screens count. Memory covers the main process only. This test sent no prompts.

[Reproduce the comparison](site/README.md#benchmarks) · [Raw data](site/bench/compare.json)

</details>

<details>
<summary>Earlier Terminal-Bench comparison with DeepSeek and Muse</summary>

We recorded 630 attempts by five agents on [21 Terminal-Bench 2.1 tasks](tools/terminal-bench/results/nightly.md), with three passes per model. Build `dab5ae3` ran against Pi 1.12.0, OpenCode 2.7.0, fx 0.0.21 and Pikachu 1.1.2. The same task and pass had to be recorded for all five agents to count in the table.

Across both models, typ0 passed 103 of 126 attempts (81.7%). OpenCode and Pikachu each passed 102. On the 118 attempts with [test reports for all five agents](tools/terminal-bench/results/nightly.md#verification), typ0 and Pikachu tied at 101/118.

| Model | typ0 passes | Most successes | typ0 median | Fastest median | typ0 USD / success | Lowest USD / success |
| --- | ---: | --- | ---: | --- | ---: | --- |
| DeepSeek V4.1 Flash 1214 | 54/63 | typ0 (54/63) | 54.2 s | Pi (53.8 s) | $0.00660 | Pi ($0.00511) |
| Muse Glimmer 1.5 | 49/63 | Pikachu (51/63) | 79.2 s | OpenCode (76.4 s) | $0.06123 | fx ($0.05770) |

OpenRouter routed requests automatically. Medians use pairs timed for all five, including failures. Setup and verification are excluded. Estimated cost per success includes failed attempts on the 61 DeepSeek and 61 Muse pairs with usage recorded for all five agents. Missing verdicts count as failures. [Verifier and web tool sensitivity checks](tools/terminal-bench/results/nightly.md) · [Earlier three-task pilot](tools/terminal-bench/results/models.md) · [Earlier results](tools/terminal-bench/results/)

</details>

## Build from source

You'll need [Blood](https://blood-lang.org) 0.0.26 and LLVM 23. See [the Linux setup script](tools/ci/setup.sh) for system dependencies.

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
