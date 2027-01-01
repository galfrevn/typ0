import { DurableObject, WorkerEntrypoint } from "cloudflare:workers"

const host = "10.33.0.7"
const proxy = "http://" + host + "/v1/chat/completions"
const runner = env => env.RUNNER.getByName("workspace")
const tools = [
  ["start", "Run an isolated repair on the deployed revision. Returns a job ID.", ["revision", "task"]],
  ["status", "Check whether a repair has finished.", ["id"]],
  ["cancel", "Cancel a queued or running repair.", ["id"]],
  ["result", "Retrieve the unified diff for review. Never applies it.", ["id"]],
].map(([name, description, required]) => ({
  name, description,
  inputSchema: {
    type: "object", required, additionalProperties: false,
    properties: Object.fromEntries(required.map(key => [key, { type: "string" }])),
  },
}))

async function bounded(stream, limit) {
  const reader = stream.getReader()
  const decoder = new TextDecoder("utf-8", { fatal: true })
  let text = ""
  for (;;) {
    const { value, done } = await reader.read()
    if (done) return text + decoder.decode()
    limit -= value.byteLength
    if (limit < 0) {
      await reader.cancel()
      throw new Error("Output too large")
    }
    text += decoder.decode(value, { stream: true })
  }
}

function authorized(request, token) {
  if (!token || token.length < 32) return false
  const encoder = new TextEncoder()
  const expected = encoder.encode("Bearer " + token)
  const actual = encoder.encode(request.headers.get("authorization") || "")
  return expected.length === actual.length && crypto.subtle.timingSafeEqual(expected, actual)
}

export default {
  async fetch(request, env) {
    if (new URL(request.url).pathname !== "/mcp") return new Response(null, { status: 404 })
    if (request.headers.has("origin")) return new Response(null, { status: 403 })
    if (!authorized(request, env.MCP_TOKEN)) {
      return new Response(null, { status: 401, headers: { "WWW-Authenticate": "Bearer" } })
    }
    if (request.method !== "POST") return new Response(null, { status: 405, headers: { Allow: "POST" } })
    let call, id = null
    const reply = (payload, status = 200) => Response.json({ jsonrpc: "2.0", id, ...payload },
      { status, headers: { "Cache-Control": "no-store" } })
    const error = (code, message, status) => reply({ error: { code, message } }, status)
    try { call = JSON.parse(await bounded(request.body, 16384)) }
    catch { return error(-32700, "Expected a JSON request up to 16 KiB", 400) }
    if (call?.jsonrpc !== "2.0" || typeof call.method !== "string") return error(-32600, "Invalid request", 400)
    if (!("id" in call)) return new Response(null, { status: 202 })
    if (typeof call.id !== "string" && !Number.isSafeInteger(call.id)) return error(-32600, "Invalid ID", 400)
    id = call.id
    const { method, params } = call
    const version = request.headers.get("mcp-protocol-version")
    const serverInfo = { name: "repair", version: "1" }
    const capabilities = { tools: {} }
    if (version && version !== "2025-06-18" && version !== "2026-07-28") {
      return error(-32600, "Unsupported MCP version", 400)
    }
    if (method === "server/discover") return reply({ result: {
      supportedVersions: ["2026-07-28"], capabilities, ttlMs: 0, cacheScope: "private",
      _meta: { "io.modelcontextprotocol/serverInfo": serverInfo },
    } })
    if (method === "initialize") return reply({ result: { protocolVersion: "2025-06-18", serverInfo, capabilities } })
    if (method === "ping") return reply({ result: {} })
    if (method === "tools/list") return reply({ result: { tools } })
    if (method !== "tools/call") return error(-32601, "Unknown method")
    const tool = tools.find(t => t.name === params?.name)
    const args = params?.arguments
    if (!tool || !args || Object.keys(args).length !== tool.inputSchema.required.length ||
        tool.inputSchema.required.some(k => typeof args[k] !== "string" || !args[k].trim() || args[k].includes("\0"))) {
      return error(-32602, "Invalid tool or arguments")
    }
    if (tool.name === "start" && (!/^[0-9a-f]{40}$/.test(args.revision) || args.task.length > 4096)) {
      return error(-32602, "Supply the full commit SHA and a task of at most 4096 characters")
    }
    try {
      const data = await runner(env).runTool(tool.name, args)
      return reply({ result: { isError: !!data.error, content: [{ type: "text", text: JSON.stringify(data) }] } })
    } catch { return error(-32603, "Runner unavailable") }
  },
}

// Keep the inference token outside the container.
export class Inference extends WorkerEntrypoint {
  async fetch(request) {
    if (request.method !== "POST" || request.url !== proxy) return new Response(null, { status: 403 })
    const { ACCOUNT, MODEL, AI_TOKEN } = this.env
    let input
    try { input = JSON.parse(await bounded(request.body, 512 * 1024)) }
    catch { return new Response(null, { status: 400 }) }
    if (input?.model !== MODEL || !Array.isArray(input.messages)) return new Response(null, { status: 400 })
    if (!await runner(this.env).reserve(this.ctx.props.id)) return new Response(null, { status: 403 })
    const url = "https://api.cloudflare.com/client/v4/accounts/" + ACCOUNT + "/ai/v1/chat/completions"
    const upstream = await fetch(url, {
      method: "POST", redirect: "manual",
      headers: { Authorization: "Bearer " + AI_TOKEN, "Content-Type": "application/json" },
      body: JSON.stringify({ model: MODEL, stream: true, max_tokens: 4096, messages: input.messages, tools: input.tools }),
    })
    if (!upstream.ok) return new Response("Inference failed", { status: upstream.status >= 400 ? upstream.status : 502 })
    return new Response(upstream.body, { headers: { "Content-Type": "text/event-stream" } })
  }
}

function summary(job) {
  const { id, status, revision, requests, exitCode } = job
  return { id, status, revision, requests, exitCode }
}

export class Runner extends DurableObject {
  async #destroy(id) {
    const box = this.ctx.container
    if (!box.running) return true
    try {
      await box.destroy()
      if (!box.running) return true
    } catch {}
    const { kv } = this.ctx.storage
    const job = kv.get("job")
    if (job?.id === id) {
      const now = Date.now()
      const retries = job.retries ?? 0, next = retries < 6 ? retries + 1 : 6
      kv.put("job", job.status === "expired" || now >= job.expires
        ? { id: job.id, status: "expired", expires: job.expires, retries: next }
        : { ...job, finishing: true, retries: next })
      if (retries < 6) {
        const at = now < job.expires && now + 5000 >= job.expires ? job.expires : now + 5000
        await this.ctx.storage.setAlarm(at)
      } else if (now < job.expires) await this.ctx.storage.setAlarm(job.expires)
    }
    return false
  }

  async runTool(name, args) {
    const { kv } = this.ctx.storage
    const box = this.ctx.container
    let current = kv.get("job")
    if (current && Date.now() >= current.expires) {
      if (!box.running) { kv.delete("job"); current = undefined }
      else {
        const retries = current.retries ?? 0
        if (current.status !== "expired") {
          kv.put("job", { id: current.id, status: "expired", expires: current.expires, retries })
          if (retries < 6) await this.ctx.storage.setAlarm(Date.now())
        }
        return { error: "Unknown or expired repair" }
      }
    }
    if (name === "start") {
      const { ACCOUNT, MODEL, CHECK, AI_TOKEN } = this.env
      if (!/^[0-9a-f]{32}$/.test(ACCOUNT) || !MODEL?.startsWith("@cf/") || !CHECK || !AI_TOKEN) {
        return { error: "Missing runner configuration" }
      }
      const image = this.ctx.container.images.base
      if (current && ["queued", "running", "done"].includes(current.status) &&
          current.revision === args.revision && current.task === args.task &&
          current.model === MODEL && current.check === CHECK && current.image === image) return summary(current)
      if (current && ["queued", "running"].includes(current.status)) return { error: "Runner busy" }
      if (box.running) return { error: "Runner busy" }
      const job = { id: crypto.randomUUID(), status: "queued", revision: args.revision, task: args.task,
        model: MODEL, check: CHECK, image, requests: 0, expires: Date.now() + 86400000 }
      kv.put("job", job)
      await this.ctx.storage.setAlarm(Date.now())
      return summary(job)
    }
    if (!current || args.id !== current.id) return { error: "Unknown or expired repair" }
    if (name === "cancel" && ["queued", "running"].includes(current.status)) {
      current.status = "cancelled"
      kv.put("job", current)
      if (!current.finishing && !(await this.#destroy(current.id))) {
        throw new Error("Cancel failed")
      }
    }
    if (name === "result" && current.status === "done") return { ...summary(current), patch: current.patch }
    return summary(current)
  }

  reserve(id) {
    const { kv } = this.ctx.storage
    const job = kv.get("job")
    if (!job || job.id !== id || Date.now() >= job.expires || job.status !== "running" || job.finishing || job.requests >= 20) return false
    job.requests++
    kv.put("job", job)
    return true
  }

  async alarm() {
    const { kv } = this.ctx.storage
    const box = this.ctx.container
    const job = kv.get("job")
    if (!job) return
    const now = Date.now()
    if (job.status === "expired" || now >= job.expires) {
      const retries = job.retries ?? 0
      if (box.running) {
        if (job.status !== "expired") kv.put("job", { id: job.id, status: "expired", expires: job.expires, retries })
        if (retries >= 6 || !(await this.#destroy(job.id))) return
      }
      if (kv.get("job")?.id === job.id) kv.delete("job")
      return
    }
    // A retried alarm must never repeat an interrupted run.
    if (job.status !== "queued") {
      if (job.status === "running") kv.put("job", { ...job, finishing: true })
      if (!(await this.#destroy(job.id))) return
      const current = kv.get("job")
      if (current?.id !== job.id) return
      if (current.status === "running") kv.put("job", { ...current, status: "failed", finishing: false })
      await this.ctx.storage.setAlarm(job.expires)
      return
    }
    job.status = "running"
    kv.put("job", job)
    await this.ctx.storage.setAlarm(Date.now() + 420000)
    const active = () => {
      const now = kv.get("job")
      return now?.id === job.id && now.status === "running" && !now.finishing && Date.now() < now.expires
    }
    let result
    if (active() && !(await this.#destroy(job.id))) return
    try {
      if (!active()) return
      if (job.image !== box.images.base || job.model !== this.env.MODEL || job.check !== this.env.CHECK) {
        throw new Error("Deployment changed")
      }
      await box.interceptOutboundHttp(host, this.ctx.exports.Inference({ props: { id: job.id } }))
      if (!active()) return
      box.start({ image: job.image, enableInternet: false, entrypoint: ["sleep", "360"] })
      const revision = await (await box.exec(["cat", "/revision"])).output()
      if (revision.exitCode || new TextDecoder().decode(revision.stdout).trim() !== job.revision) {
        throw new Error("Revision mismatch")
      }
      if (!active()) return
      const cmd = ["/usr/local/bin/agent", "race", "--prove", "-n", "1", "--max-time", "5m", "--max-cost", "1",
                   "--model", "remote/" + job.model, "--check", job.check, "--", job.task]
      const proc = await box.exec(cmd, { cwd: "/project", env: { HOME: "/home/runner" }, stderr: "ignore" })
      const [patch, exitCode] = await Promise.all([bounded(proc.stdout, 65536), proc.exitCode])
      if (!active()) return
      result = exitCode === 0 && patch.startsWith("diff --git ")
        ? { status: "done", patch, exitCode: 0 }
        : { status: "failed", exitCode }
    } catch {
      result = { status: "failed" }
    } finally {
      const before = kv.get("job")
      if (before?.id !== job.id) return
      if (before.finishing) return
      if (before.status === "running") kv.put("job", { ...before, finishing: true })
      if (!(await this.#destroy(job.id))) return
      const current = kv.get("job")
      if (current?.id !== job.id) return
      const now = Date.now()
      if (current.status === "running" && now < current.expires) {
        kv.put("job", { ...current, ...(result ?? { status: "failed" }), finishing: false })
      } else if (now >= current.expires) {
        kv.delete("job")
      }
      if (now < current.expires) await this.ctx.storage.setAlarm(current.expires)
    }
  }
}
