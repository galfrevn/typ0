import { advance } from "./blood/Spring"

const bayer = [0,8,2,10, 12,4,14,6, 3,11,1,9, 15,7,13,5]
const paper = ["#393432", "#615852", "#94847a"]

/** The largest pitch at which n squares fit in w by h. */
function pitch(n: number, w: number, h: number) {
  let p = Math.sqrt(w * h / n)
  while (Math.floor(w / p) * Math.floor(h / p) < n) p *= .995
  return Math.min(p, 26)
}

export function scale(canvas: HTMLCanvasElement) {
  const ink = ["#b4102a", getComputedStyle(canvas).getPropertyValue("--bs-red"), "#ff4856"]
  const mine = Number(canvas.dataset.mine)
  const section = canvas.closest("section")!
  const stamp = section.querySelector<HTMLElement>(".speed-stamp")!
  let goal = Number(section.querySelector<HTMLElement>("[data-count]")!.dataset.count)
  const c = canvas.getContext("2d")!, still = matchMedia("(prefers-reduced-motion: reduce)")
  const tile = document.createElement("canvas")
  tile.width = tile.height = 4
  const dots = tile.getContext("2d")!
  dots.fillRect(0, 0, 2, 2)
  dots.fillRect(2, 2, 2, 2)
  const grain = c.createPattern(tile, "repeat")!
  // The count moves on a log scale, so every zoom takes the same time.
  let x = Math.log(goal), v = 0, raf = 0, last = 0
  const paint = () => {
    const dpr = devicePixelRatio, w = canvas.clientWidth, h = canvas.clientHeight, n = Math.round(Math.exp(x))
    if (!w || !h) return
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr)
    c.setTransform(dpr, 0, 0, dpr, 0, 0)
    const p = pitch(n, w, h), cols = Math.floor(w / p), side = Math.min(8, cols), size = p * .68
    // Dither the wave across whole cells so every square still counts.
    for (let col = 0; col < cols; col++) {
      const u = col / cols
      const crest = .46 + .21 * Math.sin(u * 7 - .9) + .08 * Math.sin(u * 14)
      for (let row = 0; row * cols + col < n; row++) {
        const own = col < side && row * side + col < mine
        const threshold = bayer[(row % 4) * 4 + col % 4] / 16
        const distance = Math.abs((row + .5) * p / h - crest)
        const shade = own ? Math.max(0, 1.9 - (col + row) / 7) : .18 + 1.65 * Math.max(0, 1 - distance * 2.3)
        c.fillStyle = (own ? ink : paper)[Math.floor(shade + threshold)]
        c.fillRect(col * p, row * p, size, size)
      }
    }
    if (size > 5) {
      c.globalCompositeOperation = "source-atop"
      c.globalAlpha = Math.min(.23, (size - 5) * .04)
      c.fillStyle = grain
      c.fillRect(0, 0, w, h)
    }
  }
  const tick = (now: number) => {
    const to = Math.log(goal)
    const next = advance(x, v, to, Math.min(.032, (now - last) / 1000), .55)
    last = now
    const done = still.matches || Math.abs(next.x - to) < .0005 && Math.abs(next.v) < .005
    x = done ? to : next.x; v = done ? 0 : next.v
    paint()
    raf = done ? 0 : requestAnimationFrame(tick)
  }
  const size = new ResizeObserver(paint)
  const view = new IntersectionObserver(([entry]) => {
    if (entry.isIntersecting) {
      size.observe(canvas)
      view.disconnect()
    }
  }, { rootMargin: "300px" })
  view.observe(canvas)
  return (tab: HTMLElement) => {
    goal = Number(tab.dataset.count)
    stamp.textContent = tab.dataset.share!
    stamp.nextElementSibling!.textContent = tab.dataset.note!
    canvas.setAttribute("aria-label", `${mine} red squares out of ${goal} for ${tab.textContent}`)
    if (!raf) { last = performance.now(); raf = requestAnimationFrame(tick) }
  }
}
