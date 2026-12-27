import { bottom, type Dive } from "./dive"

declare global {
  interface Window {
    samples: Record<string, ArrayBuffer>
    resumeDive?: string
  }
}
type Clip = "water" | "breath" | "hull"
type Voice = { rate: AudioParam; level: AudioParam; pan: AudioParam; cutoff: AudioParam }
let ctx: AudioContext | undefined, bus: GainNode
let sea: Voice | undefined, air: Voice | undefined, wakeTrail: Voice | undefined
const clips = new Map<Clip, AudioBuffer>()
let waiting = false,
  muted = false,
  still = false,
  lastWarning = -10,
  lastStrike = -10,
  lastMix = -1,
  lastHull = -10,
  lastCall = -10,
  depth = 0,
  echo = 0

function play(name: Clip, rate: number, level: number, pan = 0, loop = false, offset = 0, delay = 0) {
  const buffer = clips.get(name)
  if (!ctx || !buffer || (!loop && (muted || still))) return
  const s = ctx.createBufferSource(),
    g = ctx.createGain(),
    tone = ctx.createBiquadFilter(),
    direction = ctx.createStereoPanner()
  s.buffer = buffer
  s.playbackRate.value = rate
  s.loop = loop
  g.gain.value = level
  tone.type = "lowpass"
  tone.frequency.value = 14000
  tone.Q.value = -3
  direction.pan.value = Math.max(-1, Math.min(1, pan))
  s.connect(tone).connect(g).connect(direction).connect(bus)
  const start = ctx.currentTime + delay
  s.start(start, offset)
  if (name === "water" && !loop) {
    g.gain.setValueAtTime(0, start)
    g.gain.linearRampToValueAtTime(level, start + 0.18)
    g.gain.linearRampToValueAtTime(0, start + 1.35)
    s.stop(start + 1.36)
  }
  return { rate: s.playbackRate, level: g.gain, pan: direction.pan, cutoff: tone.frequency }
}

function mix() {
  if (!ctx) return
  bus.gain.setTargetAtTime(muted || still ? 0 : 0.82, ctx.currentTime, 0.05)
}

export function wake() {
  if (muted || !window.AudioContext) return
  if (!ctx) {
    const audio = (ctx = new AudioContext())
    audio.onstatechange = () => window.dispatchEvent(new Event("soundstate"))
    bus = audio.createGain()
    bus.gain.value = 0
    const compressor = audio.createDynamicsCompressor()
    compressor.threshold.value = -16
    compressor.ratio.value = 5
    compressor.attack.value = 0.006
    bus.connect(compressor).connect(audio.destination)
    mix()
    for (const name of ["water", "breath", "hull"] as const) {
      const bytes = window.samples[name]
      if (!bytes) continue
      void audio
        .decodeAudioData(bytes.slice(0))
        .then((buffer) => {
          clips.set(name, buffer)
          if (name === "hull" && waiting) {
            waiting = false
            cue("sonar")
          }
          if (name === "water") {
            sea = play(name, 1, 0.76, 0, true)
            wakeTrail = play(name, 1.6, 0, 0, true, buffer.duration / 2)
          }
          if (name === "breath") air = play(name, 0.97, 0.43, 0, true)
        })
        .catch(() => {})
    }
  }
  if (ctx.state === "suspended") void ctx.resume().catch(() => {})
}
export function audible() {
  return ctx?.state === "running"
}
export function silence(value: boolean) {
  still = value
  mix()
}
export function mute(value: boolean) {
  muted = value
  if (!muted) wake()
  mix()
}

// Warp the hull recording into a slow, travelling call beneath the diver.
function call(pan: number, size: number) {
  if (!ctx || !clips.has("hull") || ctx.currentTime - lastCall < 7) return
  const voice = play("hull", 0.42, 0, pan)
  if (!voice) return
  const now = (lastCall = ctx.currentTime)
  voice.cutoff.value = 390
  voice.rate.setValueAtTime(0.42, now)
  voice.rate.exponentialRampToValueAtTime(0.26, now + 2.6)
  voice.rate.exponentialRampToValueAtTime(0.55, now + 6.5)
  voice.level.setValueAtTime(0, now)
  voice.level.linearRampToValueAtTime(0.48 * size, now + 1.1)
  voice.level.linearRampToValueAtTime(0, now + 6)
  voice.pan.setValueAtTime(pan, now)
  voice.pan.linearRampToValueAtTime(-pan, now + 5)
}

export function tension(proximity: number, airLeft: number, dive: Dive) {
  if (!ctx || muted || still || ctx.state !== "running") return
  const now = ctx.currentTime
  if (now - lastMix < 0.1) return
  lastMix = now
  const giant = dive.guardian?.near && !dive.guardian.passed ? 1 - dive.guardian.retreat : 0
  const stress = Math.min(1, Math.max(proximity, 1 - airLeft / 26, giant * 0.6))
  const current = Math.max(-1, Math.min(1, (dive.current || 0) / 37))
  const speed = Math.min(1, Math.hypot(dive.vx, dive.vy) / 100)
  depth = Math.min(1, dive.player.y / bottom)
  echo = dive.wreckage || 0
  air?.rate.setTargetAtTime(0.92 + stress * 0.29, now, 0.32)
  air?.level.setTargetAtTime(0.38 + stress * 0.19, now, 0.18)
  sea?.cutoff.setTargetAtTime(240 + 1850 * (1 - depth) ** 2, now, 0.8)
  sea?.rate.setTargetAtTime(1 - 0.32 * depth - 0.15 * giant, now, 0.65)
  const wash = Math.abs(current)
  wakeTrail?.pan.setTargetAtTime(-0.65 * current, now, 0.25)
  wakeTrail?.level.setTargetAtTime(dive.refilling ? 0.63 : 0.18 * speed + 0.44 * wash, now, 0.19)
  wakeTrail?.rate.setTargetAtTime(dive.refilling ? 2.3 : 1.2 + 0.41 * speed + 0.26 * wash, now, 0.3)
  if (giant > 0.3) call(0.6, giant)
  if (echo > 0.15 && now - lastHull > 6 && clips.has("hull")) {
    lastHull = now + Math.random() * 4
    const creak = play("hull", 0.55 + Math.random() * 0.2, 0.12 + 0.14 * echo, Math.random() - 0.5)
    if (creak) {
      creak.cutoff.value = 650
      creak.rate.setTargetAtTime(0.4, now + 0.35, 0.8)
    }
  }
}

export function cue(name: "sonar" | "strike" | "signal" | "warning" | "passage" | "door", pan = 0) {
  if (!ctx || still || muted) return
  if (name === "sonar") {
    if (!clips.has("hull")) {
      waiting = true
      return
    }
    if (ctx.currentTime - lastStrike < 0.55) return
    lastStrike = ctx.currentTime
    const rate = 1.38 + Math.random() * 0.08
    play("hull", rate, 0.33)
    const tail = play("hull", rate, 0.06 + 0.1 * echo, 0.28, false, 0, 0.3 + 0.22 * depth - 0.2 * echo)
    if (tail) tail.cutoff.value = 480 + 510 * echo
  } else if (name === "strike") {
    play("water", 1.55, 0.8, pan, false, 3)
    play("hull", 0.74, 0.17, -pan)
  } else if (name === "passage") {
    call(-0.75, 0.64)
  } else if (name === "warning") {
    if (ctx.currentTime - lastWarning < 3) return
    lastWarning = ctx.currentTime
    play("water", 0.74, 0.64, pan, false, 7)
    play("hull", 0.57, 0.12, pan)
  } else if (name === "door") play("hull", 0.58, 0.52)
  else play("hull", 2.1, 0.26)
}
