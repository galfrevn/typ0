// Factory events are separate from the native ask stream.
export type StreamKind = "job" | "product" | "learning" | "operation"
export type FactoryEvent = Readonly<{
  v: 1
  project_id: string
  event_id: string
  stream_kind: StreamKind
  stream_id: string
  seq: number
  actor: string
  type: string
  at: number
  state: string
  reason: string
  payload_ref: string
  job_id?: string
  job_revision?: number
  attempt_id?: string
  description_ref?: string
}>

const states: Record<StreamKind, Record<string, string>> = {
  job: {
    "job.accepted": "queued",
    "attempt.leased": "preflight running",
    "attempt.progress": "preflight running verifying",
    "operation.selected": "preflight running",
    "operation.abstained": "preflight running waiting_input",
    "candidate.ready": "verifying",
    "evidence.stale": "queued paused verifying",
    "decision.required": "waiting_input",
    "decision.recorded": "queued paused",
    "verification.finished": "reviewable failed indeterminate",
    "delivery.recorded": "reviewable delivered",
    "job.paused": "paused",
    "job.resumed": "queued",
    "job.retried": "queued",
    "job.closed": "delivered failed cancelled superseded",
  },
  product: {
    "product.reviewed": "reviewed",
    "product.corrected": "corrected",
    "product.accepted": "accepted",
    "product.reverted": "reverted",
  },
  learning: {
    "learning.proposed": "proposed",
    "learning.approved": "approved",
    "learning.revoked": "revoked",
  },
  operation: {
    "operation.selected": "selected",
    "operation.abstained": "abstained",
    "candidate.ready": "verifying",
    "evidence.stale": "suspended",
    "verification.finished": "reviewable failed indeterminate",
  },
}
const required = "v project_id event_id stream_kind stream_id seq actor type at state reason payload_ref".split(" ")
const allowed = new Set([...required, "job_id", "job_revision", "attempt_id", "description_ref"])
const own = (obj: object, key: string) => Object.prototype.hasOwnProperty.call(obj, key)
const id = (value: unknown) => typeof value === "string" && /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(value)
const positive = (value: unknown) => typeof value === "number" && Number.isSafeInteger(value) && value > 0
const utf8 = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true })
export const MAX_EVENT = 4096

export class ProtocolError extends Error {
  readonly code: string
  constructor(code: string) { super(code); this.code = code }
}

function check(ok: unknown, code = "invalid"): asserts ok {
  if (!ok) throw new ProtocolError(code)
}

function validate(event: FactoryEvent): FactoryEvent {
  check(event && typeof event === "object" && own(event, "v") && positive(event.v))
  check(event.v === 1, "version")
  check(required.every(key => own(event, key)))
  for (const [key, value] of Object.entries(event)) {
    check(allowed.has(key))
    if (key === "seq" || key === "job_revision") check(positive(value))
    else if (key === "at") check(positive(value) || value === 0)
    else if (key !== "v") check(id(value))
  }
  check(own(event, "job_id") === own(event, "job_revision"))
  check(!own(event, "attempt_id") || own(event, "job_id"))
  check(own(states, event.stream_kind))
  const stream = states[event.stream_kind]
  check(own(stream, event.type) && stream[event.type].split(" ").includes(event.state))
  if (event.stream_kind === "job") check(event.stream_id === event.job_id)
  if (event.type.startsWith("attempt.")) check(own(event, "attempt_id"))
  return Object.freeze(event)
}

export function decode(line: Uint8Array): FactoryEvent {
  check(line instanceof Uint8Array)
  check(line.length <= MAX_EVENT, "limit")
  check(line.indexOf(10) === line.length - 1 && line.length > 0 && !line.includes(13))
  // Flat frames have one colon per key, including escaped spellings of duplicate keys.
  let event: FactoryEvent
  try {
    const text = utf8.decode(line.subarray(0, -1))
    const tokens = /[ \t]+|"(?:[^"\\]|\\.)*"|[0-9]+|[,{}:]/gy
    let fields = 0, objects = 0
    while (tokens.lastIndex < text.length) {
      const token = tokens.exec(text)
      check(token)
      if (token[0] === "{") check(++objects === 1)
      if (token[0] === ":") check(++fields <= allowed.size)
    }
    event = JSON.parse(text)
    check(objects === 1 && Object.keys(event).length === fields)
  } catch {
    throw new ProtocolError("invalid")
  }
  return validate(event)
}

export class Cursor {
  private last?: FactoryEvent
  private readonly projectId: string
  private readonly streamKind: StreamKind
  private readonly streamId: string

  constructor(projectId: string, streamKind: StreamKind, streamId: string, last?: FactoryEvent) {
    this.projectId = projectId
    this.streamKind = streamKind
    this.streamId = streamId
    check(id(projectId) && id(streamId) && id(streamKind) && own(states, streamKind))
    if (last !== undefined) {
      this.last = validate({ ...last })
      this.checkScope(this.last)
    }
  }

  private checkScope(event: FactoryEvent) {
    check(this.projectId === event.project_id && this.streamKind === event.stream_kind
      && this.streamId === event.stream_id, "scope")
  }

  accept(line: Uint8Array): FactoryEvent | null {
    const event = decode(line)
    this.checkScope(event)
    const last = this.last
    if (last) {
      if (event.seq === last.seq && [...allowed].every(key =>
        event[key as keyof FactoryEvent] === last[key as keyof FactoryEvent])) return null
      check(event.seq >= last.seq, "stale")
      check(event.seq !== last.seq && event.event_id !== last.event_id, "conflict")
    }
    check(event.seq === (last?.seq ?? 0) + 1, "gap")
    if (event.stream_kind === "job") {
      const next = event.type === "job.accepted"
      check(next || (last && last.type !== "job.closed"), "stale")
      check(event.job_revision === (last?.job_revision ?? 0) + Number(next), "stale")
    }
    this.last = event
    return event
  }
}
