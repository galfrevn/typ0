type Sample = "tab" | "copy" | "tick"
type SfxKind = Sample | "link" | "ruby" | "power" | "release"

const BANK = 4

interface BloodSfxWasm {
  memory: WebAssembly.Memory
  blood_alloc: (size: number, align: number) => number
  blood_free: (ptr: number, size: number) => void
  blood_sfx_render: (ptr: number, len: number, sr: number, kindBank: number, pitch: number, seed: number) => number
}

const KIND_ID: Record<Sample, number> = { tab: 0, copy: 1, tick: 3 }
const KIND_SEC: Record<Sample, number> = { tab: 0.078, copy: 0.142, tick: 0.056 }
const BASS_PEAK: Record<Sample, number> = { tab: 0.125, copy: 0.15, tick: 0.08 }

const SYNTH_PITCHES = [0.8909, 1.0, 1.1225, 1.1892, 1.3348, 1.4983, 1.0, 1.1892] as const
const SEEDS = [0.4173, 0.2917, 0.6341, 0.7823, 0.3519, 0.5629, 0.8191, 0.2387] as const

let wasmPromise: Promise<BloodSfxWasm | null> | null = null
let wasmReady: BloodSfxWasm | null = null
let ctx: AudioContext | null = null
const cache = new Map<string, AudioBuffer>()
const lastByKind: Partial<Record<SfxKind, number>> = {}
let rr = 0

function reducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true
}

function ensureWasm(): Promise<BloodSfxWasm | null> {
  if (wasmReady) return Promise.resolve(wasmReady)
  if (!wasmPromise) {
    wasmPromise = (async () => {
      try {
        const res = await fetch("./wasm/blood_sfx.wasm")
        if (!res.ok) return null
        const { instance } = await WebAssembly.instantiateStreaming(res, {})
        const exp = instance.exports as unknown as BloodSfxWasm
        if (typeof exp.blood_sfx_render !== "function") return null
        wasmReady = exp
        return exp
      } catch {
        return null
      }
    })()
  }
  return wasmPromise
}

function ensureCtx(): AudioContext | null {
  if (typeof window === "undefined") return null
  if (!ctx) {
    const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!Ctor) return null
    try { ctx = new Ctor() } catch { return null }
  }
  return ctx
}

function bufferFor(w: BloodSfxWasm, ac: AudioContext, kind: Sample, variant: number): AudioBuffer {
  const key = `${kind}:${variant}`
  const hit = cache.get(key)
  if (hit) return hit
  const sr = ac.sampleRate || 48000
  const frames = Math.max(256, Math.round(sr * KIND_SEC[kind]))
  const bytes = frames * 4
  const ptr = w.blood_alloc(bytes, 4)
  const pitch = SYNTH_PITCHES[variant % SYNTH_PITCHES.length]!
  w.blood_sfx_render(ptr, frames, sr, (BANK << 3) | KIND_ID[kind], pitch, SEEDS[variant % SEEDS.length]!)
  const raw = new Float32Array(w.memory.buffer, ptr, frames)
  let maxAbs = 0
  for (let i = 0; i < frames; i++) {
    const a = Math.abs(raw[i]!)
    if (a > maxAbs) maxAbs = a
  }
  const targetPeak = BASS_PEAK[kind]
  const scale = maxAbs > 1e-5 ? targetPeak / maxAbs : 1
  const pcm = new Float32Array(frames)
  for (let i = 0; i < frames; i++) pcm[i] = raw[i]! * scale
  w.blood_free(ptr, bytes)
  const buf = ac.createBuffer(1, frames, sr)
  buf.copyToChannel(pcm, 0)
  cache.set(key, buf)
  return buf
}

function fire(w: BloodSfxWasm, ac: AudioContext, kind: Sample, variant: number) {
  const start = () => {
    const buf = bufferFor(w, ac, kind, variant)
    const src = ac.createBufferSource()
    src.buffer = buf
    src.connect(ac.destination)
    src.start()
  }
  if (ac.state === "suspended") {
    void ac.resume().then(start).catch(() => {})
  } else {
    start()
  }
}

// A short burst through a resonant filter gives the switch a physical click.
let air: AudioBuffer | undefined
export function friction(ac: AudioContext, output: AudioNode, hz: number, q: number) {
  if (!air) {
    air = ac.createBuffer(1, ac.sampleRate, ac.sampleRate)
    const data = air.getChannelData(0)
    for (let i=0; i<data.length; i++) data[i] = Math.random()*2-1
  }
  const source = ac.createBufferSource(), filter = ac.createBiquadFilter(), gain = ac.createGain()
  source.buffer = air
  source.loop = true
  filter.type = "bandpass"
  filter.frequency.value = hz
  filter.Q.value = q
  gain.gain.value = 0
  source.connect(filter).connect(gain).connect(output)
  return {source, frequency:filter.frequency, level:gain.gain}
}

function tap(ac: AudioContext, hz: number, q: number, peak: number, duration: number, delay = 0) {
  const {source, level} = friction(ac, ac.destination, hz, q)
  const at = ac.currentTime + delay
  level.setValueAtTime(0, at)
  level.linearRampToValueAtTime(peak, at+.002)
  level.exponentialRampToValueAtTime(.0001, at+duration)
  source.start(at, Math.random())
  source.stop(at+duration)
}

export function soundContext() {
  return reducedMotion() ? null : ensureCtx()
}

export function playSfx(kind: SfxKind): void {
  if (typeof window === "undefined" || reducedMotion()) return
  const now = performance.now()
  if (now - (lastByKind[kind] ?? 0) < (kind === "tick" ? 60 : 16)) return
  lastByKind[kind] = now
  const ac = ensureCtx()
  if (!ac) return
  // Safari and iOS only start audio inside the gesture that asked for it: resume now, before
  // the wasm module resolves, so the first click of a visit is never swallowed.
  if (ac.state !== "running") void ac.resume().catch(() => {})
  switch (kind) {
    case "power":
      tap(ac, 286, 2.2, 1.8, .155)
      tap(ac, 1800, 1.4, .45, .041)
      tap(ac, 760, 3, .72, .083, .023)
      return
    case "release":
      tap(ac, 1230, 2.4, .58, .052)
      tap(ac, 425, 3.6, 1.04, .11, .014)
      return
    case "ruby":
      tap(ac, 2710, 24, .64, .17)
      tap(ac, 1690, 18, .53, .19, .024)
      return
    case "link":
      tap(ac, 1120, 1.3, .34, .05)
      return
    case "copy":
      tap(ac, 3100, .8, .15, .11, .044)
      break
  }
  const variant = ++rr & 7
  if (wasmReady) {
    fire(wasmReady, ac, kind, variant)
    return
  }
  void ensureWasm().then(w => { if (w) fire(w, ac, kind, variant) })
}

export function clicks() {
  document.addEventListener("click", e => {
    if (!(e.target instanceof Element)) return
    const hit = e.target.closest("button,a")
    if (!hit || hit.closest(".bs-command,.power,:disabled")) return
    if (hit.matches(".heart,.repo-link")) playSfx("ruby")
    else if (hit.closest("#field,#limits")) playSfx("tick")
    else playSfx(hit.matches("[role=tab]") ? "tab" : "link")
  })
}
