import { randomBytes } from "node:crypto"
import { gzipSync, gunzipSync } from "node:zlib"
import { linkId, maxArchive, unpack } from "../src/play/archive.js"

type Store = {
  put(id: string, bytes: Uint8Array): Promise<void>
  get(id: string): Promise<Uint8Array | null>
}

const path = (id: string) => "remixes/v1/" + id + ".gz"
function storage() {
  const token = process.env.BLOB_READ_WRITE_TOKEN
  const storeId = token?.split("_")[3]
  if (!token || !storeId || !/^[a-zA-Z0-9]+$/.test(storeId)) throw Error()
  return { authorization: "Bearer " + token, storeId }
}

export const blob: Store = {
  async put(id, bytes) {
    const { authorization, storeId } = storage()
    const url = "https://vercel.com/api/blob/?" + new URLSearchParams({ pathname: path(id) })
    const response = await fetch(url, {
      method: "PUT",
      redirect: "error",
      signal: AbortSignal.timeout(10000),
      headers: {
        authorization,
        "x-api-version": "12",
        "x-vercel-blob-store-id": storeId,
        "x-vercel-blob-access": "private",
        "x-content-type": "application/gzip",
        "x-add-random-suffix": "0",
        "x-allow-overwrite": "0",
      },
      body: new Uint8Array(bytes),
    })
    if (!response.ok || (await response.json()).pathname !== path(id)) throw Error()
  },
  async get(id) {
    const { authorization, storeId } = storage()
    const response = await fetch("https://" + storeId + ".private.blob.vercel-storage.com/" + path(id), {
      headers: { authorization },
      redirect: "error",
      signal: AbortSignal.timeout(8000),
    })
    if (response.status === 404) return null
    if (!response.ok) throw Error()
    return new Uint8Array(await response.arrayBuffer())
  },
}

function card(origin: string, id: string) {
  const page = origin + "/r/" + id
  const player = "/play/embed/?remix=" + id
  const cover = origin + "/api/remix?cover=" + id
  const title = "Sonar · Player remix"
  const description = "Dive into this version and use the coding agent to make it your own."
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,interactive-widget=resizes-content">
<title>${title}</title><link rel="icon" href="/favicon.svg"><link rel="stylesheet" href="/play/sonar.css">
<link rel="canonical" href="${page}"><meta property="og:url" content="${page}">
<meta property="og:type" content="website"><meta property="og:title" content="${title}">
<meta property="og:description" content="${description}"><meta property="og:image" content="${cover}">
<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta name="twitter:card" content="player"><meta name="twitter:site" content="@galfrevn">
<meta name="twitter:title" content="${title}"><meta name="twitter:description" content="${description}">
<meta name="twitter:image" content="${cover}"><meta name="twitter:image:alt" content="A frame from this Sonar remix">
<meta name="twitter:player" content="${origin + player}">
<meta name="twitter:player:width" content="600"><meta name="twitter:player:height" content="680">
</head><body><iframe src="${player}" title="Interactive terminal" autofocus></iframe></body></html>`
}

// Only the fixed-size JPEG from the cover renderer is served as an image.
function isCover(raw: unknown): raw is string {
  if (typeof raw !== "string" || raw.length > 520000 || !/^\/9j\/[\w+/]+=*$/.test(raw)) return false
  const b = Buffer.from(raw, "base64")
  if (b.at(-2) !== 255 || b.at(-1) !== 217) return false
  let i = 2
  while (i + 10 < b.length && b[i] === 255) {
    if (b[i + 1] === 192 || b[i + 1] === 194) return b.readUInt16BE(i + 5) === 630 && b.readUInt16BE(i + 7) === 1200
    const size = b.readUInt16BE(i + 2)
    if (size < 2) break
    i += size + 2
  }
  return false
}

const quotas = new Map<string, number>()
let minute = 0
function limited(req: Request) {
  const now = Math.floor(Date.now() / 60000)
  if (now !== minute) {
    quotas.clear()
    minute = now
  }
  const ip = req.headers.get("x-vercel-forwarded-for") || req.headers.get("x-real-ip") || "local"
  const count = quotas.get(ip) || 0
  if (count >= 6 || quotas.size > 2000) return true
  quotas.set(ip, count + 1)
  return false
}

const error = (status: number) => new Response(null, { status, headers: { "Cache-Control": "no-store" } })
export async function handle(req: Request, store: Store) {
  const { origin, pathname, searchParams } = new URL(req.url)
  if (req.method === "POST") {
    if (
      pathname !== "/api/remix" ||
      req.headers.get("origin") !== origin ||
      req.headers.get("content-type") !== "application/json"
    )
      return error(403)
    if (limited(req)) return error(429)
    const length = Number(req.headers.get("content-length"))
    if (!length || length > maxArchive) return error(413)
    let bytes
    try {
      const raw = await req.text()
      if (Buffer.byteLength(raw) > maxArchive) return error(413)
      const { steps, cover } = JSON.parse(raw)
      if (!isCover(cover)) return error(400)
      unpack(steps)
      bytes = gzipSync(JSON.stringify({ steps, cover }))
      if (bytes.length > 512 * 1024) return error(413)
    } catch {
      return error(400)
    }
    const id = randomBytes(12).toString("base64url")
    try {
      await store.put(id, bytes)
      return Response.json({ id }, { status: 201, headers: { "Cache-Control": "no-store" } })
    } catch {
      return error(503)
    }
  }
  if (req.method !== "GET" && req.method !== "HEAD") return error(405)
  const page = pathname.startsWith("/r/") ? pathname.slice(3) : searchParams.get("page")
  const cover = searchParams.get("cover")
  const id = page ?? cover ?? searchParams.get("id")
  if (!id || !linkId.test(id)) return error(404)
  const headers = new Headers({
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex",
    "Cache-Control": "public, max-age=3600, s-maxage=86400",
  })
  if (page) {
    headers.set("Content-Type", "text/html; charset=utf-8")
    return new Response(card(origin, id), { headers })
  }
  try {
    const bytes = await store.get(id)
    if (!bytes) return error(404)
    const record = JSON.parse(gunzipSync(bytes, { maxOutputLength: maxArchive }).toString())
    if (cover) {
      headers.set("Content-Type", "image/jpeg")
      return new Response(Buffer.from(record.cover, "base64"), { headers })
    }
    return Response.json(record.steps, { headers })
  } catch {
    return error(503)
  }
}
export default { fetch: (req: Request) => handle(req, blob) }
