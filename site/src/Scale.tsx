import { useEffect, useRef, useState } from "react"
import { advance } from "./blood/Spring"
import { Tabs } from "./blood/FeatureSections"
import { BloodMetricVal, BloodStamp } from "./blood/bloodUi"
import data from "./data.json"

const UNIT = 8192 // bytes a square stands for
const [project, ...rivals] = data.comparison.agents
const things = [
  ...rivals.map(a => ({ tab: a.name, bytes: a.size, text: `of the ${a.name} binary.` })),
  { tab: "floppy", bytes: 1_474_560, text: "of a floppy disk." },
  { tab: "node", bytes: data.node.bytes, text: "of Node.js alone." },
]
const tabs = things.map(({ tab }): [string, string] => [tab, tab])
const squares = (bytes: number) => Math.ceil(bytes / UNIT)
const mine = squares(project.size)

/** The largest pitch at which n squares fit in w by h. */
function pitch(n: number, w: number, h: number) {
  let p = Math.sqrt(w * h / n)
  while (Math.floor(w / p) * Math.floor(h / p) < n) p *= .995
  return Math.min(p, 26)
}

export function Scale() {
  const [tab, choose] = useState(things[0].tab)
  const thing = things.find(t => t.tab === tab)!
  const ref = useRef<HTMLCanvasElement>(null), goal = useRef(squares(thing.bytes)), kick = useRef(() => {})
  useEffect(() => { goal.current = squares(thing.bytes); kick.current() }, [thing])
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
  const share = project.size / thing.bytes * 100
  return <section id="scale" className="bs-band" aria-label="Size to scale">
    <div className="bs-rail">
      <h2>to scale</h2>
      <p><BloodStamp className="speed-stamp"><BloodMetricVal value={{ n: share, d: share < 1 ? 2 : 1, suffix: "%" }}/></BloodStamp> {thing.text}</p>
    </div>
    <div className="bs-body">
      <Tabs items={tabs} value={tab} onChange={choose} label="Compare with"/>
      <p className="try scale-key">each square is 8 KiB. red marks {project.name}.</p>
      <canvas ref={ref} className="scale-field" role="img" aria-label={`${mine} red squares out of ${squares(thing.bytes)} for ${thing.tab}`}/>
    </div>
  </section>
}
