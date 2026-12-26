import { Runtime, type Terminal, type Transport } from "../src/term/host"
import { run, type Change } from "../src/term/shell"

export { supported } from "../src/term/host"
export { run as shell } from "../src/term/shell"

declare const APP_NAME: string
const root = "/home/you/project", prefix = root + "/"
const enc = new TextEncoder()

export interface Options {
  terminal: Terminal
  files?: ReadonlyMap<string, string>
  transport?: Transport
  apiKey?: string
  model?: string
  shell?: typeof run
}

function validate(path: string, data: string) {
  const parts = path.slice(prefix.length).split("/")
  if (!path.startsWith(prefix) || path.includes("\0") || parts.length > 32 ||
    parts.some(p => !p || p === "." || p === ".." || p === ".git") || path.includes("\\") ||
    enc.encode(path).length > 4096) throw Error("Invalid project path: " + path)
  if (typeof data !== "string" || data.length > 262144 || (data.length * 3 > 262144 && enc.encode(data).length > 262144))
    throw Error("Expected up to 256 KiB of text in " + path)
}

/** One isolated TUI. The caller can share a compiled module across sessions. */
export function create({ terminal, files, transport, apiKey, model, shell = run }: Options) {
  if (apiKey && !transport) throw Error("An API key requires an explicit transport")
  if ((files?.size ?? 0) > 400) throw Error("At most 400 files fit in a project")
  const changes: Change[] = [
    { kind: 2, path: root, data: "" },
    { kind: 1, path: `/home/you/.${APP_NAME}/config.json`, data: JSON.stringify({ sandbox: "off", api_key: apiKey ? "embed" : undefined, model }) },
  ]
  if (files) for (const [name, data] of files) {
    const path = prefix + name
    validate(path, data)
    for (let i = name.indexOf("/"); i !== -1; i = name.indexOf("/", i + 1))
      if (files.has(name.slice(0, i))) throw Error("File also used as a directory: " + name)
    changes.push({ kind: 1, path, data })
  }
  let host: Runtime | undefined = new Runtime(terminal, changes, (cmd, cwd, disk, edits) => {
    try {
      const result = shell(cmd, cwd, disk, edits)
      for (const { path, data } of edits) validate(path, data)
      return result
    } catch (e) {
      edits.length = 0
      return { code: 1, out: String(e) + "\n" }
    }
  }, apiKey && transport ? (url, init) => {
    // Keep the supplied key outside the virtual filesystem.
    const headers = new Headers(init.headers)
    if (headers.get("authorization") === "Bearer embed") headers.set("authorization", "Bearer " + apiKey)
    return transport(url, { ...init, headers })
  } : transport)
  let started = false
  return {
    type(text: string) { host?.type(text) },
    resize() { host?.resize() },
    quit() { host?.quit() },
    async start(module: WebAssembly.Module) {
      if (started || !host) throw Error("A session can only start once")
      started = true
      try {
        const code = await host.start(module)
        if (!host.left?.some(c => c.kind === 2 && c.path === root)) throw Error("Missing project snapshot")
        const files = new Map<string, string>()
        for (const { kind, path, data } of host.left) if (kind === 1) {
          validate(path, data)
          files.set(path.slice(prefix.length), data)
        }
        if (files.size > 400) throw Error("The project grew beyond the 400 file limit")
        return { code, files }
      } finally { host = undefined }
    },
  }
}
