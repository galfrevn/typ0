import { paint, canvas } from "./signals"
import { Dive, defaults, W, H, zone, clamp, dist, signals, type Point } from "./dive"
import { wake, mute, tension, silence, cue, audible } from "./sound"

const $ = (id: string) => document.getElementById(id) as HTMLButtonElement
const held = new Set<string>()
const restored = new Set<string>()
let pointer: (Point & { edge: number; side: number }) | undefined
let drag: number | undefined
let dive = new Dive(),
  muted = false,
  typing = false,
  paused = matchMedia("(prefers-reduced-motion: reduce)").matches
const gear = defaults
if (window.resumeDive) {
  const saved = JSON.parse(window.resumeDive)
  Object.assign(dive, saved.game, { found: new Set(saved.game.found) })
  muted = !!saved.muted
  paused = !!saved.paused
  if (!paused && !dive.result && Array.isArray(saved.controls?.keys)) {
    drag = saved.controls.drag
    for (const key of saved.controls.keys) {
      held.add(key)
      restored.add(key)
    }
  }
}
function snapshot(handoff = false) {
  const game = { ...dive, found: [...dive.found] }
  const controls = handoff && (held.size || drag !== undefined) ? { keys: [...held], drag } : undefined
  return JSON.stringify({ game, muted, paused, controls, blocked: dive.blocked })
}
function save() {
  parent.postMessage({ type: "save", snapshot: snapshot() }, "*")
}
function set(id: string, s: string) {
  if ($(id).textContent !== s) $(id).textContent = s
}
function beaconMeter() {
  const bars = $("beacons")
  if (bars.childElementCount !== signals.length)
    bars.replaceChildren(...signals.map(() => document.createElement("span")))
  for (let i = 0; i < signals.length; i++) bars.children[i].classList.toggle("lit", dive.found.has(i))
  set("count", dive.found.size + "/" + signals.length)
}
function ping() {
  if (paused || dive.result || typing) return
  wake()
  if (dive.ping()) cue("sonar")
}
$("ping").onclick = ping
function speaker() {
  const on = !muted && audible()
  const title = on ? "Mute sound" : "Enable sound"
  $("sound").title = title
  $("sound").setAttribute("aria-label", title)
  set("sound", title)
}
$("sound").onclick = () => {
  muted = !muted && audible()
  mute(muted)
  speaker()
  save()
}
if (muted) mute(true)
window.addEventListener("soundstate", speaker)
speaker()
function clearMovement() {
  held.clear()
  restored.clear()
  pointer = undefined
  drag = undefined
}
function reset() {
  dive = new Dive()
  paused = false
  clearMovement()
  silence(paused)
  wake()
  save()
  render()
}
function toggle() {
  if (dive.result) {
    reset()
    return
  }
  paused = !paused
  clearMovement()
  silence(paused)
  if (!paused) wake()
  save()
  render()
}
$("dive-menu").onclick = (e) => {
  if (!(e.target instanceof HTMLButtonElement)) return
  $("dive-menu").hidePopover()
  canvas.focus({ preventScroll: true })
}
$("motion").onclick = toggle
$("overlay").onclick = toggle
$("reset").onclick = reset

let firstView = true
window.addEventListener("message", (e) => {
  if (e.source !== parent) return
  if (e.data?.type === "viewport") {
    if (firstView && window.resumeDive) {
      if (dive.active && !paused && !dive.result) wake()
      // Keyup can land in the outgoing frame during a live edit.
      if (restored.size || drag !== undefined)
        setTimeout(() => {
          for (const key of restored) held.delete(key)
          restored.clear()
          if (drag !== undefined && !picture.hasPointerCapture(drag)) drag = undefined
        }, 450)
    }
    firstView = false
    split = e.data.split
    width = e.data.width
    height = e.data.height
    document.body.style.width = width + "px"
    document.body.style.height = height + "px"
    fit()
  }
  if (e.data?.type === "capture") e.ports[0]?.postMessage(snapshot(true))
  if (e.data?.type === "typing" && typing !== e.data.value) {
    typing = e.data.value
    if (typing) {
      $("dive-menu").hidePopover()
      clearMovement()
      dive.vx = dive.vy = 0
      save()
    }
  }
  if (e.data?.type === "key" && !typing) {
    window.dispatchEvent(
      new KeyboardEvent(e.data.down ? "keydown" : "keyup", {
        key: e.data.key,
        code: e.data.code,
        shiftKey: e.data.shiftKey,
        repeat: e.data.repeat,
      }),
    )
  }
})
window.addEventListener("blur", clearMovement)
document.addEventListener("visibilitychange", () => {
  if (document.hidden && dive.active && !dive.result && !paused) toggle()
})
function move() {
  if (typing || paused || dive.result) return false
  wake()
  dive.active = true
  return true
}
window.addEventListener("keydown", (e) => {
  if (typing || e.ctrlKey || e.metaKey || e.altKey) return
  const key = e.key.toLowerCase()
  if ($("dive-menu").matches(":popover-open")) {
    if (key === "escape") {
      e.preventDefault()
      $("dive-menu").hidePopover()
      $("options").focus()
      return
    }
    if (key === "tab" || key === " " || key === "enter") return
    $("dive-menu").hidePopover()
  }
  if (
    (key === "tab" && !e.shiftKey) ||
    ((key === "enter" || key === "/") && !(e.target instanceof HTMLButtonElement))
  ) {
    e.preventDefault()
    if (!e.repeat) parent.postMessage({ type: "agent", commands: key === "/" }, "*")
    return
  }
  if (key === "escape" && split) {
    if (!e.repeat) parent.postMessage({ type: "close-code" }, "*")
    return
  }
  if (key === "escape" || key === "p") {
    if (!e.repeat) toggle()
    return
  }
  if (key === " " && !(e.target instanceof HTMLButtonElement)) {
    e.preventDefault()
    if (!e.repeat) ping()
    return
  }
  if (!["w", "a", "s", "d", "arrowleft", "arrowup", "arrowdown", "arrowright"].includes(key)) return
  e.preventDefault()
  if (move()) {
    restored.delete(key)
    held.add(key)
    pointer = undefined
  }
})
window.addEventListener("keyup", (e) => held.delete(e.key.toLowerCase()))
function aim(e: PointerEvent) {
  const b = canvas.getBoundingClientRect()
  const y = clamp(((e.clientY - b.top) * H) / b.height, 0, H)
  const pos = { x: dive.left + clamp(((e.clientX - b.left) * W) / b.width, 0, W), y: y + dive.camera }
  const beacon = signals.find((s, i) => !dive.found.has(i) && dist(pos, s) < 22)
  const x = pos.x - dive.left
  pointer = beacon
    ? { ...beacon, edge: 0, side: 0 }
    : {
        ...pos,
        edge: e.clientY < 45 || y < 34 ? -1 : e.clientY > height - 72 || y > H - 34 ? 1 : 0,
        side: e.clientX < 35 || x < 36 ? -1 : e.clientX > width - 35 || x > W - 36 ? 1 : 0,
      }
}
const picture = canvas.parentElement!
picture.onpointerdown = (e) => {
  if (e.target === $("overlay")) return
  if (!move()) return
  canvas.focus({ preventScroll: true })
  picture.setPointerCapture(e.pointerId)
  drag = e.pointerId
  aim(e)
}
picture.onpointermove = (e) => {
  if (typing || e.pointerId !== drag) return
  if (!picture.hasPointerCapture(e.pointerId)) {
    if (!e.buttons) {
      drag = undefined
      return
    }
    picture.setPointerCapture(e.pointerId)
  }
  aim(e)
}
picture.onpointercancel = clearMovement
picture.onlostpointercapture = () => {
  drag = undefined
  if (pointer?.side) {
    pointer.x = dive.left + (pointer.side > 0 ? W : 0)
    pointer.side = 0
  }
  if (pointer?.edge) {
    pointer.y = dive.camera + (pointer.edge > 0 ? H : 0)
    pointer.edge = 0
  }
}
function update(dt: number) {
  const key = (a: string, b: string) => Number(held.has(a) || held.has(b))
  let dx = key("d", "arrowright") - key("a", "arrowleft"),
    dy = key("s", "arrowdown") - key("w", "arrowup")
  if (pointer) {
    dx = (pointer.x - dive.player.x) / 20
    dy = (pointer.y - dive.player.y) / 20
    if (pointer.side) dx = pointer.side * 6
    if (pointer.edge) dy = pointer.edge * 6
    else if (!pointer.side && dist(pointer, dive.player) < 2) pointer = undefined
  }

  const count = dive.found.size,
    hurt = dive.hurt,
    passage = dive.passage,
    warning = dive.warning,
    blocked = dive.blocked
  dive.step(dt, typing ? 0 : dx, typing ? 0 : dy, gear)
  tension(dive.proximity, gear.oxygen - dive.spent, dive)
  if (dive.passage > passage) cue("passage")
  else if (dive.hurt > hurt) cue("strike", dive.bearing)
  else if (dive.warning && !warning) {
    cue("warning", dive.bearing)
  }
  if (dive.found.size > count) cue("signal")
  if (!blocked && dive.blocked) cue("door")
  if (dive.result || dive.found.size > count) save()
}
// Keep the diver in the viewport when a narrow screen crops the water.
let split = false,
  width = innerWidth,
  height = innerHeight
function fit() {
  const scale = Math.min(Math.max(width / W, height / H), width / 260, height / 190)
  const w = Math.round(W * scale),
    h = Math.round(H * scale)
  const offset = (space: number, pos: number, size: number) =>
    Math.round(space > 0 ? space / 2 : clamp(size / 2 - pos * scale, space, 0)) + "px"
  canvas.style.width = w + "px"
  canvas.style.height = h + "px"
  canvas.classList.toggle("portrait", h < height)
  canvas.style.left = offset(width - w, dive.player.x - dive.left, width)
  canvas.style.top = offset(height - h, dive.player.y - dive.camera, height)
}
function render() {
  fit()
  paint(dive, gear)
  const overlay = $("overlay")
  overlay.hidden = !paused && !dive.result
  if (!overlay.hidden) set("overlay", dive.result ? dive.result + "\nDive again" : "Paused · Resume")
  const b = $("motion")
  set("motion", paused ? "Resume" : "Pause")
  b.disabled = !!dive.result
  const title = paused ? "Resume" : "Pause"
  if (b.title !== title) {
    b.title = title
    b.setAttribute("aria-label", title)
  }
  const remaining = Math.ceil(Math.max(0, gear.oxygen - dive.spent))
  set("air", remaining + " s")
  const oxygen = document.getElementById("oxygen") as HTMLMeterElement
  oxygen.value = remaining / Math.max(1, gear.oxygen)
  oxygen.parentElement!.classList.toggle("low", remaining < 19)
  oxygen.parentElement!.classList.toggle("filling", dive.refilling)
  beaconMeter()
  set("zone", zone(dive.player.y))
  const drift = Math.abs(dive.current)
  const strength = Math.min(3, Math.ceil(drift / 13))
  const contact = dive.guardian?.near && !dive.guardian.passed
  const reading = contact ? "Large contact" : dive.wreckage > 0.35 ? "Hull echo" : ""
  set("water", drift > 5 ? (dive.current < 0 ? "‹".repeat(strength) + " Drift" : "Drift " + "›".repeat(strength)) : "")
  set("echo", reading)
  $("echo").classList.toggle("contact", contact)
  const meters = Math.round(dist(dive.target, dive.player) / 3)
  const name = dive.blocked ? "Gate" : dive.found.size === signals.length ? "Pod" : "Beacon"
  const range = name + " " + meters + " m"
  $("ping").disabled = dive.pulse.age < 3 || paused || !!dive.result
  $("ping").style.setProperty("--charge", Math.min(100, (dive.pulse.age / 3) * 100) + "%")
  set("depth", Math.round((dive.player.y - 33) / 3) + " m")

  const hint = dive.active
    ? dive.hint
    : matchMedia("(pointer: coarse)").matches
      ? "Drag to swim"
      : "WASD or drag to swim"
  const showRange = dive.active && !hint && !dive.result
  set("range", showRange ? range : "")
  set("goal", showRange || dive.result ? "" : hint)
  $("goal").classList.toggle(
    "danger",
    !!(contact || dive.blocked || dive.hurt || remaining < 19 || dive.proximity > 0.62),
  )
}
let last = 0,
  savedAt = 0
function tick(now: number) {
  if (now - last >= 1000 / 30 - 1) {
    if (!paused && !dive.result) {
      update(Math.min(0.07, (now - last) / 1000))
      render()
      if (dive.active && now - savedAt > 750) {
        save()
        savedAt = now
      }
    }
    last = now
  }
  requestAnimationFrame(tick)
}
silence(paused)
render()
requestAnimationFrame(tick)
