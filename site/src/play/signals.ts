import {
  W,
  H,
  signals,
  vents,
  clearPath,
  bottom,
  dist,
  maze,
  tile,
  pod,
  relay,
  wrecks,
  currents,
  flow,
  clamp,
  rock,
  type Gear,
  type Dive,
} from "./dive"

export const canvas = document.querySelector("canvas")!
const c = canvas.getContext("2d", { willReadFrequently: true })!
const { sin, cos, floor, abs, PI } = Math
type Paint = string | CanvasGradient
type P = [number, number]
const black = "#020202",
  white = "#fff",
  red = "#aaa"
let seed = 1
function rand() {
  seed = (seed * 16807) % 2147483647
  return seed / 2147483647
}
function rect(x: number, y: number, w: number, h: number, color: Paint) {
  c.fillStyle = color
  c.fillRect(floor(x), floor(y), w, h)
}
function path(points: P[], color: Paint, width = 0) {
  c.beginPath()
  for (const p of points) c.lineTo(...p)
  if (width) {
    c.lineWidth = width
    c.strokeStyle = color
    c.stroke()
  } else {
    c.fillStyle = color
    c.fill()
  }
}
function oval(x: number, y: number, w: number, h: number, color: Paint, stroke = 0) {
  c.beginPath()
  c.ellipse(x, y, w, h, 0, 0, 2 * PI)
  if (stroke) {
    c.strokeStyle = color
    c.lineWidth = stroke
    c.stroke()
  } else {
    c.fillStyle = color
    c.fill()
  }
}
function halo(x: number, y: number, r: number, color: string) {
  const g = c.createRadialGradient(x, y, 0, x, y, r)
  g.addColorStop(0, color)
  g.addColorStop(1, "#ffffff00")
  oval(x, y, r, r, g)
}
function fade(y: number, h: number, a: string, b: string) {
  const g = c.createLinearGradient(0, y, 0, y + h)
  g.addColorStop(0, a)
  g.addColorStop(1, b)
  return g
}
function water(y: number, t: number, left: number) {
  const level = 1 - (y / (bottom - H)) * 0.36
  rect(0, 0, W, H, fade(-y * 0.08, H + 80, "#828282", "#333333"))
  rect(0, 0, W, H, "rgba(0,0,0," + (1 - level) + ")")
  c.save()
  c.globalAlpha = level
  for (let j = 0; j < 21; j++) {
    const x = 120 - (left - 648) * 0.18 + j * 11 + 11 * sin(j * 12.4 + t * 0.32)
    const span = 3 + 18 * (1 + sin(j * 61))
    path(
      [
        [x, 0],
        [x + span, 0],
        [x - 100 + span * 2, H],
        [x - 127, H],
      ],
      fade(0, H, j % 3 ? "#ffffff26" : "#ffffff4e", "#ffffff00"),
    )
  }
  for (let j = 0; j < 190; j++) {
    const x = (j * 47 + t * 8 + 4 * sin(j + t)) % W,
      sy = (j % 22) - 3 - y
    rect(x, sy, 2 + (j % 23), 1, j % 3 ? "#aaa" : "#eee")
  }
  for (let j = 0; j < 480; j += 3) rect(j, 31 - y + sin(t + j * 0.13), 2, 1, "#ffffff77")
  c.restore()
  for (let j = 0; j < 2; j++) {
    for (let x = 0; x < W; x++) {
      const z = x + left * 0.22 + 17 * j + y * 0.11
      const h = 200 + j * 32 + sin(z * 0.058) * 16 + cos(z * 0.022) * 30 - rand() * 5 - abs(x - 240) * 0.27
      rect(x, h, 1, H, j ? "#0707075e" : "#0b0b0b33")
    }
  }
  seed = 143
  for (let i = 0; i < 440; i++) {
    const x = (rand() * W - left * 0.73 + 6 * sin(t * 0.4 + i) + W * 5) % W
    const sy = (rand() * H - t * (2 + (i % 7)) - y * 0.75) % H
    rect(x, sy < 0 ? sy + H : sy, i % 23 === 0 ? 2 : 1, 1, i % 11 ? "#ffffff3d" : "#ddd")
  }
  for (let group = 0; group < 3; group++) {
    const dir = group === 1 ? -1 : 1
    for (let j = 0; j < 16; j++) {
      const x =
        ((((group * 197 - left * 0.45 + rand() * 112 + dir * t * (10 + group * 6) + sin(j + t) * 2) % 590) + 590) %
          590) -
        55
      const h = (H + 65 + group * 79 + rand() * 27 + 6 * sin(j + t) - ((y * 0.07) % H)) % H
      const size = dir * (3 + rand() * 5)
      oval(x, h, abs(size) * 0.44, abs(size) * 0.19, "#111")
      if (j % 3) rect(x, h - 1, 2, 1, "#45837e")
      path(
        [
          [x - size * 0.32, h],
          [x - size, h - 2],
          [x - size, h + 2],
        ],
        "#111",
      )
    }
  }
  if (y < 240) {
    c.save()
    c.globalAlpha = 0.58 * (1 - y / 240)
    ray(185 + 56 * cos(t * 0.16), 66 + 10 * sin(t * 0.35) - y * 0.12, 1.05, t)
    c.restore()
  }
}
function freighter() {
  const steel = "#3c605d"
  path(
    [
      [-158, -7],
      [144, -7],
      [106, 36],
      [-118, 36],
    ],
    black,
  )
  rect(-91, -41, 93, 33, black)
  rect(-101, -44, 110, 4, steel)
  rect(-66, -68, 36, 24, black)
  rect(-68, -70, 40, 5, steel)
  for (let a = -83; a < 0; a += 15) rect(a, -36, 9, 8, a === -38 ? "#aaa" : steel)
  for (let a = -125; a < 115; a += 17) oval(a, 5, 3, 3, a === 28 ? "#83d7ca" : steel)
  for (let a = 6; a < 132; a += 12) rect(a, -16, 1, 10, steel)
  path(
    [
      [2, -16],
      [94, -16],
      [119, -12],
      [133, -16],
    ],
    steel,
    1,
  )
  path(
    [
      [-158, -7],
      [144, -7],
      [111, 23],
    ],
    steel,
    2,
  )
  path(
    [
      [52, -7],
      [52, -129],
    ],
    steel,
    3,
  )
  path(
    [
      [28, -95],
      [78, -95],
    ],
    steel,
    3,
  )
  path(
    [
      [-27, -44],
      [12, -61],
      [52, -123],
      [84, -53],
      [128, -16],
    ],
    steel,
    1,
  )
  path(
    [
      [54, -125],
      [77, -123],
      [86, -112],
      [66, -115],
      [54, -112],
    ],
    "#629b94",
  )
}
function bathyscaphe(t: number) {
  const hull = "#111918",
    seam = "#305551"
  path(
    [
      [-58, 0],
      [-100, -18],
      [-91, 0],
      [-100, 21],
    ],
    hull,
  )
  rect(-106, -1, 24, 3, seam)
  oval(-107, 0, 3, 15, seam)
  rect(-18, -35, 39, 26, hull)
  rect(-22, -37, 47, 4, seam)
  rect(-6, -54, 3, 18, seam)
  rect(-6, -55, 11, 4, seam)
  oval(0, 0, 88, 24, hull)
  oval(0, 0, 88, 24, seam, 1.8)
  for (let i = -60; i < 60; i += 12) {
    const h = 24 * Math.sqrt(1 - (i / 88) ** 2)
    oval(i, 0, 7, h, seam, 1.2)
  }
  rect(-68, -7, 121, 13, hull)
  for (let i = -61; i <= 50; i += 16) oval(i, -1, 3, 3, i === 19 ? "#5bbaa9" : seam)
  oval(69, -2, 12, 13, seam)
  oval(69, -2, 10, 11, "#080c0d")
  path(
    [
      [61, -8],
      [67, -11],
      [72, -10],
    ],
    "#609892",
    1.8,
  )
  for (let i = -2; i < 4; i++) {
    const x = i * 12
    path(
      [
        [x, 21],
        [x + sin(t + i) * 3, 33],
        [x + sin(t + i + 1) * 5, 41 + cos(i) * 8],
      ],
      seam,
      1,
    )
  }
}
function salvage(d: Dive) {
  for (const [i, h] of wrecks.entries()) {
    const y = h.y - d.camera
    if (y < -94 || y > H + 164 || h.x < d.left - 175 || h.x > d.left + W + 175) continue
    c.save()
    c.translate(h.x, y)
    c.rotate([0.36, -0.28, -0.62, 0.23][i])
    if (i % 2) freighter()
    else {
      if (i === 2) c.scale(-1, 1)
      bathyscaphe(d.time)
    }
    c.restore()
  }
}
function jelly(x: number, y: number, t: number, s: number) {
  c.save()
  c.translate(x, y)
  c.scale(s, s)
  const pulse = sin(t * 2)
  halo(0, 0, 24, "#ffffff39")
  for (let i = 0; i < 6; i++) {
    const points: P[] = []
    for (let j = 0; j < 19 - i; j++) points.push([i * 2.8 - 7 + sin(0.53 * j + i + t * 2) * j * 0.18, j * 1.65 + 3])
    path(points, i % 2 ? "#ddd" : "#777", 0.85)
  }
  c.beginPath()
  c.ellipse(0, 3, 11 + pulse, 10 - pulse, 0, PI, PI * 2)
  c.fillStyle = fade(-7, 11, "#f6f6f6", "#666")
  c.fill()
  oval(0, 3, 11 + pulse, 2, "#ddd", 1)
  for (let k = -2; k <= 2; k++) rect(k * 4, 2, 2, 2, white)
  c.restore()
}
function heading(d: Dive) {
  return 0.04 * sin(d.time * 2) + Math.atan2(d.vy, Math.max(12, abs(d.vx)))
}
// The cave cuts off the beam at the first obstruction.
const rays = new Float32Array(31)
function illuminate(d: Dive, light: number) {
  const open = d.open,
    a = heading(d),
    u = cos(a),
    v = sin(a)
  for (let i = 0; i < rays.length; i++) {
    const slope = (i - 15) * 0.025
    const dx = (u - slope * v) * d.facing,
      dy = v + slope * u
    let r = 6
    for (; r < light * 2 + 55; r += 3) {
      if (rock(floor((d.player.x + r * dx) / tile), floor((d.player.y + r * dy) / tile), open)) break
    }
    rays[i] = r
  }
}
function diver(x: number, y: number, d: Dive, light: number) {
  const t = d.time,
    swim = Math.min(1, Math.hypot(d.vx, d.vy) / 45)
  c.save()
  c.translate(x, y)
  c.scale(d.facing, 1)
  c.rotate(heading(d))
  if (light) {
    const l = Math.max(14, light * 1.8)
    const g = c.createLinearGradient(8, 0, l + 10, 0)
    g.addColorStop(0, "#ffffffe5")
    g.addColorStop(0.16, "#ffffff75")
    g.addColorStop(1, "#ffffff00")
    const beam: P[] = [
      [12, -3],
      [12, 0],
    ]
    for (let i = 22; i >= 8; i--) {
      const reach = Math.min(l, rays[i])
      beam.push([reach, (i - 15) * 0.025 * reach])
    }
    path(beam, g)
  }
  for (let i = 0; i < 2; i++) {
    const knee = sin(t * (2.7 + swim * 4) + i * PI) * (0.55 + swim * 0.45)
    const a = 4 + 3 * knee,
      b = 3 + 8 * knee
    path(
      [
        [-4, 0],
        [-10, a],
        [-16, b],
      ],
      black,
      4,
    )
    path(
      [
        [-4, -1],
        [-10, a - 1],
        [-16, b - 1],
      ],
      i ? red : "#666",
      1.3,
    )
    path(
      [
        [-15, b - 1],
        [-23, b + 3 * knee - 2],
        [-23, b + 3 * knee + 2],
        [-15, b + 1],
      ],
      i ? white : red,
    )
  }
  oval(-1, 0, 8, 5, black)
  rect(-7, -6, 11, 4, white)
  rect(-4, -6, 2, 4, "#444")
  oval(6, -2, 6, 6, "#111")
  oval(6, -2, 5, 5, white)
  rect(5, -5, 7, 5, black)
  rect(7, -4, 4, 2, red)
  path(
    [
      [-2, 0],
      [2, 5],
      [10, 3],
    ],
    black,
    4,
  )
  path(
    [
      [-2, 0],
      [2, 5],
      [10, 3],
    ],
    red,
    1.4,
  )
  rect(9, 1, 5, 3, white)
  rect(13, -2, 2, 6, white)
  c.restore()
  for (let j = 0; j < 10; j++) {
    const a = (t * 0.58 + j * 0.19) % 1
    oval(x + 4 * d.facing + sin(j + a * 5) * 4 - a * 9, y - 8 - a * 42, 0.45 + a * 1.3, 0.5 + a * 1.4, "#ddd", 0.7)
  }
}
function leviathan(t: number) {
  const rise = sin(t * 2) * 10
  path(
    [
      [56, -6],
      [81, rise],
      [108, rise - 20],
      [100, rise],
      [106, rise + 14],
      [78, rise + 5],
      [54, 8],
    ],
    black,
  )
  oval(31, 0, 43, 19, black)
  oval(19, -6, 25, 14, black)
  for (let i = 0; i < 5; i++) {
    oval(22 + i * 4, 0, 3, 11, "#444", 1)
    oval(22 + i * 4, -6, 3, 10, black)
  }
  oval(1, -6, 2.5, 2, "#ccc")
  oval(1, -6, 1.2, 1.4, black)
  for (let j = 0; j < 16; j++) rect(8 + j * 3, -12 + sin(j * 0.3) * 2, 1, 1, "#777")
}
const cyan = "#7fffe4",
  ivory = "#faffdc"
function diamond(x: number, y: number, r: number) {
  const shape: P[] = [
    [x, y - r],
    [x + r, y],
    [x, y + r],
    [x - r, y],
    [x, y - r],
  ]
  path(shape, "#052629")
  path(shape, cyan, 1.6)
  rect(x - 1, y - 1, 3, 3, ivory)
}
function beacon(x: number, y: number, t: number, index: number) {
  const pulse = (t * 0.63 + index * 0.24) % 1
  const dim = "#49fada00"
  c.save()
  c.translate(floor(x), floor(y))
  halo(0, 0, 36, "#43ffdc64")
  rect(-3, -62, 7, 62, fade(-62, 62, dim, "#59eac657"))
  rect(0, -56, 1, 56, fade(-56, 56, dim, ivory))
  rect(0, 3, 1, 20, fade(3, 20, cyan, dim))
  for (const age of [pulse, (pulse + 0.18) % 1]) {
    c.globalAlpha = (1 - age) ** 2
    oval(0, 0, 12 + age * 25, 12 + age * 25, cyan, 1.25)
  }
  c.globalAlpha = 1
  diamond(0, 0, 8)
  rect(-5, 10, 11, 2, ivory)
  rect(-3, 13, 7, 1, cyan)
  c.restore()
}
function objectives(d: Dive) {
  for (const [i, s] of signals.entries()) {
    if (d.found.has(i)) continue
    const x = s.x - d.left,
      y = s.y - d.camera
    if (x > -40 && x < W + 40 && y > -40 && y < H + 65) beacon(x, y, d.time, i)
  }
  const target = d.target
  if (!signals.includes(target)) return
  // The canvas is cropped around the diver on tall screens and in split view.
  const w = parseFloat(document.body.style.width) || innerWidth,
    h = parseFloat(document.body.style.height) || innerHeight
  const sx = W / (parseFloat(canvas.style.width) || W),
    sy = H / (parseFloat(canvas.style.height) || H)
  const left = -(parseFloat(canvas.style.left) || 0) * sx,
    top = -(parseFloat(canvas.style.top) || 0) * sy
  const x0 = Math.max(0, left) + 21,
    x1 = Math.min(W, left + w * sx) - 21
  const y0 = Math.max(24, top + Math.min(110, h * 0.27) * sy) + 9,
    y1 = Math.min(H - 30, top + (h - (w >= 920 ? Math.min(155, h * 0.2) : Math.min(184, h * 0.41))) * sy) - 14
  const a = d.player.x - d.left,
    b = d.player.y - d.camera
  const dx = target.x - d.player.x,
    dy = target.y - d.player.y
  const k = Math.min(dx ? ((dx < 0 ? x0 : x1) - a) / dx : Infinity, dy ? ((dy < 0 ? y0 : y1) - b) / dy : Infinity)
  if (k <= 0 || k >= 1 || Math.hypot(dx, dy) < 40 || y1 <= y0) return
  const x = clamp(a + dx * k, x0, x1),
    y = clamp(b + dy * k, y0, y1)
  if (Math.hypot(x - a, y - b) < 30 || Math.hypot(x - a - dx, y - b - dy) < 36) return
  c.save()
  c.translate(floor(x), floor(y))
  halo(0, 0, 15, "#5affde38")
  diamond(0, 0, 4.5)
  c.rotate(Math.atan2(dy, dx))
  path(
    [
      [7, -3],
      [10 + sin(d.time * 3), 0],
      [7, 3],
    ],
    ivory,
    1.5,
  )
  c.restore()
  c.save()
  c.font = "bold 8px monospace"
  c.textAlign = "center"
  c.lineWidth = 2
  c.strokeStyle = black
  c.fillStyle = cyan
  const distance = Math.round(Math.hypot(dx, dy) / 3) + "m"
  const label = !d.active ? "Beacon " + distance : distance,
    line = floor(y) + (dy < 0 ? 16 : -10)
  c.strokeText(label, floor(x), line)
  c.fillText(label, floor(x), line)
  c.restore()
}
const bayer = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5]
const reef = [
  [7, 6, 10],
  [12, 21, 27],
  [19, 46, 52],
  [30, 78, 84],
  [49, 118, 121],
  [94, 162, 155],
  [141, 206, 184],
  [189, 232, 202],
  [237, 246, 220],
]
const bioluminescence = [
  [0, 1, 1, 1],
  [12, 1, 1, 1],
  [17, 1.15, 1.3, 0.94],
  [31, 1.15, 1.3, 0.94],
  [38, 1, 1.1, 1.46],
  [53, 1, 1.1, 1.46],
  [58, 1.54, 0.86, 1.33],
  [69, 1.54, 0.86, 1.33],
  [75, 2.2, 0.84, 0.63],
  [91, 2.2, 0.84, 0.63],
  [97, 1.23, 1.18, 1.48],
]
function reefColors(y: number) {
  const index = bioluminescence.findLastIndex(([depth]) => y >= depth)
  const a = bioluminescence[index],
    b = bioluminescence[index + 1] ?? a
  const k = a === b ? 0 : clamp((y - a[0]) / (b[0] - a[0]), 0, 1)
  return reef.map((color, i) => (i ? color.map((value, j) => value * (a[j + 1] * (1 - k) + b[j + 1] * k)) : color))
}
const ramp = [
  [7, 6, 10],
  [24, 13, 26],
  [58, 22, 41],
  [125, 29, 58],
  [201, 24, 49],
  [246, 51, 72],
  [255, 114, 110],
  [255, 208, 177],
  [255, 247, 222],
]
function shelf() {
  for (let j = 0; j < 9; j++) {
    const x = (j * tile) / 8
    const y = 2 + sin(j * 0.8) * 2 + rand() * 3
    const w = 5 + rand() * 4,
      h = 3 + rand() * 4
    oval(x, y, w, h, "#304d4a")
    oval(x, y + 1, w, h, "#0b1011")
    if (rand() < 0.6) oval(x + 1, y - h, 1.2, 1, "#739995")
  }
}
function gate(d: Dive, y: number) {
  c.save()
  c.translate(relay.x, y)
  rect(-57, 0, 114, tile, "#171717")
  for (let i = -50; i < 50; i += 9) rect(i, 0, 2, tile, "#292929")
  for (const s of [-1, 1]) {
    c.save()
    c.scale(s, 1)
    c.translate(d.open ? 41 : 0, 0)
    rect(0, 0, 52, tile, "#101010")
    for (let j = 0; j < 3; j++) {
      rect(4, 5 + j * 14, 43, 2, "#353535")
      rect(1, 5 + j * 14, 3, 3, "#ccc")
    }
    rect(-1, 0, 2, tile, "#7b7b7b")
    rect(0, -2, 48, 5, "#555")
    for (let a = 0; a < 45; a += 8)
      path(
        [
          [a, 2],
          [a + 5, -2],
        ],
        black,
        3,
      )
    c.restore()
  }
  if (!d.open) {
    const k = 0.45 + 0.35 * sin(d.time * 4)
    halo(0, 22, 34, "rgba(255,255,255," + k + ")")
    rect(-9, 14, 18, 20, black)
    oval(0, 18, 4, 5, white, 2)
    rect(-6, 18, 12, 10, white)
    rect(-1, 20, 2, 6, black)
  }
  c.restore()
}
function cave(d: Dive) {
  const top = Math.max(0, floor(d.camera / tile) - 1)
  for (let j = top; j < Math.min(maze.length, top + 10); j++) {
    const y = j * tile - floor(d.camera)
    if (maze[j].includes("=")) gate(d, y)
    for (
      let i = Math.max(0, floor(d.left / tile) - 1);
      i < Math.min(maze[j].length, Math.ceil((d.left + W) / tile) + 1);
      i++
    ) {
      if (maze[j][i] !== "#") continue
      const x = i * tile
      rect(x, y, tile, tile, black)

      seed = 14751 + j * 1137 + i * 21865
      for (const [dx, dy, angle] of [
        [0, -1, 0],
        [1, 0, 1],
        [0, 1, 2],
        [-1, 0, 3],
      ]) {
        if (maze[j + dy]?.[i + dx] === "#") continue
        c.save()
        c.translate(x + tile / 2, y + tile / 2)
        c.rotate((angle * PI) / 2)
        c.translate(-tile / 2, -tile / 2)
        shelf()
        c.restore()
      }
    }
  }
}
function capsule(cam: number, t: number) {
  c.save()
  c.translate(pod.x, pod.y - cam)
  halo(0, 0, 42, "#ffffff59")
  oval(0, 0, 13, 21, black)
  oval(0, 0, 13, 21, "#888", 2)
  rect(-14, 9, 28, 3, red)
  rect(-18, 8, 5, 13, "#666")
  rect(13, 8, 5, 13, "#666")
  rect(-2, -25, 4, 3, sin(t * 6) > 0 ? white : red)
  oval(0, -4, 8, 8, white)
  oval(0, -4, 6, 6, "#333")
  path(
    [
      [-3, -4],
      [0, -7],
      [3, -4],
    ],
    white,
    1,
  )
  rect(0, -7, 1, 7, white)
  c.restore()
}
function squid(t: number) {
  for (let i = 0; i < 9; i++) {
    const a = t * 0.8 + i * 0.698
    const points: P[] = []
    for (let v = 0; v < 25; v++) {
      const b = a + 0.5 * sin(v * 0.2 + i + t * 3)
      points.push([cos(b) * (v + 3), sin(b) * (v + 3)])
    }
    path(points, "#aaa", 3)
    path(points, black, 2)
  }
  oval(0, 0, 13, 11, black)
  oval(0, 0, 8, 6, "#666", 1)
  for (const side of [-1, 1]) {
    oval(4 * side, -1, 2, 2.5, "#bbb")
    oval(4 * side, -1, 1.4, 1.1, black)
  }
}
function veil(t: number, spread: number) {
  // The mantle stays upright while the crown opens around the beak.
  const swell = 1.8 * sin(t * 3)
  for (const side of [-1, 1]) {
    for (let i = 1; i <= 4; i++) {
      const limb: P[] = []
      for (let j = 0; j <= 20; j++) {
        const k = j / 20
        const curl = sin(i * 1.3 + t * 2 + k * 5) * k * 6
        limb.push([
          side * (i * 3 + k * (i * 3 + 9 * spread) + curl),
          -5 + k * (66 - i * 7) - spread * k * k * (28 + 4 * i),
        ])
      }
      path(limb, "#767676", i === 1 ? 2 : 1)
      path(limb.slice(0, 13), black, i === 1 ? 4 : 2)
    }
  }
  const r = 16 + swell
  path(
    [
      [-r, -6],
      [-11, -21],
      [-4, -33],
      [0, -41],
      [6, -27],
      [13, -20],
      [r, -6],
      [11, 2],
      [-10, 2],
    ],
    black,
  )
  for (const side of [-1, 1]) {
    path(
      [
        [0, -39],
        [side * 11, -21],
        [side * r, -6],
        [side * 20, 5],
        [side * 9, 0],
      ],
      "#676767",
      1,
    )
    path(
      [
        [side * 3, -28],
        [side * 7, -15],
        [side * 7, -9],
      ],
      "#404040",
      1.5,
    )
    oval(side * 6, -6, 3, 5, "#aaa")
    oval(side * 6, -6, 2, 4, black)
  }
  oval(0, 0, 4, 3, "#333")
}
function ribbon(t: number, spread: number, deep: boolean) {
  const top: P[] = [],
    base: P[] = [],
    fin: P[] = []
  for (let i = 0; i <= 40; i++) {
    const x = i * 2.4,
      y = sin(t * 5 - x * 0.113) * x * 0.19 * (1 - spread * 0.48)
    const r = (1 - i / 41) * 5
    top.push([x, y - r])
    base.push([x, y + r])
    fin.push([x, y - r * (1.65 + 0.4 * sin(x * 0.14 + t * 3))])
  }
  if (deep) path([...fin, ...base.slice().reverse()], "#444")
  path([...top, ...base.reverse()], black)
  path(top, "#818181", 1)
  oval(-3, 0, 11, 5, black)
  oval(-7, -2, 1.4, 1, "#ccc")
  if (deep)
    for (const side of [-1, 1]) {
      c.beginPath()
      c.moveTo(-7, 1)
      c.quadraticCurveTo(0, side * 17, 23, side * (10 + 5 * sin(t * 2)))
      c.strokeStyle = "#888"
      c.lineWidth = 1
      c.stroke()
    }
}
function angler(t: number, spread: number) {
  const tail = 5 * sin(t * 4)
  path(
    [
      [18, -8],
      [39, tail - 3],
      [54, tail - 10],
      [51, tail],
      [54, tail + 9],
      [39, tail + 2],
      [19, 9],
    ],
    black,
  )
  oval(14, -2, 25, 18, black)
  oval(9, 7 + spread * 2, 19, 9, black)
  oval(2, -8, 3, 3, "#aaa")
  oval(2, -8, 1.8, 2.5, black)
  oval(21, 6 + 4 * sin(t * 3), 9, 5, "#333")
  const lure = -19 + sin(t * 2) * 3
  c.beginPath()
  c.moveTo(11, -17)
  c.bezierCurveTo(4, -39, lure, -37, lure, -14)
  c.strokeStyle = "#999"
  c.lineWidth = 1
  c.stroke()
  oval(lure, -13, 1.8, 2, white)
}
function monster(d: Dive, g: Gear, m: Dive["monsters"][number]) {
  const x = m.x,
    y = m.y - d.camera
  if (y < -110 || y > H + 110 || x < d.left - 110 || x > d.left + W + 110) return
  const distance = dist(d.player, m),
    age = d.pulse.age
  const scan = age < 1.65 && abs(dist(m, d.pulse) - g.range * Math.min(1, age * 0.85)) < 110
  const attacking = m.phase === "strike"
  const spread = attacking ? 1 : m.phase === "windup" ? 1 - clamp(m.timer, 0, 1) : 0
  const t = d.time + m.home.y * 0.017
  if (!scan && distance > 175) return
  c.save()
  c.translate(x, y)
  const deep = m.home.y > 3500
  if (m.kind === "squid" && !deep) {
    c.rotate(0.16 * sin(t * 2))
    veil(t, spread)
  } else {
    c.rotate(m.angle - PI)
    if (cos(m.angle) > 0 && m.kind === "angler") c.scale(1, -1)
    if (m.kind === "eel") ribbon(t, spread, deep)
    else if (m.kind === "squid") {
      c.scale(1 + spread * 0.4, 1 + spread * 0.4)
      squid(t)
    } else if (!deep) angler(t, spread)
    else {
      leviathan(t)
    }
  }
  c.restore()
}

function ray(x: number, y: number, size: number, t: number) {
  c.save()
  c.translate(x, y)
  c.scale(size, size)
  const lift = sin(t * 1.55)
  c.beginPath()
  c.moveTo(5, 1)
  c.bezierCurveTo(42, 2, 49, 11 * lift, 87, 8 * lift)
  c.lineWidth = 1.3
  c.strokeStyle = black
  c.stroke()
  for (const side of [-1, 1]) {
    const end = side * (23 + lift * 7) + lift * 7
    c.beginPath()
    c.moveTo(-25, 0)
    c.bezierCurveTo(-12, side * 9, 8, end, 24, end * 1.23)
    c.bezierCurveTo(11, end * 0.38, 21, side * 3, 31, 0)
    c.fillStyle = black
    c.fill()
  }
  oval(-5, 0, 28, 6, black)
  oval(-30, -3, 7, 1.4, black)
  oval(-30, 3, 7, 1.4, black)
  c.restore()
}
// A lantern whale's tail, fins and trailing feelers move on successive beats.
function whale(t: number, close: boolean) {
  const lift = 27 * sin(t - 0.7)
  const skin = close ? "#101f24" : "#0a1014"
  const rim = close ? "#306665" : "#162623"
  const vein = close ? "#528e89" : "#273a37"
  c.beginPath()
  c.moveTo(-55, 3)
  c.bezierCurveTo(-60, -31, -3, -39, 43, -38)
  c.bezierCurveTo(109, -37, 124, -10, 189, lift - 6)
  c.bezierCurveTo(200, lift - 18, 218, lift - 28, 237, lift - 26)
  c.quadraticCurveTo(210, lift - 9, 208, lift)
  c.quadraticCurveTo(216, lift + 20, 238, lift + 25)
  c.quadraticCurveTo(208, lift + 25, 189, lift + 6)
  c.bezierCurveTo(128, 7, 91, 41, 39, 37)
  c.quadraticCurveTo(-51, 36, -55, 3)
  c.fillStyle = skin
  c.fill()
  c.strokeStyle = rim
  c.lineWidth = 1.2
  c.stroke()
  for (let i = 0; i < 6; i++) {
    const u = i * 10
    c.beginPath()
    c.moveTo(24 + u, -18)
    c.quadraticCurveTo(53 + u, 3, 26 + u, 26)
    c.strokeStyle = i % 2 ? skin : rim
    c.lineWidth = 2
    c.stroke()
  }
  const wing = sin(t + 0.9) * 14
  c.beginPath()
  c.moveTo(42, 14)
  c.quadraticCurveTo(101, 21, 135, 48 + wing)
  c.quadraticCurveTo(69, 50 + wing, 42, 14)
  c.fillStyle = skin
  c.fill()
  c.stroke()
  for (let i = 0; i < 3; i++) {
    c.beginPath()
    c.moveTo(-49, 8 + i * 3)
    c.bezierCurveTo(7, 10 + i * 9, 10, 65 - i * 6, 119 + i * 17, 50 + i * 8 + 12 * sin(t - i))
    c.strokeStyle = i === 0 ? vein : rim
    c.lineWidth = 0.9
    c.stroke()
  }
  for (let i = 0; i < 33; i++) {
    const f = i / 33
    const y = -14 - 14 * sin(PI * f) + lift * f ** 3
    oval(-6 + f * 177, y + 3 * sin(t - i * 0.42), i % 5 ? 1.1 : 1.9, 1.2, i % 5 ? rim : vein)
  }
  const blink = clamp(5 + 6 * sin(t * 0.62), 0.1, 1)
  oval(-7, -2, 9, 6 * blink, rim)
  oval(-7, -2, 6, 5 * blink, close ? "#90f7d5" : vein)
  oval(-7 + sin(t), -2, 2, 5 * blink, black)
  if (close) rect(-10, -3, 2, 2, white)
}
function migration(d: Dive) {
  for (const [i, depth] of [475, 1840, 2750, 3920, 4780].entries()) {
    const y = (depth - d.camera) * 0.71
    if (y < -160 || y > H + 150) continue
    const beat = d.time * 0.68 + i
    const direction = i % 2 ? -1 : 1
    const track = 175 * sin(d.time * 0.084 + i * 4) + direction * (d.left - 648) * 0.17
    c.save()
    c.translate(W / 2 - direction * (52 + track), y + 12 * sin(beat * 0.7))
    c.scale(direction * (i % 3 === 0 ? 1.5 : 1.9), 1.5)
    const glint = c.createRadialGradient(50, 0, 18, 50, 0, 155)
    glint.addColorStop(0, "#255450b8")
    glint.addColorStop(1, "#25545000")
    oval(50, 0, 155, 155, glint)
    whale(beat, false)
    c.restore()
  }
}
function guardian(d: Dive) {
  const k = d.guardian.retreat,
    y = relay.y - d.camera
  if (d.guardian.passed || y < -90 || y > H + 100) return
  const t = d.time * 0.86
  c.save()
  c.translate(relay.x + 12 + 430 * k * k, y - 8 + sin(t) * 4)
  whale(t, true)
  c.restore()
}
function passage(d: Dive) {
  const k = 1 - d.passage / 5
  const x = d.player.x - d.left + (1 - 2 * k) * W * 0.82
  const y = d.player.y - d.camera - 35 + 12 * sin(k * PI * 2)
  ray(x, y, 2.85, d.time * 0.64)
}
function escapingAir(d: Dive) {
  if (d.hurt < 1) return
  const k = (2.4 - d.hurt) / 1.4
  seed = 519
  c.save()
  c.globalAlpha = 0.8 * (1 - k)
  for (let i = 0; i < 26; i++) {
    const x = d.player.x - d.left - 6 * d.facing + sin(i + k * 8) * (6 + 18 * k)
    const y = d.player.y - d.camera - 6 - k * (40 + rand() * 88)
    const r = 0.6 + rand() * 2.2
    oval(x, y, r, r, "#b6e3dd", 0.75)
  }
  c.restore()
}
function shade(d: Dive, g: Gear) {
  const frame = c.getImageData(0, 0, W, H),
    p = frame.data
  const x = d.player.x - d.left,
    y = d.player.y - d.camera
  const a = heading(d),
    u = cos(a) * d.facing,
    v = sin(a)
  const deep = clamp(d.camera / 950, 0, 1)
  const tinted = reefColors(Math.max(0, d.player.y / tile))
  const range = (23 + g.light * 1.48) * (1 - deep * 0.23),
    glow = (21 + g.light * 0.46) * (1 - deep * 0.25)
  const pulse = d.pulse,
    radius = g.range * Math.min(1, pulse.age * 0.85)
  const echo = clamp((1.65 - pulse.age) * 2, 0, 1)
  const entrance = clamp(1 - d.camera / 275, 0, 1)
  const crossing = d.passage > 0 ? sin((PI * d.passage) / 5) * 0.55 : 0
  const gateX = relay.x - d.left,
    gateY = relay.y + tile - d.camera
  const threat = g.predators
    ? d.monsters.find(
        (m) => (m.phase === "strike" || (m.phase === "windup" && m.timer < 0.32)) && clearPath(m, d.player, d.open),
      )
    : undefined
  const tx = threat ? threat.x - d.left : -500,
    ty = threat ? threat.y - d.camera : -500
  const flash = threat ? (threat.phase === "strike" ? 0.52 : 0.25 * (1 - threat.timer / 0.32)) : 0
  seed = 340
  for (let j = 0, i = 0; j < H; j++) {
    const dy = j - y,
      py = j + d.camera - pulse.y
    for (let k = 0; k < W; k++, i += 4) {
      const dx = k - x,
        px = k + d.left - pulse.x,
        sq = dx * dx + dy * dy
      const forward = dx * u + dy * v,
        side = dx * v - dy * u
      const cone =
        forward > 0 && forward < rays[Math.round((side / forward) * 40) + 15]
          ? Math.max(0, 1 - forward / range - (side * side) / (0.047 * forward * forward + 12))
          : 0
      const shaft = entrance * Math.max(0, 0.42 - (k - 205 + (j - 95) * 0.5) ** 2 / 26500 - (j - 75) ** 2 / 30000)
      const drift = entrance * Math.max(0, 0.51 - ((k + d.left - 766) ** 2 + (j + d.camera - 177) ** 2) / 1740)
      const falloff = Math.max(0, 1 - sq / (glow * glow))
      const ring = echo ? Math.max(0, 1 - abs(Math.sqrt(px * px + py * py) - radius) / 13) * echo : 0
      const gateLight = Math.max(0, 1 - ((k - gateX) ** 2 + (j - gateY) ** 2) / 2500)
      const lunge = threat ? Math.max(0, 1 - ((k - tx) ** 2 + (j - ty) ** 2) / 1250) * flash : 0
      const beam = Math.max(0.008, drift, shaft, falloff * 0.65, ring * 0.59, cone * 1.38, gateLight, lunge)
      const backlight = crossing * Math.max(0, 1 - (dx * dx + (dy + 35) ** 2 * 2) / 26000)
      const light = Math.min(1, Math.max(beam, backlight) + Math.max(0, 1 - sq / 570))
      const living = Math.max(0, p[i + 1] - p[i])
      const value = p[i] * light + living * (1 - deep * 0.2)
      const n = bayer[(k & 3) + ((j & 3) << 2)] / 16
      const h = (value * 8) / 255 + ((n - 0.48) * 1.19 + (rand() - 0.5) * 0.44) * Math.min(1, value / 10)
      const rgb = (living > 3 && light < 0.72 ? tinted : ramp)[clamp(Math.round(h), 0, 8)]
      p[i] = rgb[0]
      p[i + 1] = rgb[1]
      p[i + 2] = rgb[2]
    }
  }
  c.putImageData(frame, 0, 0)
}
function lights(d: Dive) {
  const cam = d.camera,
    t = d.time
  seed = 488
  for (let i = 0; i < 175; i++) {
    const x = (rand() * W - d.left * 0.58 + W * 4 + sin(t * 0.46 + i) * 3) % W
    const y = (rand() * H - cam * 0.77 - t * (1 + (i % 4))) % H
    c.globalAlpha = (0.31 + 0.19 * sin(t + i)) * (i % 9 ? 0.52 : 1)
    rect(x, y < 0 ? y + H : y, 1, 1, i % 3 ? "#6bbdb1" : "#e67d88")
  }
  c.globalAlpha = 1
  for (const h of wrecks) {
    const x = h.x - d.left,
      y = h.y - cam
    if (x < -32 || x > W + 32 || y < -12 || y > H + 84) continue
    halo(x, y, 25, "#67ffdf33")
    for (let i = 0; i < 16; i++) {
      const age = (i / 16 + t * (0.24 + (i % 3) * 0.06)) % 1
      const r = 1 + age * 2
      c.globalAlpha = 0.78 * (1 - age)
      oval(x + sin(i * 71 + t) * 8, y - 68 * age, r, r, "#acf2df", 0.7)
    }
    c.globalAlpha = 1
    if (d.wreckage > 0.48) {
      c.fillStyle = "#acebdc"
      c.font = "9px monospace"
      c.fillText("O2", x - 5, y + 14)
    }
  }
  for (const v of vents) {
    const x = v.x - d.left,
      y = v.y - cam
    if (x < -20 || x > W + 20 || y < -20 || y > H + 45) continue
    halo(x, y, 14, "#ff543c44")
    for (let j = 0; j < 6; j++) {
      const h = (t * 0.43 + j / 6) % 1
      c.globalAlpha = 0.8 - h * 0.74
      oval(x + sin(j + h * 8) * 5, y - h * 39, 1 + h, 1 + h, "#ffad8a", 0.8)
    }
    c.globalAlpha = 1
    c.fillStyle = "#ffd3b8"
    c.font = "9px monospace"
    c.fillText("O2", x - 5, y + 10)
  }
}
function sonar(d: Dive, g: Gear) {
  const age = d.pulse.age,
    radius = g.range * Math.min(1, age * 0.85)
  const points = d.path,
    aim = points[0],
    cam = d.camera
  c.save()
  c.translate(-d.left, -cam)
  if (age < 2.1) {
    const x0 = floor((d.pulse.x - radius) / tile),
      x1 = floor((d.pulse.x + radius) / tile)
    const y0 = floor((d.pulse.y - radius) / tile),
      y1 = floor((d.pulse.y + radius) / tile)
    c.globalAlpha = clamp(2.1 - age, 0, 1) * 0.66
    for (let j = y0; j <= y1; j++)
      for (let i = x0; i <= x1; i++) {
        if (!rock(i, j, d.open)) continue
        for (const [dx, dy] of [
          [1, 0],
          [0, 1],
          [-1, 0],
          [0, -1],
        ]) {
          if (rock(i + dx, j + dy, d.open)) continue
          for (let k = -tile / 2; k < tile / 2; k += 4) {
            const x = (i + 0.5 + dx / 2) * tile + dy * k,
              y = (j + 0.5 + dy / 2) * tile + dx * k
            if (Math.hypot(x - d.pulse.x, y - d.pulse.y) < radius) rect(x, y, 1 + abs(dy), 1 + abs(dx), "#fd6072")
          }
        }
      }
  }
  if (age < 1.65) {
    c.globalAlpha = clamp((1.65 - age) * 2, 0, 1) * 0.48
    oval(d.pulse.x, d.pulse.y, radius, radius, "#e6364a", 0.8)
  }
  if (age < 2.8) {
    c.globalAlpha = clamp(2.8 - age, 0, 1)
    let last = d.player
    for (const p of points) {
      const len = dist(last, p)
      for (let r = last === d.player ? 25 : 2; r < len; r += 8) {
        const x = last.x + ((p.x - last.x) * r) / len,
          y = last.y + ((p.y - last.y) * r) / len
        if (Math.hypot(x - d.pulse.x, y - d.pulse.y) > radius) break
        rect(x - 1, y - 1, 4, 4, "#123b39")
        rect(x, y, 2, 2, cyan)
      }
      if (dist(d.pulse, p) > radius) break
      last = p
    }
  }
  const target = d.target
  if (!signals.includes(target) && (dist(target, d.player) < 60 || (age < 2.4 && dist(target, d.pulse) < radius))) {
    c.globalAlpha = 0.9
    oval(target.x, target.y, 12 + sin(d.time * 4), 12 + sin(d.time * 4), "#ff8c78", 1)
  }
  c.globalAlpha = age < 2.4 ? 0.97 : 0.6
  c.translate(d.player.x, d.player.y)
  c.rotate(Math.atan2(aim.y - d.player.y, aim.x - d.player.x))
  path(
    [
      [27, -3],
      [32, 0],
      [27, 3],
    ],
    signals.includes(target) ? cyan : "#ffb5a5",
    1.7,
  )
  c.restore()
}
// Green above the base luminance carries the reef's own dim light through the dither pass.
function kelp(x: number, y: number, h: number, t: number, far: boolean) {
  const wave = t * 0.78 + x * 0.17
  const stalk: P[] = []
  const steps = Math.ceil(h / 9)
  const leaf = far ? "#162926" : "#214947",
    rib = far ? "#24413d" : "#457c73"
  for (let n = 0; n <= steps; n++) {
    const k = n / steps
    const u = x + k * (9 * sin(wave + k * 4) + 7 * sin(t * 0.55 + y * 0.1) + 11 * cos(x))
    const v = y - h * k
    stalk.push([u, v])
    if (!n) continue
    const side = n % 2 ? 1 : -1
    const reach = (0.8 + sin(k * PI) * 0.55) * Math.min(1, h / 100) * (11 + 5 * cos(x + n))
    const tip = u + side * reach,
      end = v - reach * (0.9 + 0.42 * sin(wave + n))
    c.beginPath()
    c.moveTo(u, v)
    c.bezierCurveTo(u + side * 3, v - reach, tip - side * 4, end + 1, tip, end - 4)
    c.bezierCurveTo(tip + side * 2, end + reach * 0.85, u + side * 4, v - 3, u, v)
    c.fillStyle = leaf
    c.fill()
    if (!far) {
      c.beginPath()
      c.moveTo(u, v)
      c.quadraticCurveTo(u + side * 3, v - reach * 0.6, tip, end - 3)
      c.strokeStyle = rib
      c.lineWidth = 0.77
      c.stroke()
      if (n % 4 === 2) oval(u + side * 2, v - 3, 1.3, 2, "#569890")
    }
  }
  path(stalk, rib, far ? 1 : 1.4)
}
function eelgrass(x: number, y: number, h: number, t: number, far: boolean) {
  const drift = sin(t * 0.71 + x * 0.04)
  for (let i = -2; i <= 2; i++) {
    const length = h * (0.85 - 0.14 * abs(i) + 0.13 * cos(i * 5 + x))
    const sway = (0.16 * drift + 0.14 * i) * length
    const tip = x + sway + length * 0.08 * sin(i + t * 0.93)
    const base = x + i * 2
    const bend = x + sway - length * 0.17 * cos(i + t * 0.72)
    const width = Math.min(5, length * 0.09)
    c.beginPath()
    c.moveTo(base, y)
    c.bezierCurveTo(base - width, y - length * 0.46, bend - width, y - length * 0.63, tip, y - length)
    c.bezierCurveTo(bend + width, y - length * 0.63, base + width, y - length * 0.46, base, y)
    c.fillStyle = far ? "#173732" : i % 2 ? "#255651" : "#326c62"
    c.fill()
    if (!far) {
      c.beginPath()
      c.moveTo(base, y)
      c.bezierCurveTo(base, y - length * 0.46, bend, y - length * 0.63, tip, y - length)
      c.lineWidth = 0.85
      c.strokeStyle = "#4e8f84"
      c.stroke()
    }
  }
}
function fan(x: number, y: number, size: number, t: number) {
  const sway = sin(t * 0.66 + x) * 0.14
  for (let i = -6; i <= 6; i++) {
    const a = i * 0.18 + sway,
      length = size * (0.89 + 0.12 * cos(i * 3 + x))
    const u = x + sin(a) * length,
      v = y - cos(a) * length
    c.beginPath()
    c.moveTo(x, y)
    c.quadraticCurveTo(x + (u - x) * 0.24, y - length * 0.55, u, v)
    c.lineWidth = 2.2
    c.strokeStyle = "#254742"
    c.stroke()
    oval(u, v, 1.5, 1.7, i % 3 ? "#518b84" : "#83c6bd")
  }
}
function sponges(x: number, y: number, t: number) {
  for (let i = -2; i <= 2; i++) {
    const h = 7 + 10 * (1 + sin(x + 2.4 * i))
    const u = x + 6 * i + sin(t * 0.53 + i) * 0.75,
      v = y - h
    path(
      [
        [x + i * 3, y + 2],
        [u, v],
      ],
      "#274848",
      6,
    )
    oval(u, v, 3.8, 2.5, "#48867b")
    oval(u, v, 2.5, 1.5, "#0a1316")
  }
}
function garden(d: Dive) {
  const t = d.time,
    cam = d.camera
  // Distant beds drift by more slowly than the solid ledges.
  const offset = (d.left - 648) * 0.51,
    depth = cam * 0.55
  for (let j = Math.max(0, floor(depth / 180) - 1); j <= floor((depth + H + 90) / 180); j++) {
    const stride = j === 0 ? 245 : 170
    for (let i = floor(offset / stride) - 1; i <= Math.ceil((offset + W) / stride); i++) {
      const x = i * stride + 64 + sin(j * 18 + i * 5) * 18 - offset
      const y = j * 180 + 274 - depth + cos(i * 2.5 + j * 5) * 24
      if (y < 0 || x < -90 || x > W + 90) continue
      const shallow = j < 6
      if (!shallow && (j + i) % 2) continue
      const h = shallow ? 130 + 62 * cos(j * 51 + i * 13) : 55
      if (y > H + h + 25) continue
      c.save()
      c.translate(x, y)
      c.globalAlpha = j === 0 ? 0.83 : 0.63
      for (let n = -3; n <= 3; n++) {
        const root = n * 11
        const height = h * (0.42 + 0.56 * abs(sin(n * 3.71 + i + 1)))
        if (!shallow && n % 2) fan(root, 0, height * 0.52, t + i)
        else if ((n + i) % 3 === 0) eelgrass(root, 0, height, t + i + j, j !== 0 || n < 0)
        else kelp(root, 0, height, t + i + j, true)
      }
      oval(0, 5, 53, 10, "#070707")
      c.restore()
    }
  }
}
function habitat(d: Dive) {
  const cam = d.camera,
    t = d.time
  const top = Math.max(0, floor(cam / tile) - 1)
  for (let j = top; j < Math.min(maze.length, top + 13); j++) {
    for (
      let i = Math.max(0, floor(d.left / tile) - 1);
      i < Math.min(maze[j].length, Math.ceil((d.left + W) / tile) + 1);
      i++
    ) {
      if (maze[j][i] !== "#" || maze[j - 1]?.[i] !== ".") continue
      const x = i * tile,
        y = j * tile - cam
      const h = j < 35 ? 162 : j < 71 ? 86 : 42
      if (y > H + h + 25 || y < 0) continue
      seed = 31 + i * 613 + j * 711
      if (j >= 75 && j < 95 && (i + j) % 3 === 0) {
        smoker(x + 24, y, t)
        continue
      }
      for (let n = 0; n < (j < 35 ? 4 : 2); n++) {
        const u = x + rand() * tile,
          v = y + 3
        const height = h * (0.32 + 0.68 * rand())
        if (j < 71 || n === 0) {
          if ((i + j + n) % 3 === 0) eelgrass(u, v, height, t, false)
          else kelp(u, v, height, t, false)
        }
        if (n === 1 || j > 72) {
          if ((i + j + n) % 3 === 0) sponges(u, v, t)
          else fan(u, v, 12 + rand() * 16, t)
        }
      }
    }
  }
}
function smoker(x: number, y: number, t: number) {
  for (let i = -1; i <= 1; i++) {
    const u = x + i * 12,
      h = 28 + 18 * cos(i * 5 + x),
      v = y - h
    path(
      [
        [u - 10, y + 2],
        [u - 5, v],
        [u + 5, v],
        [u + 8, y + 2],
      ],
      "#192924",
    )
    oval(u, v, 5, 2, "#73dfc5")
    for (let k = 0; k < 10; k++) {
      const a = (t * 0.4 + k * 0.1) % 1
      c.globalAlpha = 0.66 * (1 - a)
      const p = u + sin(4 * a + t + i) * 11 * a,
        q = v - 76 * a
      oval(p, q, 3 + 12 * a, 4 + 7 * a, "#2b4d43")
      rect(p + 6 * sin(k), q, 1, 2, "#7cd6c7")
    }
    c.globalAlpha = 1
  }
}
function slipstream(d: Dive) {
  for (const jet of currents) {
    if (jet.y + jet.radius < d.camera || jet.y - jet.radius > d.camera + H) continue
    seed = jet.y
    for (let i = 0; i < 106; i++) {
      const depth = jet.y + (rand() * 2 - 1) * jet.radius
      const speed = flow(depth)
      const span = W + 24
      const x = ((((rand() * span + speed * d.time * 1.6 - d.left) % span) + span) % span) - 12
      const y = depth - d.camera + sin(d.time * 1.15 + i) * 2.3
      const length = speed * (0.08 + rand() * 0.19)
      if (abs(length) < 1) continue
      rect(x, y, length, 1, "#254a45")
      rect(x + length, y, 1, 1, i % 4 ? "#40756f" : "#75c5b4")
    }
  }
}
export function paint(d: Dive, g: Gear) {
  const t = d.time,
    cam = d.camera,
    x = d.player.x,
    y = d.player.y - cam + sin(t * 2.2) * 1.9
  seed = 12
  water(cam, t, d.left)
  migration(d)
  garden(d)
  if (d.passage > 0) passage(d)
  slipstream(d)
  c.save()
  c.translate(-d.left, 0)
  salvage(d)
  habitat(d)
  capsule(cam, t)
  jelly(766 + sin(t * 0.7) * 6, 177 - cam + cos(t) * 5, t, 0.77)
  for (let j = Math.max(0, floor(cam / 158) - 1); j <= (cam + H + 40) / 158; j++) {
    for (let i = 0; i < 4; i++) {
      const u = 760 + ((j * 377 + i * 421) % 1560) - 680 + sin(t * 0.57 + j) * 10
      const v = j * 158 + 112 - cam + cos(t + i) * 7
      if (u > d.left - 30 && u < d.left + W + 30) jelly(u, v, t + j, 0.58 + 0.2 * (i % 3))
    }
  }
  if (g.predators) for (const m of d.monsters) monster(d, g, m)
  if (g.predators) guardian(d)
  cave(d)
  illuminate(d, g.light)
  diver(x, y, d, g.light)
  c.restore()
  shade(d, g)
  lights(d)
  escapingAir(d)
  sonar(d, g)
  objectives(d)
}
