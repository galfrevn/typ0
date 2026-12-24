// Serves dist/ with the headers from vercel.json, so the content policy is tested here too.
const rules = (await Bun.file("vercel.json").json()).headers as { source: string; headers: { key: string; value: string }[] }[]
const server = Bun.serve({
  port: Number(process.env.PORT ?? 4173), hostname: "127.0.0.1",
  async fetch(req) {
    const path = new URL(req.url).pathname
    const headers = Object.fromEntries(rules.filter(r => new RegExp(`^${r.source}$`).test(path)).flatMap(r => r.headers.map(h => [h.key, h.value])))
    const file = Bun.file("dist" + (path.endsWith("/") ? path + "index.html" : path))
    return await file.exists() ? new Response(file, { headers }) : new Response("not found\n", { status: 404 })
  },
})
console.log(server.url.href)
export {}
