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
await cp("../.github/assets/og-repo.jpg", out + "/og.jpg")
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
// Point crawlers and embedded players directly at the host served by Vercel.
const cardSite = SITE.replace(/^https:\/\/(?!www\.)/, "https://www.")
const image = cardSite + "/og.jpg"
const imageAlt = `${name} · Built to be #1. The fastest, lightest terminal coding agent. Runs anywhere. A pixel art computer floats in a red sky.`
const socialImage = `<meta property="og:image" content="${image}">
<meta property="og:image:type" content="image/jpeg">
<meta property="og:image:width" content="1280"><meta property="og:image:height" content="640">
<meta property="og:image:alt" content="${imageAlt}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:image" content="${image}">
<meta name="twitter:image:alt" content="${imageAlt}">`
const withPreview = (page: string) => page.replace("</head>", socialImage + "\n</head>")
const hash = async (name: string) => Bun.hash(await Bun.file(`${out}/${name}`).bytes()).toString(36)
const css = "Home.css?v=" + await hash("Home.css")
const page = (await Bun.file("index.html").text()).replaceAll("%NAME%", name)
  .replaceAll("%SIZE%", (agents[0].size / 1000).toFixed(1)).replaceAll("%FRAME%", agents[0].start.toFixed(1))
  .replace("./Home.css", "./" + css).replace("./Home.js", "./Home.js?v=" + await hash("Home.js"))
  .replace('<div id="root"></div>', () => `<div id="root">${relative(html())}</div>`)
await Bun.write(out + "/index.html", withPreview(page))

await Bun.write(out + "/benchmarks/index.html", withPreview(report(css, comparison.cpu, runs)))
const ports = (await Bun.file("ports.html").text()).replaceAll("./public/", "../").replaceAll("%REPO%", REPO)
  .replaceAll("%NAME%", name).replace("%SITE%", SITE)
  .replace("../devices.js", "../devices.js?v=" + await hash("devices.js"))
  .replace("<!-- home-styles -->", `<link rel="stylesheet" href="../${css}">`)
  .replace("<!-- ink -->", portsInk)
  .replace(/<img class="mark"[^>]*>/, portsBrand)
  .replace("../ports.js", "../ports.js?v=" + await hash("ports.js"))
await Bun.write(out + "/ports/index.html", withPreview(ports))
await Bun.write(out + "/robots.txt", `User-agent: *\nAllow: /\nSitemap: ${SITE}/sitemap.xml\n`)
await Bun.write(out + "/sitemap.xml", `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>${SITE}/</loc></url>
  <url><loc>${SITE}/benchmarks/</loc></url>
  <url><loc>${SITE}/ports/</loc></url>
  <url><loc>${SITE}/play/</loc></url>
</urlset>
`)

const play = await Bun.build({
  entrypoints: ["src/play/sonar.ts", "src/play/sonar.css", "src/play/callback.ts"],
  define: { APP_NAME: JSON.stringify(name) },
  outdir: out + "/play", target: "browser", minify: true, external: ["/fonts/*"],
})
if (!play.success) throw new AggregateError(play.logs)

const [head, panel, foot] = (await Bun.file("play.html").text())
  .replaceAll("%NAME%", name).replaceAll("%VERSION%", data.version).split("<!-- panel -->")
const url = `${cardSite}/play/`
const poster = `${cardSite}/sonar-og.png`
const description = "Dive 1,680 meters. Ask the AI agent to rewrite the game while you swim."
const alt = "Sonar · A diver faces an anglerfish while the AI agent fixes the relay in dive.js."
const card = `<link rel="canonical" href="${url}">
<meta name="description" content="${description}">
<meta property="og:url" content="${url}">
<meta property="og:type" content="website">
<meta property="og:title" content="Sonar · ${name}">
<meta property="og:description" content="${description}">
<meta property="og:image" content="${poster}">
<meta property="og:image:type" content="image/png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="${alt}">
<meta name="twitter:card" content="player">
<meta name="twitter:site" content="@galfrevn">
<meta name="twitter:title" content="Sonar · ${name}">
<meta name="twitter:description" content="${description}">
<meta name="twitter:player" content="${url}embed/">
<meta name="twitter:player:width" content="600">
<meta name="twitter:player:height" content="680">
<meta name="twitter:image" content="${poster}">
<meta name="twitter:image:alt" content="${alt}">`
await Bun.write(out + "/play/embed/index.html", head + panel + foot)
await Bun.write(out + "/play/index.html",
  head.replace("</head>", card + "\n</head>") + '<iframe src="/play/embed/" title="Interactive terminal" autofocus></iframe>' + foot)
await Bun.write(out + "/play/auth/index.html", `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer"><title>Connect · ${name}</title><link rel="stylesheet" href="/play/sonar.css"></head><body><main id="callback"></main><script type="module" src="/play/callback.js"></script></body></html>`)
const ts = new Bun.Transpiler({loader:"ts",target:"browser"})
const project: Record<string,string> = {}
for (const src of ["dive","signals","sound","abyss"]) {
  const code = ts.transformSync(await Bun.file("src/play/"+src+".ts").text())
  project[(src==="abyss"?"game":src)+".js"] = code.replace(/from "(\.\/\w+)"/g, 'from "$1.js"')
}
project["index.html"] = await Bun.file("src/play/abyss.html").text()
project["game.css"] = await Bun.file("src/play/abyss.css").text()
await Bun.write(out + "/play/project.json", JSON.stringify(project))
// Safari treats 'self' as opaque inside the sandbox. Only this fixed loader and local blobs may run.
const loader = 'import(URL.createObjectURL(new Blob([document.getElementById("boot").textContent],{type:"text/javascript"})))'
const loaderHash = new Bun.CryptoHasher("sha256").update(loader).digest("base64")
if (!(await Bun.file("vercel.json").text()).includes(`'sha256-${loaderHash}'`)) throw Error("Sandbox loader does not match CSP")
const boot = ts.transformSync(await Bun.file("src/play/sandbox.ts").text()).replace(/<\/script/gi, "<\\/script")
await Bun.write(out + "/play/sandbox/index.html", `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Sonar</title></head><body><script id="boot" type="text/plain">${boot}</script><script>${loader}</script></body></html>`)
