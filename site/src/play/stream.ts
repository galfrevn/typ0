export type CodePreview = {
  path: string
  tool: "edit" | "write"
  before: string
  after: string
}

export type AgentUsage = {
  calls: number
  tokens: number | null
  usd: number | null
  estimated: boolean
  elapsedMs: number
}

export function usageLabel({ tokens, usd, estimated, elapsedMs }: AgentUsage) {
  const parts = [(elapsedMs / 1000).toFixed(1) + "s"]
  if (tokens !== null) parts.push(tokens.toLocaleString("en-US") + " tokens")
  if (usd === null) parts.push("cost unavailable")
  else {
    const price = usd > 0 && usd < 0.0001 ? "<$0.0001" : "$" + usd.toFixed(4)
    parts.push((estimated ? "~" : "") + price)
  }
  return parts.join(" · ")
}

type Receipt = Pick<AgentUsage, "tokens" | "usd" | "estimated">
type Usage = {
  total_tokens?: unknown
  prompt_tokens?: unknown
  completion_tokens?: unknown
  cost?: unknown
  market_cost?: unknown
}
type Metadata = { gatewayCost?: unknown; cost?: unknown; surchargeCost?: unknown; marketCost?: unknown }

function amount(value: unknown) {
  if (typeof value === "string" && value.trim()) value = Number(value)
  return typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null
}

// A provider may put usage after finish_reason, or repeat it on a second finish event.
export function meter(onUsage?: (value: AgentUsage) => void) {
  const start = performance.now()
  const receipts: Receipt[] = []
  function total(): AgentUsage {
    let tokens: number | null = 0
    let usd: number | null = 0
    for (const r of receipts) {
      tokens = tokens === null || r.tokens === null ? null : tokens + r.tokens
      usd = usd === null || r.usd === null ? null : usd + r.usd
    }
    return {
      calls: receipts.length,
      tokens,
      usd,
      estimated: usd !== null && receipts.some((r) => r.estimated),
      elapsedMs: performance.now() - start,
    }
  }
  function open() {
    const receipt: Receipt = { tokens: null, usd: null, estimated: false }
    receipts.push(receipt)
    let priority = 0
    return (usage?: Usage, gateway?: Metadata) => {
      if (!usage && !gateway) return
      const input = amount(usage?.prompt_tokens)
      const output = amount(usage?.completion_tokens)
      const tokens = amount(usage?.total_tokens) ?? (input !== null && output !== null ? input + output : null)
      if (tokens !== null && Number.isSafeInteger(tokens)) receipt.tokens = tokens
      const charge = amount(gateway?.gatewayCost)
      const cost = amount(gateway?.cost) ?? amount(usage?.cost)
      const market = amount(gateway?.marketCost) ?? amount(usage?.market_cost)
      const surcharge = amount(gateway?.surchargeCost)
      const rank = charge !== null ? 4 : cost !== null ? (surcharge !== null ? 3 : 2) : market !== null ? 1 : 0
      if (rank && rank >= priority) {
        priority = rank
        receipt.usd = charge ?? (cost ?? market!) + (surcharge ?? 0)
        receipt.estimated = rank === 1
      }
    }
  }
  return { open, total, report: () => onUsage?.(total()) }
}

// Decode only tool string fields, including JSON escapes split across SSE packets.
export function toolReader(
  tool: string,
  prefix: string,
  status: (message: string) => void,
  preview?: (value: CodePreview) => void,
) {
  let field = "",
    key = "",
    path = "",
    before = "",
    after = "",
    escape = ""
  let quoted = false,
    hasPath = false,
    nextEdit = false
  return (delta: string) => {
    if (hasPath && (!preview || (tool !== "edit" && tool !== "write"))) return
    let changed = false
    const data = escape + delta
    escape = ""
    for (let i = 0; i < data.length; i++) {
      let c = data[i]
      if (!quoted) {
        if (c === ":") field = key
        else if (c === '"') {
          quoted = true
          key = ""
          if (nextEdit && (field === "old_text" || field === "new_text")) {
            before = after = ""
            nextEdit = false
          }
        } else if (c === "{" || c === "," || c === "[") {
          field = ""
          if (c === "{") nextEdit = true
        }
        continue
      }
      if (c === '"') {
        quoted = false
        if (field === "path") {
          path = path.startsWith(prefix) ? path.slice(prefix.length) : path.replace(/^\.\//, "")
          path = path.replace(/[\x00-\x1f\x7f]/g, "").slice(0, 180)
          hasPath = changed = true
          status(tool + " " + path + "…")
        }
        field = ""
        continue
      }
      if (c === "\\") {
        const end = i + (data[i + 1] === "u" ? 6 : 2)
        if (end > data.length) {
          escape = data.slice(i)
          break
        }
        try {
          c = JSON.parse('"' + data.slice(i, end) + '"')
        } catch {
          return
        }
        i = end - 1
      }
      if (!field && key.length < 32) key += c
      else if (field === "path" && path.length < 256) path += c
      else if (field === "old_text") {
        before += c
        changed = true
      } else if (field === "new_text" || field === "content") {
        after += c
        changed = true
      }
    }
    before = before.slice(-4096)
    after = after.slice(-4096)
    if (changed && (before || after) && (tool === "edit" || tool === "write"))
      preview?.({ tool, path: hasPath ? path : "", before, after })
  }
}
