import { checkFile, type Project } from "./files"
import { linkId, maxArchive, pack, unpack as unpackVersions } from "./archive"

const encoder = new TextEncoder()
const limit = 1024 * 1024
const maxLink = 64000
const marker = "#remix="
type Patch = [number, number, string[]]

// Anchor edits to unchanged lines so two distant edits don't include the code in between.
export function diff(before: string, after: string) {
  const base = before.split("\n"),
    lines = after.split("\n")
  const anchors = new Map<string, number>()
  base.forEach((line, index) => anchors.set(line, anchors.has(line) ? -1 : index))
  const patches: Patch[] = []
  let start = 0,
    inserted = 0
  for (let i = 0; i < lines.length; i++) {
    const at = lines[i] === base[start] ? start : (anchors.get(lines[i]) ?? -1)
    if (at < start) continue
    if (at > start || inserted < i) patches.push([start, at - start, lines.slice(inserted, i)])
    start = at + 1
    inserted = i + 1
  }
  if (start < base.length || inserted < lines.length) patches.push([start, base.length - start, lines.slice(inserted)])
  return patches
}

function restore(before: string, patches: Patch[]) {
  const lines = before.split("\n"),
    result: string[] = []
  let start = 0
  if (!Array.isArray(patches)) throw Error()
  for (const patch of patches) {
    if (!Array.isArray(patch) || patch.length !== 3) throw Error()
    const [at, count, added] = patch
    if (
      !Number.isInteger(at) ||
      !Number.isInteger(count) ||
      at < start ||
      count < 0 ||
      at + count > lines.length ||
      !Array.isArray(added)
    )
      throw Error()
    while (start < at) result.push(lines[start++])
    for (const line of added) {
      if (typeof line !== "string") throw Error()
      result.push(line)
    }
    start += count
  }
  return result.concat(lines.slice(start)).join("\n")
}

async function revision(base: Project) {
  const hash = await crypto.subtle.digest("SHA-256", encoder.encode(JSON.stringify(base)))
  return btoa(String.fromCharCode(...new Uint8Array(hash, 0, 12)))
}

export async function shareLink(base: Project, files: Project) {
  const url = new URL("/play/", location.origin)
  const changes: Record<string, Patch[]> = {}
  for (const [name, source] of Object.entries(files)) {
    if (base[name] === source) continue
    checkFile(name, source)
    changes[name] = diff(base[name] ?? "", source)
  }
  if (!Object.keys(changes).length) return url.href
  const data = new Blob([JSON.stringify([await revision(base), changes])])
  const tooLarge = "This version is too large for a link."
  if (data.size > limit || Object.keys(changes).length > 128) throw Error(tooLarge)
  const zipped = await new Response(data.stream().pipeThrough(new CompressionStream("gzip"))).arrayBuffer()
  if ((zipped.byteLength * 4) / 3 > maxLink) throw Error(tooLarge)
  url.hash =
    marker +
    btoa(String.fromCharCode(...new Uint8Array(zipped)))
      .replaceAll("+", "-")
      .replaceAll("/", "_")
      .replace(/=+$/, "")
  return url.href
}

export function sharedHash() {
  let hash = location.hash
  try {
    if (!hash && /^\/play\/?$/.test(parent.location.pathname)) hash = parent.location.hash
  } catch {
    // Third-party players cannot inspect the embedding page.
  }
  return hash.startsWith(marker) ? hash.slice(marker.length) : null
}

async function unpack(encoded: string) {
  if (encoded.length > maxLink || !/^[\w-]+$/.test(encoded)) throw Error()
  const raw = atob(encoded.replaceAll("-", "+").replaceAll("_", "/"))
  const stream = new Blob([Uint8Array.from(raw, (c) => c.charCodeAt(0))]).stream()
  const reader = stream.pipeThrough(new DecompressionStream("gzip")).getReader()
  const decoder = new TextDecoder("utf-8", { fatal: true })
  let bytes = 0,
    text = ""
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    bytes += value.length
    if (bytes > limit) {
      await reader.cancel()
      throw Error()
    }
    text += decoder.decode(value, { stream: true })
  }
  return JSON.parse(text + decoder.decode())
}

export async function readRemix(base: Project, encoded: string) {
  const payload = await unpack(encoded)
  if (!Array.isArray(payload) || payload.length !== 2) throw Error()
  const [id, changes] = payload
  if (id !== (await revision(base))) return null
  if (!changes || typeof changes !== "object" || Array.isArray(changes)) throw Error()
  const names = Object.keys(changes)
  if (!names.length || names.length > 128) throw Error()
  const files = { ...base }
  for (const name of names) {
    checkFile(name, "")
    const source = restore(base[name] ?? "", changes[name])
    checkFile(name, source)
    files[name] = source
  }
  return { files, names }
}

export async function publish(versions: Project[], cover: string) {
  const body = JSON.stringify({ steps: pack(versions), cover: cover.split(",")[1] })
  const tooLarge = "Too large to publish. Try sharing only the latest version."
  if (encoder.encode(body).length > maxArchive) throw Error(tooLarge)
  const res = await fetch("/api/remix", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    credentials: "omit",
    redirect: "error",
    signal: AbortSignal.timeout(15000),
  })
  if (res.status === 429) throw Error("Too many links. Wait a minute and try again.")
  if (res.status === 413) throw Error(tooLarge)
  if (!res.ok) throw Error("Short links unavailable. Try a code-only link.")
  const { id } = await res.json()
  if (typeof id !== "string" || !linkId.test(id)) throw Error("Invalid link.")
  return new URL("/r/" + id, location.origin).href
}

export async function readPublished(id: string) {
  if (!linkId.test(id)) throw Error()
  const response = await fetch("/api/remix?id=" + id, {
    credentials: "omit",
    redirect: "error",
    signal: AbortSignal.timeout(12000),
  })
  if (!response.ok) throw Error()
  const text = await response.text()
  if (text.length > maxArchive) throw Error()
  return unpackVersions(JSON.parse(text))
}

declare const APP_NAME: string
export async function makeCover(frame: HTMLIFrameElement) {
  const { port1, port2 } = new MessageChannel()
  const bitmap = await new Promise<ImageBitmap>((resolve, reject) => {
    const timeout = setTimeout(() => {
      port1.close()
      reject(Error())
    }, 2500)
    port1.onmessage = ({ data }) => {
      clearTimeout(timeout)
      port1.close()
      if (data instanceof ImageBitmap && data.width === 1200 && data.height === 630) resolve(data)
      else reject(Error())
    }
    frame.contentWindow?.postMessage({ type: "cover" }, "*", [port2])
  })
  const canvas = document.createElement("canvas")
  canvas.width = 1200
  canvas.height = 630
  const ctx = canvas.getContext("2d")!
  ctx.drawImage(bitmap, 0, 0)
  bitmap.close()
  const shade = ctx.createLinearGradient(0, 390, 0, 630)
  shade.addColorStop(0, "#07060a00")
  shade.addColorStop(1, "#07060af5")
  ctx.fillStyle = shade
  ctx.fillRect(0, 390, 1200, 240)
  await document.fonts.load("58px Title")
  ctx.font = "58px Title, sans-serif"
  ctx.fillStyle = "#f43651"
  const brand = APP_NAME.toUpperCase()
  ctx.fillText(brand, 48, 575)
  ctx.fillStyle = "#fff1e5"
  ctx.fillText("SONAR", 76 + ctx.measureText(brand).width, 575)
  ctx.font = "23px Mono, monospace"
  ctx.fillStyle = "#ff8b98"
  ctx.textAlign = "right"
  ctx.fillText("PLAYER REMIX", 1152, 572)
  return canvas.toDataURL("image/jpeg", 0.9)
}
