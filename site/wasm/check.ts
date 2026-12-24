// The program and its host have to fit: a function that is missing here would only show when the page starts the program.
import { Host } from "../src/term/host"

export function check(wasm: Uint8Array<ArrayBuffer>) {
  const has = new Set([...Object.keys(new Host({ write() {}, cols: 80, rows: 24 }).imports()), "sys_wait"])
  const lacks = WebAssembly.Module.imports(new WebAssembly.Module(wasm)).map(i => i.name).filter(name => !has.has(name))
  if (lacks.length) throw Error(`site/src/term/host.ts lacks ${lacks.join(" ")}`)
}

if (import.meta.main) check(await Bun.file(Bun.argv[2]!).bytes())
