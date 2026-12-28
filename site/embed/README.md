# Embed the terminal

Build the browser module and a small JavaScript host from the repository root. This uses the project's Blood toolchain, Bun and `wasm-ld` (the copy in a Rust toolchain also works).

```sh
site/embed/build.sh build/embed
```

Deploy `agent.mjs` and `agent.wasm` together. No server process or JavaScript package is required by the SDK. Serve the module as `application/wasm` and the JavaScript as `text/javascript`. Use `supported()` to check for WebAssembly JSPI. The landing page has its own sample project and restart behavior, so use the module produced by the command above.

## Try it in a terminal

The build also includes an optional Node launcher. These commands use Node 24.

```sh
node --experimental-wasm-jspi build/embed/cli.mjs README.md
node --experimental-wasm-jspi build/embed/cli.mjs --gateway README.md
```

Try `!cat README.md` and Ctrl+D. The launcher copies only the selected UTF-8 files into memory, using their basenames. All changes disappear on exit. The first command works offline. The second allows Vercel AI Gateway requests with `AI_GATEWAY_API_KEY` or a user-entered key. Model requests can transmit file contents and incur costs.

## Run the HTML example

[example.html](example.html) uses the site's existing xterm.js installation as the terminal renderer. With the site dependencies installed, run these commands from the repository root.

```sh
cp site/embed/example.html build/embed/index.html
cp site/node_modules/@xterm/xterm/lib/xterm.mjs site/node_modules/@xterm/xterm/css/xterm.css build/embed/
cp site/node_modules/@xterm/xterm/LICENSE build/embed/xterm.LICENSE
python3 -m http.server 8080 --bind 127.0.0.1 --directory build/embed
```

Open [localhost](http://127.0.0.1:8080/) and follow the instructions on the page. It runs offline after loading the local files. The final contents of `notes.txt` appear below the terminal on exit.

## Host API

```js
import { create, supported } from "./agent.mjs"

if (!supported()) throw Error("WebAssembly JSPI is required")
const module = await WebAssembly.compileStreaming(fetch("./agent.wasm"))
const session = create({
  terminal: term,
  files: new Map([["src/app.js", "console.log(42)\n"]]),
})
const input = term.onData(session.type)
const size = term.onResize(session.resize)
try {
  const { code, files } = await session.start(module)
  console.log(code, files.get("src/app.js"))
} finally {
  input.dispose()
  size.dispose()
}
```

- `terminal` supplies live `cols`, `rows` and `write(data)`. Writes contain ANSI terminal output as strings or UTF-8 byte arrays. Pass keystrokes to `type(text)`, call `resize()` after changing dimensions and `quit()` to request exit.
- `start(module)` runs once per session. Reuse the compiled module across separate sessions. The promise resolves with an exit code and a new map of project files. Review changes before saving them. Adapt another filesystem by supplying the initial snapshot and consuming the returned map.
- `files` accepts up to 400 UTF-8 text files of at most 256 KiB each. Use relative paths with up to 32 components under the virtual `/home/you/project`. Absolute paths, traversal, backslashes and `.git` are excluded. Empty directories and file metadata are omitted from the result.
- `transport(url, init)` is optional. With no transport the host denies network requests. To allow gateway calls, pass `transport: fetch`. A custom transport receives the gateway URL and Fetch options, including an abort signal, and returns a promise for a streaming `Response`. The host requests only the HTTPS gateway origin and disables redirects and cookies. Keep the same restrictions in custom transports.
- `model` selects a gateway model. An optional `apiKey` needs a transport. The host adds the supplied key to request headers outside the virtual filesystem. Use short-lived user credentials and trusted host code. Never ship a private key in a client bundle.
- `shell` is an optional synchronous function over a temporary directory snapshot. The built-in shell supports basic commands like `cat`, `ls`, `grep` and `echo`. The agent may call a command twice to plan undo. Keep handlers deterministic and free of external side effects. Never execute model commands in the host operating system.

```js
import { create, shell } from "./agent.mjs"

const session = create({
  terminal: term,
  shell(command, cwd, disk, edits) {
    if (command === "count-files") return { code: 0, out: disk.files.size + "\n" }
    return shell(command, cwd, disk, edits)
  },
})
```

`disk.files` is a map and `disk.dirs` is a set, both keyed by absolute virtual paths. Append `{ kind, path, data }` to `edits` for each change. Use kind 1 for a text file, 2 for a directory and 3 for removal. Use an empty string for directory and removal data.

The browser build uses the TUI, a memory filesystem and a gateway-compatible streaming interface. Native commands, background processes outside the page, MCP, images, skills and parallel project copies are unavailable. The Node launcher has the same constraints. The native CLI and its size budget are independent of these artifacts.
