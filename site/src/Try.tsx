import { useEffect, useRef, useState } from "react"
import { playSfx } from "./blood/bloodSfx"
import { EV, supported, type Host } from "./term/host"
import { useNear } from "./sheet"
import data from "./data.json"

const SPAN = 12_000 // ms of history in the trace
const LANES = [["keys", EV.stdin], ["model", EV.net], ["shell", EV.proc], ["timer", 0]] as const
const THEME = { background: "#0c0c0c", foreground: "#e3e1dd", cursor: "#dc1f3a", selectionBackground: "#dc1f3a66" }
type Wake = { at: number; events: number }

/** One tick for every time the program's only loop woke up. */
function Trace({ wakes }: { wakes: { current: Wake[] } }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current!, c = canvas.getContext("2d")!
    let raf = 0, last = 0, visible = false
    const draw = (now: number) => {
      raf = visible ? requestAnimationFrame(draw) : 0
      if (now - last < 32) return
      last = now
      const dpr = devicePixelRatio, w = canvas.clientWidth, h = canvas.clientHeight, row = h / LANES.length
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr) }
      c.setTransform(dpr, 0, 0, dpr, 0, 0)
      c.clearRect(0, 0, w, h)
      while (wakes.current[0] && now - wakes.current[0].at > SPAN) wakes.current.shift()
      c.fillStyle = "#24221f"
      for (let i = 0; i < LANES.length; i++) for (let x = i % 2 * 3; x < w; x += 6) c.fillRect(x, row * (i + .5) - .5, 1, 1)
      for (const { at, events } of wakes.current) LANES.forEach(([, bit], i) => {
        if (bit ? !(events & bit) : events) return
        c.fillStyle = bit ? "#dc1f3a" : "#77736c"
        c.fillRect(Math.round(w - (now - at) / SPAN * w), row * i + 3, 2, row - 6)
      })
    }
    const io = new IntersectionObserver(([e]) => { visible = !!e?.isIntersecting; if (visible && !raf) raf = requestAnimationFrame(draw) })
    io.observe(canvas)
    return () => { visible = false; cancelAnimationFrame(raf); io.disconnect() }
  }, [])
  return <div className="trace">
    <div className="trace-lanes" aria-hidden="true">{LANES.map(([name]) => <span key={name}>{name}</span>)}</div>
    <canvas ref={ref} role="img" aria-label="Each time the program woke up in the last 12 seconds, by cause"/>
  </div>
}

export function Try() {
  const box = useRef<HTMLDivElement>(null), screen = useRef<HTMLDivElement>(null)
  const host = useRef<Host | null>(null), focus = useRef(() => {}), wakes = useRef<Wake[]>([])
  const [state, setState] = useState<"idle" | "live" | "unsupported" | "failed">("idle")
  const [big, setBig] = useState(false)
  const near = useNear(box)

  useEffect(() => {
    if (!near) return
    if (!supported()) { setState("unsupported"); return }
    let gone = false, stop = () => {}
    void (async () => {
      const [{ Terminal }, { FitAddon }, { Host }, module] = await Promise.all([
        import("@xterm/xterm"), import("@xterm/addon-fit"), import("./term/host"),
        WebAssembly.compileStreaming(fetch("./typ0.wasm")),
        document.fonts.load('14px "Open Mono"'), document.fonts.load('700 14px "Open Mono"'),
      ])
      if (gone) return
      const term = new Terminal({
        fontFamily: '"Open Mono", Menlo, monospace', fontSize: innerWidth < 560 ? 11 : 14, lineHeight: 1.25, convertEol: true, scrollback: 2000,
        cursorBlink: true, cursorInactiveStyle: "outline", fontWeightBold: "700",
        theme: THEME,
      })
      const fit = new FitAddon()
      term.loadAddon(fit)
      screen.current!.replaceChildren()
      term.open(screen.current!)
      fit.fit()
      // The wheel scrolls the page until the reader has clicked into the terminal.
      let clicked = false
      const click = (e: PointerEvent) => { clicked = box.current?.contains(e.target as Node) ?? false }
      addEventListener("pointerdown", click)
      term.attachCustomWheelEventHandler(() => clicked)
      // Ready to type: it has the keyboard while it is in view and nothing else does. Not on touch screens, where a keyboard would pop up.
      const free = () => document.activeElement === document.body || document.activeElement === null
      const view = new IntersectionObserver(([e]) => {
        if (e!.isIntersecting && free()) term.focus()
        else if (!e!.isIntersecting) term.blur()
      }, { threshold: .4 })
      if (matchMedia("(hover: hover) and (pointer: fine)").matches) view.observe(box.current!)
      const key = (e: KeyboardEvent) => {
        if (!free() || e.key.length !== 1 || e.key === " " || e.ctrlKey || e.metaKey || e.altKey) return
        e.preventDefault()
        term.focus()
        term.input(e.key)
        box.current!.scrollIntoView({ block: "center" })
      }
      addEventListener("keydown", key)
      // The program keeps its input on the last rows, so the text above has to move with the bottom edge.
      const below = () => term.rows - 1 - term.buffer.active.cursorY
      const size = new ResizeObserver(() => {
        const old = below(), { cols, rows } = term
        fit.fit()
        if (cols === term.cols && rows === term.rows) return
        const gap = below() - old
        term.write(gap > 0 ? `\x1b7\x1b[${gap}T\x1b8` : `\x1b7\x1b[${term.rows};1H${"\n".repeat(-gap)}\x1b8`)
        host.current?.resize()
      })
      size.observe(screen.current!)
      focus.current = () => term.focus()
      // /copy
      term.parser.registerOscHandler(52, data => {
        const text = new TextDecoder().decode(Uint8Array.from(atob(data.slice(data.indexOf(";") + 1)), c => c.charCodeAt(0)))
        void navigator.clipboard?.writeText(text).catch(() => {})
        return true
      })
      // /theme. Rows from before keep the colors they were written in, so on another ground those that got too pale are corrected.
      term.parser.registerOscHandler(10, data => {
        const [foreground, background, cursor] = data.split(";")
        if (!background || !cursor) return false
        term.options.theme = { ...THEME, foreground, background, cursor, selectionBackground: cursor + "66" }
        term.options.minimumContrastRatio = background === THEME.background ? 1 : 3
        box.current?.style.setProperty("--ground", background)
        return true
      })
      let ended: (() => void) | null = null
      term.onData(data => {
        if (ended) { ended(); return }
        if (data.length === 1 || data === "\x7f") playSfx("tick")
        host.current?.type(data)
      })
      stop = () => {
        host.current?.quit(); size.disconnect(); view.disconnect(); term.dispose()
        removeEventListener("pointerdown", click); removeEventListener("keydown", key)
      }
      setState("live")
      while (!gone) {
        const next: Host = new Host(term, host.current?.left)
        next.onWake = events => { wakes.current.push({ at: performance.now(), events }) }
        host.current = next
        await next.start(module).catch(e => {
          console.error(e)
          term.write("\n\x1b[31mthe program stopped, and that is our fault\x1b[0m\n")
        })
        if (gone) return
        term.write("\n\x1b[90mpress any key to start again\x1b[0m\n")
        await new Promise<void>(done => { ended = done })
        ended = null
        term.reset()
      }
    })().catch(e => { console.error(e); if (!gone) setState("failed") })
    return () => { gone = true; stop() }
  }, [near])

  useEffect(() => {
    if (!big) return
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" && !box.current?.contains(document.activeElement)) setBig(false) }
    addEventListener("keydown", key)
    document.documentElement.style.overflow = "hidden"
    return () => { removeEventListener("keydown", key); document.documentElement.style.overflow = "" }
  }, [big])

  return <section id="try" className="bs-band bs-band-first" aria-label="Try it">
    <div className="bs-rail">
      <h2>try it</h2>
      <p>Try <code>!ls</code> or <code>!cat README.md</code> in the sample project without an API key.</p>
      <p>AI prompts here need a Vercel AI Gateway key. The CLI also supports local models via Ollama and LM Studio.</p>
    </div>
    <div className="bs-body">
      <div className="term" ref={box} data-big={big ? "" : undefined} data-state={state}>
        <div className="term-bar">
          <span className="term-dots" aria-hidden="true"><i/><i/><i/></span>
          <span className="term-title">~/paperboy</span>
          <button type="button" className="term-size" onClick={() => { setBig(!big); focus.current() }}>{big ? "shrink" : "expand"}</button>
        </div>
        <div className="term-screen" ref={screen}><pre>{state === "unsupported"
          ? "this browser cannot run it yet.\nit needs WebAssembly JSPI: Chrome, Edge or Safari 27."
          : state === "failed" ? "the terminal did not start. reload to try again." : `Ø v${data.version} · Run /help for commands\n\n┃`}</pre></div>
      </div>
      <Trace wakes={wakes}/>
    </div>
  </section>
}
