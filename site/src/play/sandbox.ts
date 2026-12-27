// This page has an opaque origin. It never receives prompts, account data or tokens.
const modules = new Map<string, string>()
let failed = false
function fail(reason: unknown, filename = "", line = 0) {
  if (failed) return
  failed = true
  let message = reason instanceof Error ? reason.message : String(reason)
  const trace = reason instanceof Error ? reason.stack : ""
  const source = trace?.split("\n").find((s) => s.includes("blob:"))
  if (source && !source.includes(message)) message += " · " + source.trim()
  for (const [name, url] of modules) {
    if (filename === url && !message.includes(url)) message += " · " + name + ":" + line
    message = message.replaceAll(url, name)
  }
  parent.postMessage({ type: "failed", message: message.slice(0, 400) }, "*")
}
function loadProject(files: Record<string, string>) {
  const active = new Set<string>()
  function link(name: string): string {
    const loaded = modules.get(name)
    if (loaded) return loaded
    if (active.has(name)) throw Error("Circular import in " + name)
    if (!Object.hasOwn(files, name) || !name.endsWith(".js")) throw Error("Missing module " + name)
    active.add(name)
    const source = files[name].replace(
      /(\bfrom\s*|\bimport\s*(?:\(\s*)?)(["'])(\.\.?\/[^"'\n]+)\2/g,
      (_, prefix, quote, path) => {
        const resolved = new URL(path, "https://local.invalid/" + name).pathname.slice(1)
        return prefix + quote + link(resolved.endsWith(".js") ? resolved : resolved + ".js") + quote
      },
    )
    const url = URL.createObjectURL(new Blob([source], { type: "text/javascript" }))
    active.delete(name)
    modules.set(name, url)
    return url
  }
  document.body.innerHTML = files["index.html"]
  const style = document.createElement("style")
  style.textContent = files["game.css"]
  document.head.append(style)
  const entry = link("game.js")
  // Extensions can also throw in this frame. Only report errors from our modules.
  function fromGame(filename: string, reason: unknown) {
    const trace = reason instanceof Error ? reason.stack : ""
    for (const url of modules.values()) {
      if (filename === url || trace?.includes(url)) return true
    }
    return false
  }
  window.addEventListener("error", (e) => {
    if (fromGame(e.filename, e.error)) fail(e.error ?? e.message, e.filename, e.lineno)
  })
  window.addEventListener("unhandledrejection", (e) => {
    if (fromGame("", e.reason)) fail(e.reason)
  })
  return import(entry)
}
async function receive(e: MessageEvent) {
  if (e.source !== parent || e.data?.type !== "start") return
  window.removeEventListener("message", receive)
  const { files, samples, font, snapshot, checking } = e.data
  window.samples = samples
  window.resumeDive = snapshot
  try {
    const face = new FontFace("Mono", font)
    document.fonts.add(face)
    void face.load().catch(() => {})
    await loadProject(files)
    // Catch first-tick failures before the swap. Throttled frames may never animate.
    if (checking && !document.hidden) {
      await new Promise<void>((resolve) => {
        const timer = setTimeout(resolve, 180)
        requestAnimationFrame(() =>
          requestAnimationFrame(() => {
            clearTimeout(timer)
            resolve()
          }),
        )
      })
    }
    if (!failed) parent.postMessage({ type: "ready" }, "*")
  } catch (error) {
    fail(error)
  }
}
window.addEventListener("message", receive)
window.addEventListener("message", (e) => {
  if (e.source !== parent || e.data?.type !== "cover" || !e.ports[0]) return
  const port = e.ports[0]
  try {
    const canvases = [...document.querySelectorAll("canvas")]
    const main = canvases[0]
    if (!main?.width || !main.height) throw Error()
    const image = document.createElement("canvas")
    image.width = 1200
    image.height = 630
    const ctx = image.getContext("2d")!
    ctx.imageSmoothingEnabled = false
    const bounds = main.getBoundingClientRect()
    const scale = Math.max(1200 / bounds.width, 630 / bounds.height)
    for (const layer of canvases) {
      const rect = layer.getBoundingClientRect()
      if (!rect.width || !rect.height || getComputedStyle(layer).visibility === "hidden") continue
      const left = 600 + (rect.x - bounds.x - bounds.width / 2) * scale
      const top = 315 + (rect.y - bounds.y - bounds.height / 2) * scale
      ctx.drawImage(layer, left, top, rect.width * scale, rect.height * scale)
    }
    createImageBitmap(image).then(
      (frame) => port.postMessage(frame, [frame]),
      () => port.postMessage(null),
    )
  } catch {
    port.postMessage(null)
  }
})
parent.postMessage({ type: "boot" }, "*")
