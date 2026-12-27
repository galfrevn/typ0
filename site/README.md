# The landing page

    bun install
    bun run dev      # builds dist/ and serves it on http://127.0.0.1:4173

A push to `main` publishes it on https://typ0.sh: Vercel runs the same build.

- `src/blood/`: components, type and sounds from the page of [Blood](https://github.com/anomalyco/blood/tree/HEAD/site) (MIT, `src/blood/LICENSE`),
  without its song and its kawaii mode. The fonts are under the OFL (`public/fonts/*-OFL.txt`).
- `public/agents/` contains the [fx mark](https://github.com/vercel-labs/fx/blob/main/src/core/auth/callback_logo_shapes.txt) cropped for display and the Pi, OpenCode, Codex and Claude Code icons from [Lobe Icons](https://github.com/lobehub/lobe-icons). Their licenses are in `public/licenses/`.
- `src/term/`: the browser's side of `src/sys.blood`, the sample project and a small shell. Models are real and need a gateway key.
- `wasm/`: `adapt.ts` changes a copy of `../src` for the page: files are in memory (`web.blood`), and what a page cannot do says so and is left out.
  It stops when the text or the function it changes is not there any more. `check.ts` stops when `src/term/host.ts` lacks a function.
- `public/typ0.wasm`: the program itself. Rebuild it with `wasm/build.sh` after changing `../src`.
- `bench/`: measurements, versions and the [benchmark procedure](#benchmarks).
- [Will it run?](ports.html) is served at `/ports/`. Its searchable table uses [reference builds and device reports](public/ports.js). Update the byte counts from measured binaries and keep cross-builds, emulation and hardware results labeled separately.
- [Installation instructions](public/install.md) are served at `/install.md`. The site build copies the [shell installer](../tools/install.sh) to `/install.sh` and renders the [PowerShell installer](../tools/install.ps1) at `/install.ps1` using the product name from `../src/main.blood`. Each installer checks the matching executable against the latest release's `SHA256SUMS`. Deploying the site does not publish release assets.

## Benchmarks

The [six-agent comparison](bench/compare.json) measures a first visit on macOS with warm executable caches. Each CLI gets an empty home, working directory and temporary directory on every launch. No prompts, API keys or saved sessions are supplied. Network access is available during startup. The tools can perform their own startup checks.

| Metric | Measurement |
| --- | --- |
| On disk | Native executable length in bytes. Excludes launchers, shared libraries, helpers and external assets. KB and MB are decimal. |
| First screen | Wall time from spawning the process until recognizable interface text reaches a 120 × 35 pseudo-terminal. Setup and login screens count. This measures neither time to an editable prompt nor model speed. |
| Memory | Main process RSS from `ps` two seconds after that text arrives. Excludes children, including OpenCode's private server. |

The [runner](bench/compare.py) answers terminal probes and strips ANSI escapes and whitespace. It looks for `/help` in the project and fx, `escape interrupt` in Pi, `Ask anything` in OpenCode and the respective welcome messages in Codex and Claude Code. A missing marker or early exit fails the run. The first round warms each binary. The next 11 rounds run serially in shuffled order with seed 42. The page shows medians and divides each value by the project's value before rounding.

To repeat on Apple silicon, use Python 3.11+ and the native arm64 binaries listed in the JSON. Pass paths in the order below. Use the [standalone Pi release](https://github.com/earendil-works/pi/releases/tag/v1.12.0) and the Codex executable inside the platform package. The runner uses OpenCode's `--standalone` flag to start a private server. It also picks up `rg` and `fd` from PATH when available.

```sh
# From site/
python3 bench/compare.py "$AGENT_BIN" "$FX_BIN" "$PI_BIN" "$OPENCODE_BIN" "$CODEX_BIN" "$CLAUDE_BIN" > /tmp/compare.json
```

Check versions, SHA-256 digests and samples before replacing `bench/compare.json`. Run `bun run build` to regenerate `src/data.json`, then update the root README table from the same run.

The [earlier fx run](bench/results.md) uses version 0.2.0 and a different setup. Its stream, shell, request and long-session numbers apply only to those two builds.

The [native preview benchmark](../tools/benchmark.py) runs separately on Windows or Android. It measures time to a model marker in the Windows console or `/help` in a Termux pseudo-terminal, then reads the main process's working set or `VmRSS` two seconds later. Keep these results separate from the macOS comparison above.

## Add a device

Use **+ Add device** on the [catalog](https://typ0.sh/ports/) to suggest hardware. If you tried a device, open its row and use **Report a result**. The form opens in GitHub with the model in the title. Include the OS, CPU, release or commit, command and output. Remove tokens, private paths and identifying information.

A maintainer reviews the report before publishing it. Add new models to `additions` in [ports.js](public/ports.js) with the target ID, device type, hardware reference URL and model names. Use an existing build only when its OS and architecture match. A machine that needs a new OS or CPU port belongs in an issue until a build exists.

- The default status is **Untested**. It describes a configuration to try. Some devices require an alternative OS already installed.
- For a documented hardware run, add the exact device name to `reports` with a status of `Tested` or `Failed` and an evidence URL. Keep CI, container and emulation results under Builds. SSH clients stay **Remote**.
- Verify the model by searching the catalog. The row has a shareable URL. Check it in a fresh tab and confirm the source and instructions match the device.

[import-devices.ts](import-devices.ts) extracts model names and hardware identifiers from local checkouts of the [LineageOS wiki](https://github.com/LineageOS/lineage_wiki/tree/main/_data/devices) and [Armbian build configurations](https://github.com/armbian/build/tree/main/config/boards). The generated [device list](public/devices.js) records both source revisions. The importer selects ARM64 Android entries with LineageOS 16 or later, and an allowlist of 64-bit Linux board families. A match does not establish compatibility with stock firmware. To refresh the catalog, run the following from this directory and review the diff.

```sh
bun import-devices.ts /path/to/lineage_wiki /path/to/armbian-build
bun run build
```

The site build uses the checked-in list. Only the catalog page downloads it.
