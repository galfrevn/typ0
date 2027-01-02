import { cp, mkdir, rm } from "node:fs/promises"
import { taskCharts } from "./render/tasks"
import { search } from "./render/search"
import { render } from "./render"
import { commands, crest } from "./src/Wave"
import { fetchStars } from "./src/stars"
import { check } from "./wasm/check"

const out = "./dist"
await rm(out, { recursive: true, force: true })
await mkdir(out, { recursive: true })

const main = await Bun.file("../src/main.blood").text()
const name = main.match(/NAME: str = "([^"]+)"/)![1]
const version = main.match(/VERSION: str = "([^"]+)"/)![1]
const stars = process.env.VERCEL ? await fetchStars(name).catch(() => undefined) : undefined
const pages = await render(name, version, stars ?? 0)
const tasks = taskCharts(name, await Bun.file("bench/tasks.csv").text())
pages.home = pages.home.replace("<!-- task chart -->", () => tasks.chart)
pages.report.body = pages.report.body.replace("<!-- task summary -->", () => tasks.summary)
  .replace("<!-- task table -->", () => tasks.table)
await cp("bench/tasks.csv", out + "/tasks.csv")
const agent = await Bun.file(`public/${name}.wasm`).bytes()
check(agent)
await cp("public", out, { recursive: true })
await cp("../.github/assets/og-repo.jpg", out + "/og.jpg")
await cp("../tools/install.sh", out + "/install.sh")
await Bun.write(out + "/install.ps1", (await Bun.file("../tools/install.ps1").text()).replaceAll("%NAME%", name))
await cp("src/blood/LICENSE", out + "/licenses/blood.txt")
await cp("bench/results.md", out + "/bench.txt")
await cp("bench/compare.json", out + "/compare.json")

const client = await Bun.build({
  entrypoints: ["src/Home.ts", "src/Home.css", "node_modules/@xterm/xterm/css/xterm.css"],
  naming: { entry: "[name].[ext]", chunk: "[name]-[hash].[ext]" },
  outdir: out, target: "browser", minify: true, splitting: true, external: ["/fonts/*", "/sky.webp"],
})
if (!client.success) throw new AggregateError(client.logs)
const manual = await Bun.build({ entrypoints: ["src/Guides.ts"], outdir: out, target: "browser", minify: true })
if (!manual.success) throw new AggregateError(manual.logs)
const hash = async (name: string) => Bun.hash(await Bun.file(`${out}/${name}`).bytes()).toString(36)
const preview = pages.preview.replaceAll("/og.jpg", "/og.jpg?v=" + await hash("og.jpg"))
const favicon = "favicon.svg?v=" + await hash("favicon.svg")
const withPreview = (page: string) => page.replaceAll("favicon.svg", favicon).replace("</head>", () => preview + "\n</head>")
const css = "Home.css?v=" + await hash("Home.css")
const inline = (await Bun.file(out + "/Home.css").text()).replaceAll("/fonts/", "./fonts/")
// Match the canvas at time zero even before the module has loaded.
const strips = Array.from({length:50}, (_,i) => `<use href="#strip" x="${i*8}" y="${10+crest(i*8)}"/>`).join("")
const rows = Array.from({length:11}, (_,i) => `<use href="#commands" x="-${i*173}" y="${26+i*15}"/>`).join("")
const wave = `<svg class="crest" aria-hidden="true"><defs>
  <text id="commands" fill="var(--bs-red)" style="white-space:pre">${commands.repeat(3)}</text>
  <g id="strip">
    <rect width="8" height="46" y="-20" fill="var(--bs-ground)"/>
    <rect width="7" height="16" fill="var(--bs-red)"/>
    <rect width="7" height="9" y="17" fill="var(--bs-red-shadow)"/>
  </g>
  <pattern id="rows" width="${commands.length}ch" height="200" patternUnits="userSpaceOnUse">${rows}</pattern>
  <pattern id="blocks" width="400" height="50" patternUnits="userSpaceOnUse">${strips}</pattern></defs>
  <rect width="100%" height="100%" fill="url(#rows)"/><rect width="100%" height="50" fill="url(#blocks)"/></svg>`
const page = pages.home.replace("<!-- styles -->", () => `<style>${inline}</style>`)
  .replace("<!-- crest -->", () => wave)
  .replace("./Home.js", "./Home.js?v=" + await hash("Home.js"))
  .replace(`./${name}.wasm`, `./${name}.wasm?v=${Bun.hash(agent).toString(36)}`)
const metadata = await search(out, pages, name, version, css, withPreview)
await Bun.write(out + "/index.html", withPreview(page.replace("</head>", () => metadata + "\n</head>")))

const play = await Bun.build({
  entrypoints: ["src/play/sonar.ts", "src/play/sonar.css", "src/play/callback.ts"],
  define: { APP_NAME: JSON.stringify(name) },
  outdir: out + "/play", target: "browser", minify: true, external: ["/fonts/*"],
})
if (!play.success) throw new AggregateError(play.logs)

const [head, panel, foot] = (await Bun.file("play.html").text())
  .replace("/favicon.svg", "/" + favicon).replaceAll("%NAME%", name).replaceAll("%VERSION%", version).split("<!-- panel -->")
const url = `${pages.site}/play/`
const poster = `${pages.site}/sonar-og.png`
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
