// Serves dist/ with the headers from vercel.json, so the content policy is tested here too.
import { mkdir, writeFile } from "node:fs/promises"
import { handle } from "./api/remix"

const folder = ".vercel/sonar-local"
const local = {
  async put(id: string, bytes: Uint8Array) {
    await mkdir(folder, {recursive:true})
    await writeFile(folder + "/" + id, bytes, {flag:"wx", mode:0o600})
  },
  async get(id: string) {
    const file = Bun.file(folder + "/" + id)
    return await file.exists() ? file.bytes() : null
  },
}
const { headers: rules, redirects } = await Bun.file("vercel.json").json() as {
  headers: { source: string; headers: { key: string; value: string }[] }[]
  redirects: { source: string; destination: string; permanent: boolean }[]
}
const routes = redirects.map(rule => ({ ...rule, pattern: new URLPattern({ pathname: rule.source }) }))
const server = Bun.serve({
  port: Number(process.env.PORT ?? 4173), hostname: "127.0.0.1",
  async fetch(req) {
    const url = new URL(req.url)
    const path = url.pathname
    for (const redirect of routes) {
      const match = redirect.pattern.exec({ pathname: path })
      if (!match) continue
      url.pathname = redirect.destination.replace(/:(\w+)/g, (_, key) => match.pathname.groups[key]!)
      return Response.redirect(url, redirect.permanent ? 308 : 307)
    }
    const headers = Object.fromEntries(rules.filter(r => new RegExp(`^${r.source}$`).test(path)).flatMap(r => r.headers.map(h => [h.key, h.value])))
    if (path === "/api/remix" || path.startsWith("/r/")) {
      const response = await handle(req, local)
      for (const [name,value] of Object.entries(headers)) response.headers.set(name,value)
      return response
    }
    const directory = path.endsWith("/") || path === "/play/embed"
    const file = Bun.file("dist" + (directory ? path.replace(/\/?$/, "/index.html") : path))
    return await file.exists() ? new Response(file, { headers }) : new Response("not found\n", { status: 404 })
  },
})
console.log(server.url.href)
export {}
