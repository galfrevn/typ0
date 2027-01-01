# Changelog

## Unreleased

- Upgraded to Blood 0.0.30. The native build now reuses the compiler's string and vector helpers and uses smaller byte buffers. The browser terminal downloads about 20% less WebAssembly with gzip.

## v0.2.11

### Coding tasks

- The instructions now ask the model to preserve field names, types and units, verify interfaces with small examples and run project tests last. Shorter reminders focus follow-up calls on remaining gaps.
- Long, eligible one-shot runs keep at least four recent tool rounds intact. They condense earlier results less often so repeated calls can reuse more of the same prefix.
- In our three-pass DeepSeek comparison, the release candidate solved 76/78 attempts, up from 75/78 for v0.2.10. Median time fell from 16.96 s to 15.44 s. Cost per solve increased from $0.002322 to $0.002341. Keeping more history can increase token usage on long tasks.

### Website

- Compare seven agents, including Codex and Claude Code, on the same model. The [interactive charts](https://www.typ0.sh/#bench) show time, cost and verified solves at different deadlines. [Method and controls](site/README.md#coding-tasks)
- Holding the computer power button on mobile no longer selects the surrounding headline.

## v0.2.10

### Faster coding workflows

- **Send less context.** Eligible one-shot `ask --mode full` runs start with file and shell tools. The model can load secondary tools with `more_tools`. Shorter descriptions and compact edit results keep repeated requests smaller. Edits return diagnostics without sending the entire diff back to the model.
- **Group related work.** The agent now asks the model to inspect related files together, batch edits and run checks with `then` on the last change. It can reuse a long check that already passed.
- **Keep long runs focused.** For eligible single-turn tasks with a long sequence of file and shell calls, the agent condenses older results in the outgoing request. It retains the initial exploration and at least the three most recent rounds. The saved transcript stays intact.
- **Review gaps.** Final review targets requirements that lack evidence and respects the remaining time and cost budgets. Explicit `--check` commands still run.

### Reliability and distribution

- Reject ambiguous edits before writing partial changes. Deliver fresh background output promptly and route completion to the correct reader.
- Scan JSON strings and shell output in blocks, preserve UTF-8 across buffer boundaries and skip unnecessary history scans.
- Target baseline ARM64 atomics on Linux. The Homebrew tap has been retired. Use the [verified installer](https://typ0.sh/install.md) or the GitHub release assets.

### Benchmarks and documentation

The existing [Benchmarks section](https://typ0.sh/#bench) now opens on coding tasks. Select any agent to see solves, median time and API cost per solve. The other tabs cover native size, startup and memory. The site also has searchable guides and an updated browser demo.

On 26 tasks with DeepSeek V4.1 Flash 1214, [bfb6daa](https://github.com/galfrevn/typ0/commit/bfb6daa534b2dd88b8367db5b3311a541aa86d83) recorded **149/156 solves**, **16.80 s median** and **$0.002519 per solve**. It tied Pikachu for most solves and led the five agents on median time and cost. This local comparison used the code immediately before the version bump. It does not isolate the effect of individual changes.

Eleven attempts lacked full timings on a spectrum-fitting task that nobody solved. Excluding that task keeps the same speed leader and solve tie, while Pi has the lowest cost per solve. [Method](https://github.com/galfrevn/typ0/blob/v0.2.10/site/README.md#coding-tasks) · [All attempts](https://github.com/galfrevn/typ0/blob/v0.2.10/site/bench/tasks.csv) · [Full changes](https://github.com/galfrevn/typ0/compare/v0.2.9...v0.2.10)
