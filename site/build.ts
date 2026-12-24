import { cp, mkdir, rm } from "node:fs/promises"
import { resolve } from "node:path"
import { check } from "./wasm/check"

const out = "./dist", server = "./node_modules/.prerender"
await rm(out, { recursive: true, force: true })
await mkdir(out, { recursive: true })

// The page's numbers come from one run of tools/bench/run.py. See README.md.
const run = await Bun.file("bench/results.json").json(), m = run.metrics
type Agent = "typ0" | "fx"
const both = (get: (agent: Agent) => number) => {
  const pair = { typ0: get("typ0"), fx: get("fx") }
  if (!(pair.typ0 > 0 && pair.fx > 0)) throw Error("bench/results.json lacks a number: " + get)
  return pair
}
const mib = 1048576
const data = {
  version: (await Bun.file("../src/main.blood").text()).match(/VERSION: str = "([^"]+)"/)![1], fx: run.agents.fx.version, machine: run.meta.machine.cpu,
  node: { bytes: 119_168_512 }, // bin/node 24.14.1, macOS arm64
  size: { disk: both(a => m.size[a].disk_bytes), download: both(a => m.size[a].download_bytes) },
  start: {
    output: both(a => m["first-bytes"][a].median), frame: both(a => m.interactive[a].first_frame_ms.median),
    quit: both(a => m.interactive[a].exit_after_eof_ms.median), version: both(a => m.startup.version[a].median),
  },
  stream: { first: both(a => m.stream[a].first_word_ms.median), word: both(a => m.stream[a].per_word_lag_ms.median) },
  shell: both(a => m.shell[a].per_call_ms.median),
  memory: {
    idle: both(a => m.idle[a].rss_mib.median * mib), start: both(a => m.interactive[a].max_rss_mib.median * mib),
    long: both(a => m["long-turn"][a].max_rss_mib.median * mib),
  },
  prompt: both(a => m["first-request"].blank[a]),
}
await Bun.write("src/data.json", JSON.stringify(data, null, 2) + "\n")

check(await Bun.file("public/typ0.wasm").bytes())
await cp("public", out, { recursive: true })
await cp("../tools/install.sh", out + "/install.sh")
await cp("src/blood/LICENSE", out + "/licenses/blood.txt")
await cp("bench/results.md", out + "/bench.txt")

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
  .replaceAll("%SIZE%", String(Math.round(data.size.disk.typ0 / 1000))).replaceAll("%FRAME%", String(Math.round(data.start.frame.typ0)))
  .replace("./Home.css", "./Home.css?v=" + await hash("Home.css")).replace("./Home.js", "./Home.js?v=" + await hash("Home.js"))
  .replace('<div id="root"></div>', () => `<div id="root">${relative(html())}</div>`)
await Bun.write(out + "/index.html", page)
