import { useEffect, useRef, type ReactNode } from "react"

const commands = " /help /diff /undo /redo /sandbox --mode ask git status git diff blood check blood build --release blood test race --check read edit write grep glob shell /model /connect ask --json /resume /compact /fork git add git commit "

export function Wave({ children, text = commands }: { children: ReactNode; text?: string }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current!, ctx = canvas.getContext("2d")
    const texture = document.createElement("canvas"), ink = texture.getContext("2d")
    if (!ctx || !ink) return
    const tags = Array.from(canvas.parentElement!.querySelectorAll("a"))
    const still = matchMedia("(prefers-reduced-motion: reduce)")
    let width = 0, height = 0, visible = false, frame = 0, last = 0, time = 0
    let pointer = 0, depth = 0, over = false

    function surface(x: number) {
      const u = x / Math.min(1200, width * 1.6)
      const swell = Math.sin(7 * u + time) * 16 + Math.sin(15 * u - time * 1.2) * 8
        + Math.sin(34 * u + time) * 3 + Math.sin(80 * u - time * 2) * 1.5
      const d = (x - pointer) / Math.min(72, width * .13)
      return Math.round(height * .38 + swell * Math.min(1, width / 720) + depth * Math.exp(-d * d))
    }

    const paint = () => {
      if (!width || !height) return
      ctx.clearRect(0, 0, width, height)
      ctx.drawImage(texture, 0, 0, width, height)
      for (let x = 0; x < width; x += 8) {
        const y = surface(x)
        ctx.clearRect(x, 0, 8, y + 26)
        ctx.fillStyle = "#ff4058"
        ctx.fillRect(x, y, 7, 16)
        ctx.fillStyle = "#c81d38"
        ctx.fillRect(x, y + 17, 7, 9)
      }
      tags.forEach((tag, i) => {
        if (tag.matches(":hover, :focus-visible")) return
        const x = width * (i + .5) / tags.length
        const tilt = Math.max(-3, Math.min(3, (surface(x + 35) - surface(x - 35)) * .35))
        tag.style.transform = `translateY(${surface(x)}px) rotate(${tilt}deg)`
      })
    }

    // Typeset once per size, then cut the crest out of the cached rows.
    const resize = () => {
      width = canvas.clientWidth
      height = canvas.clientHeight
      const ratio = Math.min(2, devicePixelRatio)
      canvas.width = texture.width = Math.round(width * ratio)
      canvas.height = texture.height = Math.round(height * ratio)
      ctx.scale(ratio, ratio)
      ink.scale(ratio, ratio)
      ink.font = '700 13px "OpenMono Kinky", monospace'
      const fade = ink.createLinearGradient(0, height * .4, 0, height)
      fade.addColorStop(0, "#eb1b39")
      fade.addColorStop(1, "#280f16")
      ink.fillStyle = fade
      const period = ink.measureText(text).width
      const row = text.repeat(1 + Math.ceil(width / period))
      for (let i = 0; i * 15 < height + 15; i++) ink.fillText(row, -Math.round(i * 173 % period), i * 15)
      paint()
    }
    const tick = (now: number) => {
      if (now - last >= 32) {
        const dt = Math.min(.06, (now - last) / 1000)
        last = now
        time += dt * .85
        depth += ((over ? 48 : 0) - depth) * dt * 9
        paint()
      }
      frame = requestAnimationFrame(tick)
    }
    const play = () => {
      cancelAnimationFrame(frame)
      if (visible && !still.matches) frame = requestAnimationFrame(tick)
      else { depth = 0; paint() }
    }
    const ripple = (e: PointerEvent) => {
      if (still.matches) return
      pointer = e.offsetX
      over = true
    }
    const leave = () => { over = false }
    const view = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; play() })
    const size = new ResizeObserver(resize)
    view.observe(canvas)
    size.observe(canvas)
    document.fonts.ready.then(() => { if (ref.current) resize() })
    still.addEventListener("change", play)
    canvas.addEventListener("pointermove", ripple)
    canvas.addEventListener("pointerdown", ripple)
    canvas.addEventListener("pointerleave", leave)
    return () => {
      cancelAnimationFrame(frame)
      view.disconnect()
      size.disconnect()
      still.removeEventListener("change", play)
      canvas.removeEventListener("pointermove", ripple)
      canvas.removeEventListener("pointerdown", ripple)
      canvas.removeEventListener("pointerleave", leave)
    }
  }, [text])
  return <div className="wave">
    <canvas ref={ref} aria-hidden="true"/>
    {children}
  </div>
}
