# The landing page

    bun install
    bun run dev      # builds dist/ and serves it on http://127.0.0.1:4173

A push to `main` publishes it on https://typ0.sh: Vercel runs the same build.

- `src/blood/`: components, type and sounds from the page of [Blood](https://github.com/anomalyco/blood/tree/HEAD/site) (MIT, `src/blood/LICENSE`),
  without its song and its kawaii mode. Everything outside that folder is ours. The fonts are under the OFL (`public/fonts/*-OFL.txt`).
- `src/term/`: the browser's side of `src/sys.blood`, the sample project and a small shell. Models are real and need a gateway key.
- `wasm/`: `adapt.ts` changes a copy of `../src` for the page: files are in memory (`web.blood`), and what a page cannot do says so and is left out.
  It stops when the text or the function it changes is not there any more. `check.ts` stops when `src/term/host.ts` lacks a function.
- `public/typ0.wasm`: the program itself. Rebuild it with `wasm/build.sh` after changing `../src`.
- `bench/`: one run of our benchmark against fx on a quiet Mac, on the released binary. Every number on the page comes from it.
- `public/install.md`: what the agent prompt points to. The page also serves `../tools/install.sh`. Both download the latest GitHub release.
