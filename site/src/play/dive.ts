export const defaults = { range: 145, oxygen: 160, light: 36, speed: 96, predators: true }
export type Gear = typeof defaults
export type Point = { x: number; y: number }

// The pressure door requires 24 V between the two terminals.
export function relayOnline(found: Set<number>) {
  const positive = found.has(0) ? 12 : 0
  const negative = found.has(1) ? -12 : 0
  const voltage = positive + negative
  return voltage >= 24
}

export const W = 480,
  H = 300,
  tile = 48
const cols = 36,
  rows = 108
export const worldWidth = cols * tile,
  bottom = rows * tile
export const center = (x: number, y: number) => ({ x: (x + 0.5) * tile, y: (y + 0.5) * tile })
const inside = (p: Point) => Math.floor(p.y / tile) * cols + Math.floor(p.x / tile)
export const signals = [center(11, 21), center(24, 53), center(12, 90)]
export const relay = { x: 18 * tile, y: 69.5 * tile },
  pod = center(22, 105)
export const wrecks = [center(15, 11), center(20, 44), center(21, 65), { x: pod.x - 72, y: bottom - 95 }]
export const currents = [
  { y: 8 * tile, radius: 72, speed: -24 },
  { y: 29 * tile, radius: 105, speed: 26 },
  { y: 39 * tile, radius: 130, speed: -37 },
  { y: 50 * tile, radius: 112, speed: 32 },
  { y: 60 * tile, radius: 66, speed: 28 },
  { y: 78 * tile, radius: 114, speed: -30 },
  { y: 88 * tile, radius: 78, speed: 34 },
  { y: 99 * tile, radius: 88, speed: -25 },
]
export function flow(y: number) {
  for (const jet of currents) {
    const offset = (y - jet.y) / jet.radius
    if (Math.abs(offset) < 1) return jet.speed * (1 - offset * offset)
  }
  return 0
}
export const vents = [
  [14, 15],
  [7, 36],
  [22, 44],
  [19, 64],
  [23, 79],
  [10, 98],
].map(([x, y]) => center(x, y))
export function zone(y: number) {
  if (y < 12 * tile) return "The Shelf"
  if (y < 34 * tile) return "Kelp Forest"
  if (y < 55 * tile) return "The Rift"
  if (y < 71 * tile) return "Blackwater"
  if (y < 95 * tile) return "Ash Vents"
  return "Hadal Plain"
}
// Disconnected basalt outcrops leave several ways through each depth band.
const mazeRows = Array.from({ length: rows }, (_, y) =>
  Array.from({ length: cols }, (_, x): string => (y === rows - 1 || x === 0 || x === cols - 1 ? "#" : ".")),
)
for (let y = 3; y < rows - 1; y++) {
  const left = Math.floor(2 + Math.sin(y * 0.27) * 1.5),
    right = Math.floor(2 + Math.cos(y * 0.33) * 1.5)
  mazeRows[y].fill("#", 0, 1 + left)
  mazeRows[y].fill("#", cols - 1 - right)
}
for (const [x, y, w, h] of [
  [10, 7, 4, 1],
  [20, 10, 6, 2],
  [5, 15, 6, 2],
  [25, 18, 4, 7],
  [13, 23, 7, 2],
  [5, 27, 4, 4],
  [19, 30, 4, 1],
  [10, 34, 3, 8],
  [22, 37, 9, 2],
  [3, 43, 4, 1],
  [15, 45, 5, 3],
  [26, 48, 4, 2],
  [7, 52, 5, 1],
  [17, 54, 2, 6],
  [23, 57, 7, 1],
  [4, 62, 9, 2],
  [25, 64, 3, 4],
  [12, 68, 3, 1],
  [21, 68, 3, 1],
  [6, 75, 6, 1],
  [20, 76, 3, 2],
  [13, 80, 4, 2],
  [27, 82, 5, 1],
  [8, 84, 2, 5],
  [18, 86, 6, 2],
  [14, 93, 5, 1],
  [24, 94, 3, 6],
  [6, 99, 6, 2],
  [17, 102, 4, 1],
]) {
  for (let j = 0; j < h; j++) mazeRows[y + j].fill("#", x, x + w)
}
mazeRows[70].fill("#").fill("=", 17, 19)
export const maze = mazeRows.map((row) => row.join(""))
export const clamp = (x: number, a: number, b: number) => Math.max(a, Math.min(b, x))
export const dist = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y)
export const rock = (x: number, y: number, open: boolean) => {
  const surface = maze[y]?.[x]
  return !surface || surface === "#" || (!open && surface === "=")
}
function free(x: number, y: number, open: boolean, r = 11) {
  if (y < 32) return false
  for (let j = Math.floor((y - r) / tile); j <= Math.floor((y + r) / tile); j++) {
    for (let i = Math.floor((x - r) / tile); i <= Math.floor((x + r) / tile); i++) {
      if (!rock(i, j, open)) continue
      const a = x - clamp(x, i * tile, i * tile + tile),
        b = y - clamp(y, j * tile, j * tile + tile)
      if (a * a + b * b < r * r) return false
    }
  }
  return true
}
function slide(p: Point, dx: number, dy: number, open: boolean) {
  const n = Math.max(1, Math.ceil(Math.hypot(dx, dy) / 7))
  for (let i = 0; i < n; i++) {
    if (free(p.x + dx / n, p.y, open)) p.x += dx / n
    if (free(p.x, p.y + dy / n, open)) p.y += dy / n
  }
}

// Cache a shortest path tree for the sonar. A locked door is solid.
const routes = new Map<number, Int16Array>()
function route(from: Point, to: Point, open: boolean) {
  if (clearPath(from, to, open, 12)) return [to]
  const end = inside(to),
    key = end * 2 + Number(open)
  let next = routes.get(key)
  if (!next) {
    next = new Int16Array(rows * cols).fill(-1)
    next[end] = end
    const q = [end]
    for (let i = 0; i < q.length; i++) {
      for (const n of [q[i] + 1, q[i] - 1, q[i] + cols, q[i] - cols]) {
        if (next[n] !== -1 || rock(n % cols, Math.floor(n / cols), open)) continue
        next[n] = q[i]
        q.push(n)
      }
    }
    routes.set(key, next)
  }
  const points: Point[] = []
  let at = inside(from)
  if (at !== end && next[at] >= 0) {
    const start = center(at % cols, Math.floor(at / cols))
    // Guide through the middle of a turn, even when the diver hugs the wall.
    if (!clearPath(from, center(next[at] % cols, Math.floor(next[at] / cols)), open, 12)) points.push(start)
    while (next[at] >= 0 && next[at] !== end) {
      at = next[at]
      points.push(center(at % cols, Math.floor(at / cols)))
    }
  }
  points.push(to)
  // Cut across open water but never point through the corner of a reef.
  let skip = 0
  while (skip + 1 < points.length && skip < 7 && clearPath(from, points[skip + 1], open, 12)) skip++
  return points.slice(skip)
}

export function clearPath(a: Point, b: Point, open: boolean, r = 5) {
  const steps = Math.ceil(dist(a, b) / 6)
  for (let i = 1; i <= steps; i++)
    if (!free(a.x + ((b.x - a.x) * i) / steps, a.y + ((b.y - a.y) * i) / steps, open, r)) return false
  return true
}
function predator(kind: "angler" | "eel" | "squid", x: number, y: number, span: number) {
  const home = center(x, y)
  return {
    kind,
    home,
    ...home,
    span: span * tile,
    angle: Math.PI,
    phase: "patrol" as "patrol" | "stalk" | "windup" | "strike" | "return",
    timer: 0,
    dx: 0,
    dy: 0,
    side: -1,
  }
}
type Hunter = ReturnType<typeof predator>
function turn(m: Hunter, dx: number, dy: number, dt: number) {
  const delta = Math.atan2(dy, dx) - m.angle
  m.angle += clamp(Math.atan2(Math.sin(delta), Math.cos(delta)), -dt * 5, dt * 5)
}
function retreat(m: Hunter) {
  m.phase = "return"
  m.timer = 3.8
}
export class Dive {
  player = center(17, 2)
  facing = 1
  vx = 0
  vy = 0
  camera = 0
  left = this.player.x - W * 0.4
  spent = 0
  active = false
  swimTime = 0
  lastBeacon = -10
  usedSonar = false
  result = ""
  time = 0
  pulse = { ...this.player, age: 10 }
  found = new Set<number>()
  warning = 0
  hurt = 0
  passage = 0
  rayPassed = false
  proximity = 0
  bearing = 0
  refilling = false
  current = 0
  wreckage = 0
  guardian = { near: false, quiet: 0, retreat: 0, passed: false }
  monsters = [
    predator("angler", 21, 3, 2),
    predator("eel", 14, 10, 2),
    predator("squid", 9, 19, 3),
    predator("angler", 15, 20, 2),
    predator("eel", 24, 28, 4),
    predator("squid", 14, 31, 3),
    predator("eel", 18, 38, 2),
    predator("angler", 7, 40, 3),
    predator("squid", 21, 48, 3),
    predator("angler", 25, 51, 3),
    predator("eel", 22, 60, 2),
    predator("squid", 11, 59, 3),
    predator("angler", 17, 66, 2),
    predator("squid", 19, 74, 4),
    predator("eel", 16, 78, 3),
    predator("angler", 13, 85, 2),
    predator("squid", 23, 91, 3),
    predator("eel", 9, 92, 3),
    predator("squid", 16, 97, 3),
    predator("angler", 22, 100, 3),
    predator("eel", 26, 104, 4),
  ]
  ping() {
    if (this.pulse.age < 3) return false
    this.usedSonar = true
    this.pulse = { ...this.player, age: 0 }
    return true
  }
  get open() {
    return relayOnline(this.found) && this.found.size >= 2
  }
  get blocked() {
    return this.found.size >= 2 && !this.open
  }
  get target() {
    if (this.blocked) return relay
    return signals.find((s, i) => !this.found.has(i)) ?? pod
  }
  get path() {
    return route(this.player, this.target, this.open)
  }
  get hint() {
    if (this.hurt > 1) return "Air leak · 12 seconds of oxygen lost."
    if (this.warning) return "Something is closing in. Swim sideways."
    if (this.guardian.near && !this.guardian.passed && this.open)
      return this.guardian.retreat
        ? "The leviathan is moving aside…"
        : "Leviathan · Stay still and silent or ask AI for cover."
    if (this.refilling)
      return this.wreckage > 0.7 ? "Air pocket · Rest inside the wreck." : "Oxygen vent · Stay close to refill."
    if (this.blocked) return "Gate offline · Ask the agent to fix relay polarity."
    if (this.pulse.age < 2) return "Sonar attracts predators."
    if (this.swimTime - this.lastBeacon < 3) return "Beacon " + this.found.size + " of " + signals.length + " online"
    if (!this.found.size && this.swimTime < 6) return "Follow the cyan marker"
    if (!this.usedSonar && this.swimTime >= 6 && this.swimTime < 12) return "Use sonar to see the path"
    if (Math.abs(this.current) > 18)
      return this.current > 0 ? "Current → Swim left to resist." : "Current ← Swim right to resist."
    if (this.wreckage > 0.5) return "Wreck · Stop by the bubbles for air."
    if (this.found.size === signals.length) return "Reach the escape pod on the hadal plain."
    if (this.open && this.player.y < relay.y + tile) return "Relay online · Dive through the pressure gate."
    return ""
  }
  guardHatch(dt: number, g: Gear) {
    const whale = this.guardian
    whale.near = g.predators && !whale.passed && dist(this.player, relay) < 96
    if (!whale.near || !this.open) {
      whale.quiet = 0
      return false
    }
    const noisy = Math.hypot(this.vx, this.vy) > 5 || (this.pulse.age < 2 && dist(this.pulse, relay) < g.range)
    whale.quiet = noisy ? 0 : whale.quiet + dt
    if (whale.quiet >= 2 || whale.retreat > 0) whale.retreat = Math.min(1, whale.retreat + dt * 0.7)
    whale.passed = whale.retreat >= 1
    return !whale.passed
  }
  hunt(dt: number) {
    const p = this.player,
      open = this.open
    for (const m of this.monsters) {
      const distance = dist(p, m)
      if (distance > 380 && m.phase === "patrol") continue
      const eel = m.kind === "eel",
        squid = m.kind === "squid"
      const radius = eel ? 10 : squid ? 15 : 17
      const hears = this.pulse.age < 2 && dist(m, this.pulse) < 170
      const sees = distance < 185 && clearPath(m, p, open)
      if (sees && 1 - distance / 150 > this.proximity) {
        this.proximity = 1 - distance / 150
        this.bearing = clamp((m.x - p.x) / 65, -1, 1)
      }
      m.timer = Math.max(0, m.timer - dt)
      if (m.phase === "windup") {
        turn(m, m.dx, m.dy, dt)
        this.warning = Math.max(this.warning, m.timer)
        if (!m.timer) {
          m.phase = "strike"
          m.timer = eel ? 0.53 : 0.66
        }
        continue
      }
      if (m.phase === "strike") {
        const step = (eel ? 229 : squid ? 139 : 164) * dt
        const x = m.x + m.dx * step,
          y = m.y + m.dy * step
        if (!free(x, y, open, radius)) {
          retreat(m)
          continue
        }
        m.x = x
        m.y = y
        const jaw = squid ? 0 : eel ? 9 : 5
        const bite = { x: m.x + m.dx * jaw, y: m.y + m.dy * jaw }
        if (dist(bite, p) < (squid ? 18 : 15) && clearPath(bite, p, open)) {
          if (!this.hurt) {
            this.spent += 12
            this.hurt = 2.4
          }
          retreat(m)
        } else if (!m.timer) retreat(m)
        continue
      }
      if (m.phase === "patrol" && sees && (hears || distance < (eel ? 114 : squid ? 73 : 98))) m.phase = "stalk"
      if (m.phase === "stalk" && (!sees || dist(m, m.home) > 235)) retreat(m)
      if (m.phase === "return" && !m.timer && dist(m, m.home) < 16) m.phase = "patrol"
      let target = m.home
      if (m.phase === "patrol") {
        const drift = this.time + m.home.x
        if (eel) {
          if ((m.x - m.home.x) * m.side >= m.span - 3) m.side *= -1
          target = { x: m.home.x + m.side * m.span, y: m.home.y + Math.sin(drift * 2) * 30 }
        } else if (squid) {
          const height = m.span * 0.46
          if ((m.y - m.home.y) * m.side >= height - 3) m.side *= -1
          target = { x: m.home.x + Math.sin(drift * 0.6) * 15, y: m.home.y + m.side * height }
        } else {
          // Wait near the reef, pointing toward the last disturbance.
          target = { x: m.home.x + Math.sin(drift * 0.22) * m.span * 0.24, y: m.home.y + Math.sin(drift) * 4 }
        }
      } else if (m.phase === "stalk") {
        target = p
        if (distance < (eel ? 98 : squid ? 63 : 82)) {
          const lead = eel ? 0.51 : squid ? 0 : 0.18
          const angle = distance < 0.1 ? m.angle : Math.atan2(p.y - m.y + this.vy * lead, p.x - m.x + this.vx * lead)
          m.dx = Math.cos(angle)
          m.dy = Math.sin(angle)
          m.phase = "windup"
          m.timer = eel ? 0.72 : 1.02
          this.warning = m.timer
          continue
        }
      }
      const dx = target.x - m.x,
        dy = target.y - m.y
      const len = Math.hypot(dx, dy)
      if (len < 1) continue
      if (m.phase === "patrol" && !eel && !squid) {
        if (sees) turn(m, p.x - m.x, p.y - m.y, dt * 0.25)
      } else turn(m, dx, dy, dt)
      const pace =
        m.phase === "stalk" ? 60 : m.phase === "return" ? 41 : eel ? 39 : squid ? 14 + 9 * Math.sin(this.time * 3) : 6
      const k = Math.min(1, (pace * dt) / len)
      if (free(m.x + dx * k, m.y + dy * k, open, radius)) {
        m.x += dx * k
        m.y += dy * k
      } else if (m.phase === "patrol") m.side *= -1
      else if (m.phase === "stalk") retreat(m)
      else {
        const next = route(m, m.home, open)[0]
        slide(m, clamp(next.x - m.x, -dt * 25, dt * 25), clamp(next.y - m.y, -dt * 25, dt * 25), open)
      }
    }
  }
  step(dt: number, dx: number, dy: number, g: Gear) {
    if (this.result) return
    this.time += dt
    this.pulse.age += dt
    if (!this.active) return
    this.swimTime += dt
    const p = this.player,
      speed = g.speed / Math.max(1, Math.hypot(dx, dy)),
      k = 1 - Math.exp(-dt * 10)
    this.vx += (dx * speed - this.vx) * k
    this.vy += (dy * speed - this.vy) * k
    if (Math.abs(this.vx) > 4) this.facing = Math.sign(this.vx)
    this.current = flow(p.y)
    const drift = this.current * Math.min(1, Math.hypot(dx, dy))
    const guarded = this.guardHatch(dt, g)
    slide(p, (this.vx + drift) * dt, this.vy * dt, this.open && !guarded)
    const follow = 1 - Math.exp(-dt * 6)
    this.camera += (clamp(p.y - H * 0.44 + this.vy * 0.28, 0, bottom - H) - this.camera) * follow
    const pan = clamp(p.x - this.left - W / 2, -48, 48)
    this.left += (clamp(p.x - W / 2 - pan * 0.75 + this.vx * 0.42, 0, worldWidth - W) - this.left) * follow
    this.wreckage = 0
    for (const h of wrecks) this.wreckage = Math.max(this.wreckage, 1 - dist(p, h) / 152)
    this.refilling = (this.wreckage > 0.7 && Math.hypot(this.vx, this.vy) < 5) || vents.some((v) => dist(p, v) < 27)
    this.spent = p.y <= 40 ? 0 : Math.max(0, this.spent + dt * (this.refilling ? -12 : 1))
    this.hurt = Math.max(0, this.hurt - dt)
    this.passage = Math.max(0, this.passage - dt)
    signals.forEach((s, i) => {
      if (!this.found.has(i) && dist(s, p) < 20) {
        this.found.add(i)
        this.lastBeacon = this.swimTime
      }
    })
    this.proximity = this.warning = 0
    if (g.predators) {
      this.hunt(dt)
      if (!this.rayPassed && p.y > tile * 25) {
        this.rayPassed = true
        if (!globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches) this.passage = 5
      }
    }
    if (this.spent >= g.oxygen) this.result = "Out of oxygen"
    else if (this.found.size === signals.length && dist(p, pod) < 22 && this.open) this.result = "You escaped the abyss"
  }
}
