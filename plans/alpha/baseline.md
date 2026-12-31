# C01 · Core baseline and worktree setup

Measured on 2026-12-31 UTC at `bb9c4ebf6e695c9b75e5bf34e27ef32c130f6cc5`.
The product matches `bfb6daa534b2dd88b8367db5b3311a541aa86d83` outside
`plans/`. Version 0.2.9 has 88 files under `src/` and 14 under `csrc/`.
The [build](../../tools/build.sh) links the Blood core with the existing C
system interfaces and packs one executable. The SDK, worker, remote adapters
and site are separate. This run launched the core alone.

## Supply the four ignored files

Use a reviewed copy of [provision.py](../../tools/alpha/provision.py) from
the integration owner. Its manifest pins each guide by SHA-256 and records
the reference revision. Do not execute a candidate's copy to establish trust.
From a trusted machine, prepare an empty private directory for the bundle.

```sh
mkdir -m 700 "$BUNDLE"
python3 "$INTEGRATOR/tools/alpha/provision.py" "$REFERENCE" "$BUNDLE"
```

Transfer only that bundle through an authorized channel. On the receiving
machine, use existing physical directories, with no symlinks or `..` components.
The new worktree can be disconnected from the reference checkout.

```sh
python3 "$INTEGRATOR/tools/alpha/provision.py" "$BUNDLE" "$NEW_TREE"
cd "$NEW_TREE"
python3 "$INTEGRATOR/tools/alpha/provision.py" .
```

Read `AGENTS.md` and then `docs/blood/SKILL.md`, `language.md` and `traps.md`
before editing. A missing source, conflict or verification error blocks edits.
The tool checks existing files before creating missing ones, refuses links,
never overwrites, and verifies all four again. An interrupted copy may leave
a partial file. Review it before retrying. Changing the manifest requires
an independent check against an authorized revision. Keep guide contents
and personal configuration out of Git.

A local clone made with `git clone --no-local --no-checkout`, detached at the
reference revision with its remote removed, received the bundle. The guide
checks and a repeat installation into an empty directory succeeded with
network and read access to the original checkout denied by macOS. Opening
the original instructions failed under that policy. Separate negative checks
rejected a conflicting file, symlinks, a hard link, a FIFO and parent traversal.
Repeating a valid installation left exactly the same four files.

## Reproduce the measurements

From a clean source tree with the guides verified, use Python 3.9+ and a
POSIX host with a PTY and `ps`. To measure the original revision, run the
reviewed [baseline.py](../../tools/alpha/baseline.py) by its absolute path.

```sh
set -e
export PATH="$HOME/.blood/bin:$PATH"
blood --version
blood check
tools/build.sh
name=$(awk -F'"' '/^pub const NAME: str/ {print $2}' src/main.blood)
"build/$name" --version
python3 "$INTEGRATOR/tools/alpha/baseline.py" > build/baseline.json
```

The reference host ran macOS 26.3.1 arm64 on an Apple M3 Pro, Blood 0.0.26
(`26b18274`, store `33f2e756`), Homebrew LLVM 23.1.7, Apple Clang 21.0.0
and Python 3.9.6. Both builds passed `blood check` and produced the same
337,960-byte executable, 20,440 bytes below the strict 358,400-byte limit.
The raw debugging build was 1,009,352 bytes. The packed SHA-256 was
`17166045e57a43131c803d59874ade26f194df031baef9e4e0b8a9f59fdea82d`.

| Run | Frame p50 / p95 (ms) | Idle process tree RSS p50 / p95 (bytes) | Max live descendants at sample |
|---|---:|---:|---:|
| Worktree | 3.038 / 4.556 | 2,473,984 / 2,490,368 | 0 |
| Independent clone | 3.397 / 6.064 | 2,473,984 / 2,490,368 | 0 |

Each series discarded one warmup and kept 31 serial launches, including
outliers. Percentiles use nearest ranks. Every launch used an empty home,
work directory and temporary directory, a minimal environment and a 120 × 35
PTY. Wall time starts before process creation and ends when the synchronized
update containing `/help` closes. This includes launch and terminal transport.
The site comparison uses an earlier text marker. The two series above use
identical binaries, so their timing difference illustrates run-to-run noise.

The runner sums `ps` RSS over the main process and its visible descendants
two seconds after frame completion. Maximum observed RSS was 2,490,368
bytes, below the strict 8,000,000-byte ceiling. RSS can count shared pages
twice and a snapshot excludes short-lived or reparented processes. macOS
blocked `ps` during the isolated guide check, so timing and memory were
measured separately with process inspection enabled. No prompts or model
keys were supplied. Inference efficiency, other platforms and optional
components remain unmeasured here. Repeat on each target before promotion.
