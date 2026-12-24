import { useEffect, useRef, useState } from "react"
import { advance } from "./blood/Spring"
import { Tabs } from "./blood/FeatureSections"
import { BloodMetricVal, BloodStamp } from "./blood/bloodUi"
import data from "./data.json"

const UNIT = 8192 // bytes a square stands for
const things = {
  fx: { tab: "fx", bytes: data.size.disk.fx, text: "of fx." },
  floppy: { tab: "floppy", bytes: 1_474_560, text: "of a floppy disk." },
  node: { tab: "node", bytes: data.node.bytes, text: "of Node.js alone." },
}
type Thing = keyof typeof things
const tabs = Object.entries(things).map(([id, t]) => [id, t.tab] as [Thing, string])
const squares = (bytes: number) => Math.ceil(bytes / UNIT)
const mine = squares(data.size.disk.typ0)

/** The largest pitch at which n squares fit in w by h. */
function pitch(n: number, w: number, h: number) {
  let p = Math.sqrt(w * h / n)
  while (Math.floor(w / p) * Math.floor(h / p) < n) p *= .995
  return Math.min(p, 26)
}

export function Scale() {
  const [thing, choose] = useState<Thing>("fx")
  const ref = useRef<HTMLCanvasElement>(null), goal = useRef(squares(things.fx.bytes)), kick = useRef(() => {})
  useEffect(() => { goal.current = squares(things[thing].bytes); kick.current() }, [thing])
  useEffect(() => {
    const canvas = ref.current!, c = canvas.getContext("2d")!, still = matchMedia("(prefers-reduced-motion: reduce)")
    // The count moves on a log scale, so every zoom takes the same time.
    let x = Math.log(goal.current), v = 0, raf = 0, last = 0
    const paint = () => {
      const dpr = devicePixelRatio, w = canvas.clientWidth, h = canvas.clientHeight, n = Math.exp(x)
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr)
      c.setTransform(dpr, 0, 0, dpr, 0, 0)
      const p = pitch(n, w, h), cols = Math.floor(w / p), side = Math.min(8, cols), size = p * .68
      // Ours is the block in the corner. The others fill the rest of each row.
      const ours = (i: number) => { const col = i % cols, row = Math.floor(i / cols); return col < side && row * side + col < mine }
      for (let i = 0, total = Math.round(n); i < total; i++) {
        const col = i % cols, row = Math.floor(i / cols), own = ours(i)
        c.fillStyle = own ? "#dc1f3a" : (col + row) % 2 ? "#45423d" : "#5b5750"
        c.fillRect(col * p, row * p, size, size)
      }
    }
    const tick = (now: number) => {
      const to = Math.log(goal.current)
      const next = advance(x, v, to, Math.min(.032, (now - last) / 1000), .55)
      last = now
      const done = still.matches || Math.abs(next.x - to) < .0005 && Math.abs(next.v) < .005
      x = done ? to : next.x; v = done ? 0 : next.v
      paint()
      raf = done ? 0 : requestAnimationFrame(tick)
    }
    kick.current = () => { if (!raf) { last = performance.now(); raf = requestAnimationFrame(tick) } }
    const ro = new ResizeObserver(paint)
    ro.observe(canvas)
    return () => { cancelAnimationFrame(raf); ro.disconnect() }
  }, [])
  const share = data.size.disk.typ0 / things[thing].bytes * 100
  return <section id="scale" className="bs-band" aria-label="Size to scale">
    <div className="bs-rail">
      <h2>to scale</h2>
      <p><BloodStamp className="speed-stamp"><BloodMetricVal value={{ n: share, d: share < 1 ? 2 : 1, suffix: "%" }}/></BloodStamp> {things[thing].text}</p>
    </div>
    <div className="bs-body">
      <Tabs items={tabs} value={thing} onChange={choose} label="Compare with"/>
      <p className="try scale-key">each square is 8 KB.</p>
      <canvas ref={ref} className="scale-field" role="img" aria-label={`${mine} red squares beside ${squares(things[thing].bytes)} for ${things[thing].tab}`}/>
    </div>
  </section>
}
