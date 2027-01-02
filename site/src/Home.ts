import { wave } from "./Wave"
import { watchStars } from "./stars"
import { scale } from "./Scale"
import { jumps } from "./blood/Jump"
import { clicks, playSfx } from "./blood/bloodSfx"

const element = (selector: string) => document.querySelector<HTMLElement>(selector)!
const still = matchMedia("(prefers-reduced-motion: reduce)")

function taskChart() {
  const section = element("#bench")
  const get = <T extends HTMLElement = HTMLElement>(s: string) => section.querySelector<T>(s)!
  const field = get("#field"), filter = get<HTMLInputElement>("input")
  const limits = Array.from(section.querySelectorAll<HTMLButtonElement>("#limits button"))
  const nativeRows = Array.from(section.querySelectorAll<HTMLTableRowElement>("[data-native]"))
  const sample = (data: string) => {
    const [time, cost, total, ...counts] = data.split(",").map(Number)
    return { time, cost, total, counts }
  }
  let active: HTMLElement | undefined
  function show(row?: HTMLElement) {
    if (active === row) return
    active?.removeAttribute("data-tip")
    active = row
    if (!row) return
    const box = row.getBoundingClientRect()
    const overControls = row === field.firstElementChild && box.width < 780 && box.bottom + 80 < innerHeight
    row.dataset.tip = box.top < 80 || overControls ? "below" : "above"
  }
  const agents = Array.from(field.querySelectorAll<HTMLElement>(".runner"), el => {
    const button = el.querySelector("button")!
    let retap = false
    button.onpointerdown = e => { retap = e.pointerType !== "mouse" && active === el }
    el.onpointerenter = e => { if (e.pointerType === "mouse") show(el) }
    el.onpointerleave = e => { if (e.pointerType === "mouse" && active === el) show() }
    button.onfocus = () => { if (button.matches(":focus-visible")) show(el) }
    button.onblur = () => { if (active === el) show() }
    button.onclick = e => show(e.detail && retap ? undefined : el)
    const name = el.querySelector(".agent-name")!.textContent!
    const native = nativeRows.find(row => row.cells[0].firstChild!.textContent!.trim() === name)
    return { name, el, metrics: native?.dataset.native?.split(",").map(Number),
      values: native && Array.from(native.cells).slice(1).map(c => c.textContent!),
      version: native?.querySelector("span")!.textContent,
      samples: [sample(el.dataset.all!), sample(el.dataset.complete!)] }
  })
  document.addEventListener("pointerdown", e => { if (active && !active.contains(e.target as Node)) show() })
  document.addEventListener("keydown", e => { if (e.key === "Escape") show() })
  const me = agents.find(a => a.el.hasAttribute("data-self"))!
  const money = (n: number) => "$" + n.toFixed(6)
  let tab = 0, limit = 1

  function update() {
    show()
    const native = tab >= 2, solves = tab === 0, subset = Number(filter.checked)
    const data = (a: typeof me) => a.samples[subset]
    const score = (a: typeof me) => native ? a.metrics![tab-2] : solves ? data(a).counts[limit] : data(a).cost
    const rows = agents.filter(a => !native || a.metrics).sort((a,b) => solves ? score(b)-score(a) : score(a)-score(b))
    const when = limit === limits.length-1 ? "" : " within " + limits[limit].textContent
    const metric = ["Attempts solved" + when, "Cost per solve", "Size on disk", "First screen", "Memory at 2s"][tab]
    const title = document.createElement("strong"), result = document.createElement("mark")
    title.textContent = me.name
    result.className = "bs-stamp"
    result.textContent = native ? me.values![tab-2] : solves ? score(me) + " of " + data(me).total : money(score(me))
    get("#lede").replaceChildren(title, [" solved ", " cost ", " takes ", " started in ", " used "][tab], result,
      [when + ".", " per solve.", " on disk.", ".", " of memory."][tab])
    get(".task-copy").hidden = get(".task-results").hidden = get(".bs-foot label").hidden = native
    get(".native-metrics").hidden = !native
    get<HTMLAnchorElement>(".bs-foot-detail").href = native ? "./compare.json" : "./tasks.csv"
    section.querySelectorAll<HTMLTableElement>(".task-results table").forEach((table,i) => table.hidden = i !== subset)
    get("#limits").hidden = !solves
    limits.forEach((b,i) => b.ariaPressed = String(i === limit))
    get(".metric").hidden = solves
    get(".metric").textContent = metric + " ↓" + (native ? " · log scale" : "")
    get(".legend").textContent = solves ? "1 block = 1 attempt" : "vs " + me.name
    field.ariaLabel = metric
    field.style.setProperty("--blocks", String(solves ? data(me).total : 60))
    const baseline = score(me)
    const scale = (n: number) => native ? Math.log1p(n / baseline) : n
    const max = solves ? data(me).total : scale(score(rows[rows.length-1]))
    for (const a of rows) {
      const d = data(a), value = score(a), rate = 100 * scale(value) / max
      const labels = native ? ["version", "on disk", "startup", "RSS"] : ["overall", "median", "per solve"]
      const values = native ? [a.version!, ...a.values!] :
        [d.counts.at(-1) + "/" + d.total, d.time.toFixed(2) + " s", money(d.cost)]
      a.el.querySelector(".breakdown")!.replaceChildren(...values.map((value,i) => {
        const span = document.createElement("span"), label = document.createElement("small")
        label.textContent = labels[i]
        span.append(label, value)
        return span
      }))
      const fill = a.el.querySelector<HTMLElement>(".track span")!
      if (!still.matches && fill.style.width !== rate + "%") {
        fill.animate([{ width: fill.style.width }, { width: rate + "%" }], { duration: 260, easing: "ease-out" })
      }
      fill.style.width = rate + "%"
      a.el.querySelector("b")!.textContent = native ? a.values![tab-2] : solves ? value + "/" + d.total : money(value)
      a.el.querySelector(".relative")!.textContent = solves ? rate.toFixed(1) + "%" : (value / baseline).toFixed(2) + "×"
    }
    field.replaceChildren(...rows.map(a => a.el))
  }
  filter.onchange = () => { playSfx("tick"); update() }
  limits.forEach((button,i) => button.onclick = () => { if (limit !== i) { limit = i; update() } })
  update()
  return (index: number) => { tab = index; update() }
}

function tabs() {
  const metric = taskChart()
  const nativeStart = 2
  const zoom = scale(document.querySelector<HTMLCanvasElement>(".scale-field")!)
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
      if (section.id === "bench") metric(next)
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
      link.onclick = () => choose(i + nativeStart)
    })
  }
  window.addEventListener("blood-section", e => { active = (e as CustomEvent<HTMLElement>).detail })
  window.addEventListener("pointerdown", e => { active = (e.target as Element).closest("header,section") })
  window.addEventListener("keydown", e => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || (e.target as Element).closest("textarea,input,select")) return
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
watchStars()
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
