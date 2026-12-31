import { Cursor, ProtocolError } from "./events.ts"
import type { FactoryEvent } from "./events.ts"

const PROTOCOL_VERSION = 1
const MAX_CONTROL_LINE = 65536
const MAX_PAGE = 128
const ID_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/
const TEXT_RE = /^[\p{L}\p{M}\p{N}\p{P}\p{S} \n\t]*$/u
const ACTIONS: ReadonlySet<string> = new Set(["create", "cancel", "follow"])
const ERROR_CODES: ReadonlySet<string> = new Set([
  "invalid", "limit", "version", "scope", "stale", "gap",
  "conflict", "denied", "expired", "unsupported", "indeterminate"
])
const ERROR_FIELDS: ReadonlySet<string> = new Set([
  "v", "project_id", "code", "current_revision", "cursor"
])
const CONTROL_FIELDS: Readonly<Record<ControlAction, readonly string[]>> = {
  create: [
    "v", "project_id", "action", "actor", "object_id", "idempotency_key",
    "expected_revision", "objective", "origin_ref", "selection"
  ],
  cancel: [
    "v", "project_id", "action", "actor", "object_id", "idempotency_key",
    "expected_revision"
  ],
  follow: ["v", "project_id", "action", "actor", "object_id", "cursor"]
}
const utf8Encoder = new TextEncoder()

export type ControlAction = "create" | "cancel" | "follow"
export type ErrorCode =
  | "invalid" | "limit" | "version" | "scope" | "stale" | "gap"
  | "conflict" | "denied" | "expired" | "unsupported" | "indeterminate"
export type Transport = (line: Uint8Array) => Promise<unknown>

export type ClientConfig = Readonly<{
  actor: string
  projectId: string
  allowlist: ReadonlyArray<ControlAction>
  transport: Transport
}>

export type CreateInput = Readonly<{
  objectId: string
  idempotencyKey: string
  objective: string
  originRef: string
  selection: string
}>

export type CancelInput = Readonly<{
  objectId: string
  idempotencyKey: string
  expectedRevision: number
}>

export type FollowInput = Readonly<{
  objectId: string
  cursor: number
}>

export type RejectionReceipt = Readonly<{
  ok: false
  action: ControlAction
  code: ErrorCode
  current_revision?: number
  cursor?: number
}>

export type AcceptedReceipt = Readonly<{
  ok: true
  action: "create" | "cancel"
  result: string
}>

export type ControlReceipt = AcceptedReceipt | RejectionReceipt

export type FollowReceipt = Readonly<{
  ok: true
  action: "follow"
  events: readonly FactoryEvent[]
  cursor: number
}>

export type FollowResult = FollowReceipt | RejectionReceipt

type Exchange =
  | Readonly<{ rejected: false; raw: unknown }>
  | Readonly<{ rejected: true; receipt: RejectionReceipt }>

type CursorState = Readonly<{ last?: FactoryEvent; seq: number }>

function hasOwn(obj: object, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(obj, key)
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return false
  const proto = Object.getPrototypeOf(value)
  return proto === Object.prototype || proto === null
}

function isAction(value: unknown): value is ControlAction {
  return typeof value === "string" && ACTIONS.has(value)
}

function isErrorCode(value: unknown): value is ErrorCode {
  return typeof value === "string" && ERROR_CODES.has(value)
}

function isId(value: unknown): value is string {
  return typeof value === "string" && ID_RE.test(value)
}

function isUint(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0
}

function isPositive(value: unknown): value is number {
  return isUint(value) && value > 0
}

function isText(value: unknown): value is string {
  if (typeof value !== "string") return false
  if ([...value].length > 8192 || value.trim().length === 0) return false
  return TEXT_RE.test(value)
}

function requireId(value: unknown): string {
  if (!isId(value)) throw new ProtocolError("invalid")
  return value
}

function requireUint(value: unknown): number {
  if (!isUint(value)) throw new ProtocolError("invalid")
  return value
}

function requirePositive(value: unknown): number {
  if (!isPositive(value)) throw new ProtocolError("invalid")
  return value
}

function requireText(value: unknown): string {
  if (!isText(value)) throw new ProtocolError("invalid")
  return value
}

function field(input: unknown, key: string): unknown {
  if (input === null || typeof input !== "object" || Array.isArray(input)) {
    throw new ProtocolError("invalid")
  }
  if (!hasOwn(input, key)) throw new ProtocolError("invalid")
  return (input as Record<string, unknown>)[key]
}

function encodeLine(value: Record<string, unknown>): Uint8Array {
  let text: string
  try {
    const encoded = JSON.stringify(value)
    if (typeof encoded !== "string") throw new Error("json")
    text = encoded
  } catch {
    throw new ProtocolError("invalid")
  }
  return utf8Encoder.encode(text + "\n")
}

function encodeControl(record: Record<string, unknown>): Uint8Array {
  const line = encodeLine(record)
  if (line.length > MAX_CONTROL_LINE) throw new ProtocolError("limit")
  return line
}

function assertControlShape(action: ControlAction, record: Record<string, unknown>): void {
  if (record.action !== action) throw new ProtocolError("invalid")
  const expected = CONTROL_FIELDS[action]
  if (Object.keys(record).length !== expected.length) throw new ProtocolError("invalid")
  for (const key of expected) {
    if (!hasOwn(record, key)) throw new ProtocolError("invalid")
  }
}

function assertRequestVersion(record: Record<string, unknown>): void {
  const v = record.v
  if (!isPositive(v)) throw new ProtocolError("invalid")
  if (v !== PROTOCOL_VERSION) throw new ProtocolError("version")
}

export class ControlClient {
  #actor: string
  #projectId: string
  #allowed: ReadonlySet<ControlAction>
  #transport: Transport
  #cursors: Map<string, CursorState>

  constructor(config: ClientConfig) {
    if (config === null || typeof config !== "object" || Array.isArray(config)) {
      throw new ProtocolError("invalid")
    }
    const actor = requireId(config.actor)
    const projectId = requireId(config.projectId)
    if (!Array.isArray(config.allowlist)) throw new ProtocolError("invalid")
    const allowed = new Set<ControlAction>()
    for (const action of config.allowlist) {
      if (!isAction(action)) throw new ProtocolError("unsupported")
      allowed.add(action)
    }
    if (typeof config.transport !== "function") throw new ProtocolError("invalid")
    this.#actor = actor
    this.#projectId = projectId
    this.#allowed = allowed
    this.#transport = config.transport
    this.#cursors = new Map()
  }

  async create(input: CreateInput): Promise<ControlReceipt> {
    this.#guard("create")
    const record: Record<string, unknown> = {
      v: PROTOCOL_VERSION,
      project_id: this.#projectId,
      action: "create",
      actor: this.#actor,
      object_id: requireId(field(input, "objectId")),
      idempotency_key: requireId(field(input, "idempotencyKey")),
      expected_revision: 0,
      objective: requireText(field(input, "objective")),
      origin_ref: requireId(field(input, "originRef")),
      selection: requireId(field(input, "selection"))
    }
    return this.#mutation("create", record)
  }

  async cancel(input: CancelInput): Promise<ControlReceipt> {
    this.#guard("cancel")
    const record: Record<string, unknown> = {
      v: PROTOCOL_VERSION,
      project_id: this.#projectId,
      action: "cancel",
      actor: this.#actor,
      object_id: requireId(field(input, "objectId")),
      idempotency_key: requireId(field(input, "idempotencyKey")),
      expected_revision: requirePositive(field(input, "expectedRevision"))
    }
    return this.#mutation("cancel", record)
  }

  async follow(input: FollowInput): Promise<FollowResult> {
    this.#guard("follow")
    const objectId = requireId(field(input, "objectId"))
    const requested = requireUint(field(input, "cursor"))
    const initial = this.#cursors.get(objectId)
    const initialSeq = initial?.seq ?? 0
    if (requested !== initialSeq) {
      throw new ProtocolError(requested < initialSeq ? "stale" : "gap")
    }
    const record: Record<string, unknown> = {
      v: PROTOCOL_VERSION,
      project_id: this.#projectId,
      action: "follow",
      actor: this.#actor,
      object_id: objectId,
      cursor: requested
    }
    const exchange = await this.#send("follow", record)
    if (exchange.rejected) return exchange.receipt

    const raw = exchange.raw
    if (!isPlainRecord(raw)) throw new ProtocolError("invalid")
    if (hasOwn(raw, "code")) return this.#rejection("follow", raw)
    if (Object.keys(raw).length !== 2 || !hasOwn(raw, "events") || !hasOwn(raw, "cursor")) {
      throw new ProtocolError("invalid")
    }
    if (!Array.isArray(raw.events)) throw new ProtocolError("invalid")
    const declaredCursor = requireUint(raw.cursor)
    const page = raw.events
    if (page.length > MAX_PAGE) throw new ProtocolError("limit")

    const current = this.#cursors.get(objectId)
    const currentSeq = current?.seq ?? 0
    if (currentSeq !== requested) {
      throw new ProtocolError(currentSeq > requested ? "stale" : "gap")
    }

    const temp = new Cursor(this.#projectId, "job", objectId, current?.last)
    let last = current?.last
    const accepted: FactoryEvent[] = []
    for (const item of page) {
      if (!isPlainRecord(item)) throw new ProtocolError("invalid")
      const event = temp.accept(encodeLine(item))
      if (event !== null) {
        last = event
        accepted.push(event)
      }
    }
    const nextSeq = last?.seq ?? 0
    if (declaredCursor !== nextSeq) throw new ProtocolError("conflict")
    if (accepted.length > 0) {
      this.#cursors.set(objectId, Object.freeze({ last, seq: nextSeq }))
    }
    return Object.freeze({
      ok: true,
      action: "follow",
      events: Object.freeze(accepted),
      cursor: nextSeq
    })
  }

  #guard(action: ControlAction): void {
    if (!this.#allowed.has(action)) throw new ProtocolError("denied")
  }

  async #mutation(action: "create" | "cancel", record: Record<string, unknown>): Promise<ControlReceipt> {
    const exchange = await this.#send(action, record)
    if (exchange.rejected) return exchange.receipt
    const raw = exchange.raw
    if (typeof raw === "string") {
      if (!isId(raw)) throw new ProtocolError("invalid")
      return Object.freeze({ ok: true, action, result: raw })
    }
    if (!isPlainRecord(raw)) throw new ProtocolError("invalid")
    return this.#rejection(action, raw)
  }

  async #send(action: ControlAction, record: Record<string, unknown>): Promise<Exchange> {
    assertControlShape(action, record)
    assertRequestVersion(record)
    const line = encodeControl(record)
    let raw: unknown
    try {
      raw = await this.#transport(line)
    } catch {
      const receipt: RejectionReceipt = Object.freeze({
        ok: false,
        action,
        code: "indeterminate"
      })
      return { rejected: true, receipt }
    }
    return { rejected: false, raw }
  }

  #rejection(action: ControlAction, raw: Record<string, unknown>): RejectionReceipt {
    for (const key of Object.keys(raw)) {
      if (!ERROR_FIELDS.has(key)) throw new ProtocolError("invalid")
    }
    if (!hasOwn(raw, "v") || !isPositive(raw.v)) throw new ProtocolError("invalid")
    if (raw.v !== PROTOCOL_VERSION) throw new ProtocolError("version")
    if (!isId(raw.project_id)) throw new ProtocolError("invalid")
    if (raw.project_id !== this.#projectId) throw new ProtocolError("scope")
    if (!hasOwn(raw, "code") || !isErrorCode(raw.code)) throw new ProtocolError("invalid")
    if (hasOwn(raw, "current_revision") && !isUint(raw.current_revision)) {
      throw new ProtocolError("invalid")
    }
    if (hasOwn(raw, "cursor") && !isUint(raw.cursor)) {
      throw new ProtocolError("invalid")
    }
    const receipt: {
      ok: false
      action: ControlAction
      code: ErrorCode
      current_revision?: number
      cursor?: number
    } = { ok: false, action, code: raw.code }
    if (hasOwn(raw, "current_revision")) receipt.current_revision = raw.current_revision as number
    if (hasOwn(raw, "cursor")) receipt.cursor = raw.cursor as number
    return Object.freeze(receipt)
  }
}
