# Contributing

You can help without a model key. Reproduce a terminal bug, try a Linux build, or check how the [browser demo](https://typ0.sh/#try) behaves on a narrow screen.

## Pick a first change

| Area | Something to try | Where to look |
| --- | --- | --- |
| Terminal | Resize the window during a long response. Check that the cursor stays with the prompt. | [Screen drawing](src/screen.blood), [input and layout](src/tui.blood) |
| Markdown | Try a table with wide characters, a long URL or an unfinished code fence. | [Renderer](src/markdown.blood) |
| Linux | Check startup and a local shell command on x86-64 or arm64. | [Build instructions](README.md#build-from-source), [system interface](csrc/sys.h) |
| Web | Try `!ls` and `!cat README.md` in the sample project. Check the layout with a keyboard and on a phone. | [Site guide](site/README.md), [web terminal](site/src/Try.tsx) |

If you find a bug, include the version or commit, OS and architecture, terminal or browser, window size, exact steps, and expected and actual results. A five-line input that reproduces the problem is especially useful. Remove credentials, private paths and project data from logs and recordings.

## Work on the terminal

Follow the [setup instructions](README.md#build-from-source) for the pinned toolchain. Run `blood guide` to explore the language. From the repository root, build and check your changes with the same tools as [CI](.github/workflows/build.yml).

```sh
export PATH="$HOME/.blood/bin:$PATH"
blood check
tools/build.sh
name=$(awk -F'"' '/^pub const NAME: str/ {print $2}' src/main.blood)
bin="./build/$name"
"$bin" --version
cc -o build/smoke tools/ci/smoke.c
build/smoke "$bin"
wc -c < "$bin"
```

The [smoke suite](tools/ci/smoke.c) starts a local gateway with scripted replies. You can pass a case name as the second argument to run one case. Use the packed binary in `build/` for size and startup measurements. The `-raw` build is for debugging.

- Keep public signatures stable. Keep the event loop responsive while the model, network and shell are busy.
- Check bounds on untrusted inputs, including incomplete UTF-8 and streamed responses. Keep helpers private and avoid adding dependencies.
- Use temporary tests for isolated cases. Remove them and any generated logs before committing.
- For performance work, include the command, machine, build settings, sample count and before/after results. CI checks a 307,200-byte limit on each release target. See [how the comparison is measured](site/README.md#benchmarks).

## Release verification and recovery

Run the [release workflow](.github/workflows/release.yml) manually on the reviewed commit's branch before tagging. Check the run's commit ID and wait for `verify` to pass. Manual runs stop there. Push a version tag only for the reviewed commit, matching both `src/main.blood` and `package.blood`.

The tag workflow stages eight executables and both installers, creates checksums and attests the files. It tries the staged installers on macOS, Ubuntu, Alpine and Windows before publication. Android still requires a device check. After publication the workflow downloads the release again on the five native runners. Keep the previous verified release until the new one has passed those checks.

To verify a downloaded asset with GitHub CLI, set `REPO` to the upstream owner and repository, `TAG` to the release tag including the leading v, `COMMIT` to the reviewed full commit ID, and `ASSET` to the local file. Repeat for each installer, manifest and binary you intend to use.

```sh
gh attestation verify "$ASSET" --repo "$REPO" \
  --source-ref "refs/tags/$TAG" --source-digest "$COMMIT" \
  --signer-workflow "$REPO/.github/workflows/release.yml"
```

If a release fails, stop promotion, mark the last verified version as latest and identify the affected targets. To roll back locally, run the previous verified installer with its release URL override pointing to that same tag. Check the installed version and reopen a saved session. Leave configuration, transcripts and undo history in place. Keep previews labeled separately from the standard macOS and Linux builds.

For a sensitive report, use the repository’s private vulnerability reporting option in the Security tab if available. Otherwise request a private channel from the maintainer without publishing the details. Include the revision, platform and a minimal reproduction using synthetic data.

## Work on the website

Run these commands from the repository root with Bun installed.

```sh
cd site
bun install --frozen-lockfile
bun run tsc --noEmit
bun run dev
```

Open [the local site](http://127.0.0.1:4173). Rebuild with `bun run build` after edits and refresh the page. The server serves the built files. For changes to the agent used in the demo, run `bash site/wasm/build.sh` from the repository root before rebuilding the site. Keep browser-only changes in [the adapter](site/wasm/adapt.ts).

## Open a pull request

Work on a branch and keep the diff focused on one problem. Describe what changed, how someone else can reproduce it and which checks you ran. Mention any platform you could not test. Include a before/after screenshot for a visual change or a small table for a performance change. Documentation-only changes can be checked by reading the rendered Markdown and following its links.
