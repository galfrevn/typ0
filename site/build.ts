import { cp, mkdir, rm } from "node:fs/promises"
import { resolve } from "node:path"
import { fetchStars } from "./src/stars"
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

const stars = process.env.VERCEL ? await fetchStars(name).catch(() => undefined) : undefined
const data = {
  stars: stars ?? (await Bun.file("src/data.json").json()).stars,
  version: main.match(/VERSION: str = "([^"]+)"/)![1],
  comparison: { agents },
  node: { bytes: 119_168_512 }, // bin/node 24.14.1, macOS arm64
}
await Bun.write("src/data.json", JSON.stringify(data, null, 2) + "\n")

check(await Bun.file("public/typ0.wasm").bytes())
await cp("public", out, { recursive: true })
await cp("../tools/install.sh", out + "/install.sh")
await Bun.write(out + "/install.ps1", (await Bun.file("../tools/install.ps1").text()).replaceAll("%NAME%", name))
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
const { html, portsInk, portsBrand, report, SITE, REPO } = await import(resolve(server, "prerender.js"))
const hash = async (name: string) => Bun.hash(await Bun.file(`${out}/${name}`).bytes()).toString(36)
const css = "Home.css?v=" + await hash("Home.css")
const page = (await Bun.file("index.html").text()).replaceAll("%NAME%", name)
  .replaceAll("%SIZE%", (agents[0].size / 1000).toFixed(1)).replaceAll("%FRAME%", agents[0].start.toFixed(1))
  .replace("./Home.css", "./" + css).replace("./Home.js", "./Home.js?v=" + await hash("Home.js"))
  .replace('<div id="root"></div>', () => `<div id="root">${relative(html())}</div>`)
await Bun.write(out + "/index.html", page)

await Bun.write(out + "/benchmarks/index.html", report(css, comparison.cpu, runs))
const ports = (await Bun.file("ports.html").text()).replaceAll("./public/", "../").replaceAll("%REPO%", REPO)
  .replaceAll("%NAME%", name).replace("%SITE%", SITE)
  .replace("../devices.js", "../devices.js?v=" + await hash("devices.js"))
  .replace("<!-- home-styles -->", `<link rel="stylesheet" href="../${css}">`)
  .replace("<!-- ink -->", portsInk)
  .replace(/<img class="mark"[^>]*>/, portsBrand)
  .replace("../ports.js", "../ports.js?v=" + await hash("ports.js"))
await Bun.write(out + "/ports/index.html", ports)
await Bun.write(out + "/robots.txt", `User-agent: *\nAllow: /\nSitemap: ${SITE}/sitemap.xml\n`)
await Bun.write(out + "/sitemap.xml", `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>${SITE}/</loc></url>
  <url><loc>${SITE}/benchmarks/</loc></url>
  <url><loc>${SITE}/ports/</loc></url>
</urlset>
`)
