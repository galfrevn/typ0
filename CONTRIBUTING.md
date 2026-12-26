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
- For performance work, include the command, machine, build settings, sample count and before/after results. CI checks a 300,000-byte limit on each release target. See [how the comparison is measured](site/README.md#benchmarks).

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
