// The renderer is portable build tooling, never copied to dist/.
import { readdir } from "node:fs/promises"

interface Renderer extends WebAssembly.Exports {
  memory: WebAssembly.Memory
  __wasm_call_ctors(): void
  blood_alloc(length: number, alignment: number): number
  render(input: number, length: number, output: number, capacity: number): number
}

export async function render(name: string, version: string, stars: number) {
  const hash = new Bun.CryptoHasher("sha256")
  for (const file of (await readdir("render")).sort()) {
    if (file.endsWith(".blood") || file === "build.sh") hash.update(await Bun.file("render/" + file).bytes())
  }
  const digest = hash.digest("hex")
  const stamp = Bun.file("render/source.sha256")
  const wasm = "render/render.wasm"
  if (!(await Bun.file(wasm).exists()) || !(await stamp.exists()) || (await stamp.text()).trim() !== digest) {
    const job = Bun.spawn(["bash", "render/build.sh"], { stdout: "inherit", stderr: "inherit" })
    if (await job.exited) throw Error("Cannot rebuild landing renderer")
    await Bun.write(stamp, digest + "\n")
  }

  const { cpu, agents } = await Bun.file("bench/compare.json").json()
  const data = new TextEncoder().encode(JSON.stringify({ name, version, stars, cpu, agents }))
  const { instance } = await WebAssembly.instantiate(await Bun.file(wasm).bytes())
  const w = instance.exports as Renderer
  w.__wasm_call_ctors()
  const capacity = 256 * 1024
  const input = w.blood_alloc(data.length, 16), output = w.blood_alloc(capacity, 16)
  if (!input || !output) throw Error("Cannot allocate landing buffers")
  new Uint8Array(w.memory.buffer, input, data.length).set(data)
  const n = w.render(input, data.length, output, capacity)
  if (!n) throw Error("Check the benchmark baseline, sample counts and values, or renderer capacity")
  return JSON.parse(new TextDecoder().decode(new Uint8Array(w.memory.buffer, output, n))) as {
    home: string, header: string, preview: string, site: string
    report: { title: string, summary: string, body: string }
  }
}
