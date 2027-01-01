import { wave } from "./Wave"
import { scale } from "./Scale"
import { jumps } from "./blood/Jump"
import { clicks, playSfx } from "./blood/bloodSfx"

const element = (selector: string) => document.querySelector<HTMLElement>(selector)!
const still = matchMedia("(prefers-reduced-motion: reduce)")

function taskChart() {
  const chart = element(".task-metrics")
  const samples = chart.querySelectorAll<HTMLElement>(".task-sample")
  const filter = chart.querySelector<HTMLInputElement>("input")!
  const update = () => {
    samples[0].hidden = filter.checked
    samples[1].hidden = !filter.checked
    element("#bench").toggleAttribute("data-complete", filter.checked)
  }
  filter.onchange = update
  update()
  const views = Array.from(samples, sample => ({
    stats: sample.querySelectorAll<HTMLElement>(".task-stats :is(b,strong)"),
    points: sample.querySelectorAll<HTMLButtonElement>(".task-point"),
  }))
  function select(index: number) {
    for (const { points, stats } of views) {
      const point = points[index]
      points.forEach((p, i) => p.setAttribute("aria-pressed", String(i === index)))
      const values = [point.textContent!, point.dataset.score!, point.dataset.time!, point.dataset.cost!]
      stats.forEach((el, i) => el.textContent = values[i])
    }
  }
  for (const { points } of views) points.forEach((p, i) => p.onclick = () => select(i))
}

function tabs() {
  taskChart()
  const zoom = scale(document.querySelector<HTMLCanvasElement>(".scale-field")!)
  const values = Array.from(document.querySelectorAll<HTMLElement>("#bench [data-values], #bench [data-widths]"), el => {
    const bar = el.dataset.widths
    const labels = [bar ? el.style.width : el.textContent, ...(bar ?? el.dataset.values!).split("|")]
    return (i: number) => {
      if (bar) el.style.width = labels[i]!
      else {
        el.textContent = labels[i]
        if (!still.matches && el.matches(".bs-cell-right")) {
          el.animate([{ opacity: .35, transform: "translateY(.4em)" }, { opacity: 1, transform: "none" }], { duration: 210 })
        }
      }
    }
  })
  let active: HTMLElement | null = null
  const lists = Array.from(document.querySelectorAll<HTMLElement>("[role=tablist]"))
  for (const list of lists) {
    const section = list.closest<HTMLElement>("header,section")!
    const controls = Array.from(list.querySelectorAll("button"))
    const pages = section.querySelectorAll<HTMLElement>(".ink-scene")
    const edges = () => {
      list.toggleAttribute("data-less", list.scrollLeft > 2)
      list.toggleAttribute("data-more", list.scrollLeft + list.clientWidth < list.scrollWidth - 2)
    }
    list.addEventListener("scroll", edges, { passive: true })
    new ResizeObserver(edges).observe(list)
    let index = 0
    const choose = (next: number) => {
      if (index === next) return
      const button = controls[next]
      controls[index].tabIndex = -1
      controls[index].ariaSelected = "false"
      button.tabIndex = 0
      button.ariaSelected = "true"
      if (section.id === "bench") {
        section.querySelectorAll<HTMLElement>(".native-copy,.native-metrics").forEach(el => el.hidden = next === 0)
        section.querySelectorAll<HTMLElement>(".task-copy,.task-metrics").forEach(el => el.hidden = next !== 0)
        if (next) values.forEach(set => set(next - 1))
      }
      if (section.id === "scale") zoom(button)
      if (pages.length) {
        pages[index].inert = true
        pages[next].inert = false
        if (!still.matches) pages[next].animate([
          { opacity: 0, transform: "translateX(" + Math.sign(next - index) * 18 + "px)" },
          { opacity: 1, transform: "none" },
        ], { duration: 240, easing: "ease-out" })
      }
      index = next
    }
    controls.forEach((button, i) => button.onclick = () => choose(i))
    if (section.id === "bench") document.querySelectorAll<HTMLElement>(".bs-hero .wave a").forEach((link, i) => {
      link.onclick = () => choose(i + 1)
    })
  }
  window.addEventListener("blood-section", e => { active = (e as CustomEvent<HTMLElement>).detail })
  window.addEventListener("pointerdown", e => { active = (e.target as Element).closest("header,section") })
  window.addEventListener("keydown", e => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || (e.target as Element).closest("textarea,input")) return
    const step = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0
    const focused = (e.target as Element).closest<HTMLElement>("[role=tablist]")
    if (!step && !(focused && (e.key === "Home" || e.key === "End"))) return
    const visible = (el: HTMLElement) => el.getBoundingClientRect().bottom > 0 && el.getBoundingClientRect().top < innerHeight
    const list = focused ?? (active && visible(active) ? active.querySelector<HTMLElement>("[role=tablist]") : lists.find(visible))
    if (!list) return
    e.preventDefault()
    const controls = Array.from(list.querySelectorAll("button"))
    const current = controls.findIndex(b => b.tabIndex === 0)
    const next = step ? (current + step + controls.length) % controls.length : e.key === "Home" ? 0 : controls.length - 1
    controls[next].click()
    if (focused) controls[next].focus({ preventScroll: true })
    controls[next].scrollIntoView({ block: "nearest", inline: "nearest" })
  })
}

function terminal() {
  const box = element(".term"), launch = document.querySelector<HTMLButtonElement>(".launch")!, size = element(".term-size")
  const samples = document.querySelectorAll<HTMLButtonElement>(".sample")
  const expand = (big: boolean) => {
    box.toggleAttribute("data-big", big)
    document.documentElement.style.overflow = big ? "hidden" : ""
    size.textContent = big ? "shrink" : "expand"
    size.ariaExpanded = String(big)
  }
  if (typeof WebAssembly !== "object" || !("Suspending" in WebAssembly && "promising" in WebAssembly)) {
    box.dataset.state = "unsupported"
    launch.replaceWith("This terminal needs WebAssembly JSPI. Try Chrome, Edge or Safari 27.")
    size.hidden = true
    samples.forEach(b => b.disabled = true)
    return
  }
  const boot = async () => {
    box.dataset.state = "loading"
    launch.textContent = "Starting terminal…"
    launch.disabled = true
    const css = document.createElement("link")
    css.rel = "stylesheet"
    css.href = "./xterm.css"
    try {
      const [{ start }, module] = await Promise.all([
        import("./Try"), WebAssembly.compileStreaming(fetch(box.dataset.wasm!)),
        new Promise<void>((resolve, reject) => {
          css.onload = () => resolve()
          css.onerror = reject
          document.head.append(css)
        }),
        document.fonts.load('14px "Open Mono"'), document.fonts.load('700 14px "Open Mono"'),
      ])
      return start(box, module, () => playSfx("tick"))
    } catch (error) {
      console.error(error)
      box.dataset.state = "failed"
      css.remove()
      launch.textContent = "Could not start the terminal. Try again ↵"
      element(".term-screen").replaceChildren(launch)
      launch.disabled = false
      ready = undefined
    }
  }
  let ready: ReturnType<typeof boot> | undefined
  const open = async (command?: string) => {
    const focus = await (ready ??= boot())
    focus?.(command)
  }
  const nearby = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return
    nearby.disconnect()
    if (box.dataset.state === "idle") ready = boot()
  }, { rootMargin: "360px 0px" })
  nearby.observe(box)
  launch.onclick = () => open()
  size.onclick = () => { expand(!box.hasAttribute("data-big")); void open() }
  window.addEventListener("keydown", e => {
    if (e.key === "Escape" && box.hasAttribute("data-big") && !(e.target as Element).closest(".xterm")) expand(false)
  })
  samples.forEach(b => b.onclick = () => {
    box.scrollIntoView({ block: "center" })
    void open(b.textContent!)
  })
  document.querySelectorAll<HTMLAnchorElement>('a[href="#try"]').forEach(a => a.onclick = e => {
    if (!e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) void open()
  })
  const deepLink = () => { if (location.hash === "#try") void open() }
  window.addEventListener("hashchange", deepLink)
  deepLink()
}

function copyCommands() {
  document.querySelectorAll<HTMLElement>(".start-command").forEach(button => {
    const line = button.querySelector<HTMLElement>(".start-line")!
    const hint = button.querySelector<HTMLElement>(".bs-copy")!
    let timer = 0
    button.onclick = async () => {
      try {
        await navigator.clipboard.writeText(line.textContent!)
        hint.textContent = innerWidth <= 720 ? "done" : "copied"
        hint.setAttribute("data-copied", "")
        playSfx("copy")
      } catch {
        const range = document.createRange()
        range.selectNodeContents(line)
        getSelection()?.removeAllRanges()
        getSelection()?.addRange(range)
      }
      clearTimeout(timer)
      timer = window.setTimeout(() => { hint.textContent = "copy"; hint.removeAttribute("data-copied") }, 1500)
    }
  })
}

document.querySelectorAll<HTMLCanvasElement>(".wave canvas").forEach(wave)
clicks()
jumps()
tabs()
copyCommands()
terminal()

const power = document.querySelector<HTMLButtonElement>(".power")!
if ("WebGL2RenderingContext" in window) {
  const visible = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return
    visible.disconnect()
    void import("./machine").then(({ machine }) => machine(power)).catch(error => console.error(error))
  })
  visible.observe(power.parentElement!)
}

// Touch devices already have the SVG icons and CSS feedback.
if (!still.matches && matchMedia("(hover: hover) and (pointer: fine)").matches) {
  const header = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return
    header.disconnect()
    void import("./blood/Rubies").then(({ rubies }) => rubies()).catch(() => {})
  })
  header.observe(element(".masthead"))
}
