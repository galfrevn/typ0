import { cp, mkdir, rm } from "node:fs/promises"
import { resolve } from "node:path"
import { check } from "./wasm/check"

const out = "./dist", server = "./node_modules/.prerender"
await rm(out, { recursive: true, force: true })
await mkdir(out, { recursive: true })

const main = await Bun.file("../src/main.blood").text()
const name = main.match(/NAME: str = "([^"]+)"/)![1]
const comparison = await Bun.file("bench/compare.json").json()
const runs = comparison.agents[0].screenMs.length
function median(samples: number[]) {
  if (!runs || samples.length !== runs || !samples.every(n => Number.isFinite(n) && n > 0)) throw Error("Invalid benchmark samples")
  const sorted = samples.toSorted((a, b) => a - b)
  return (sorted[Math.floor((runs - 1) / 2)] + sorted[Math.floor(runs / 2)]) / 2
}
type Sample = { name: string; version: string; bytes: number; screenMs: number[]; rssBytes: number[] }
const agents = comparison.agents.map((a: Sample) => {
  if (!a.name || !a.version || !Number.isSafeInteger(a.bytes) || a.bytes <= 0) throw Error("Invalid benchmark agent")
  return { name: a.name, version: a.version, size: a.bytes, start: median(a.screenMs), memory: median(a.rssBytes) }
})
if (agents[0].name !== name || agents.length < 2) throw Error("Missing benchmark baseline or competitors")

const data = {
  version: main.match(/VERSION: str = "([^"]+)"/)![1],
  comparison: { agents },
  node: { bytes: 119_168_512 }, // bin/node 24.14.1, macOS arm64
}
await Bun.write("src/data.json", JSON.stringify(data, null, 2) + "\n")

check(await Bun.file("public/typ0.wasm").bytes())
await cp("public", out, { recursive: true })
await cp("../tools/install.sh", out + "/install.sh")
await cp("src/blood/LICENSE", out + "/licenses/blood.txt")
await cp("bench/results.md", out + "/bench.txt")
await cp("bench/compare.json", out + "/compare.json")

const relative = (text: string) => text.replace(/(["'`( ])\/((?:wasm|fonts)\/)/g, "$1./$2")
const shared = { define: { "process.env.NODE_ENV": '"production"' }, external: ["/fonts/*", "/wasm/*"] }
const client = await Bun.build({ ...shared, entrypoints: ["src/entry.tsx"], outdir: out, naming: { entry: "Home.[ext]", chunk: "[name]-[hash].[ext]" }, target: "browser", minify: true, splitting: true })
if (!client.success) throw new AggregateError(client.logs)
for (const file of client.outputs) await Bun.write(file.path, relative(await file.text()))

// People and agents that never run the script still get the whole page.
const pre = await Bun.build({ ...shared, entrypoints: ["src/prerender.tsx"], outdir: server, target: "bun" })
if (!pre.success) throw new AggregateError(pre.logs)
const media = { matches: false, addEventListener() {}, removeEventListener() {} }
Object.assign(globalThis, { matchMedia: () => media })
const { html } = await import(resolve(server, "prerender.js"))
const hash = async (name: string) => Bun.hash(await Bun.file(`${out}/${name}`).bytes()).toString(36)
const page = (await Bun.file("index.html").text())
  .replaceAll("%SIZE%", (agents[0].size / 1000).toFixed(1)).replaceAll("%FRAME%", agents[0].start.toFixed(1))
  .replace("./Home.css", "./Home.css?v=" + await hash("Home.css")).replace("./Home.js", "./Home.js?v=" + await hash("Home.js"))
  .replace('<div id="root"></div>', () => `<div id="root">${relative(html())}</div>`)
await Bun.write(out + "/index.html", page)
