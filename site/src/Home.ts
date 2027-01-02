import { wave } from "./Wave"
import { watchStars } from "./stars"
import { scale } from "./Scale"
import { jumps } from "./blood/Jump"
import { clicks, playSfx } from "./blood/bloodSfx"

const element = (selector: string) => document.querySelector<HTMLElement>(selector)!
const still = matchMedia("(prefers-reduced-motion: reduce)")

type Position = { x: number, y: number, left: number, top: number, endX: number, endY: number }
type PlotPoint = Position & { width: number, height: number, tag: HTMLElement, dot: HTMLElement, line: HTMLElement }

// Keep the measured coordinates fixed. Move the labels around crowded points.
function arrange(points: PlotPoint[], width: number, height: number, pad: number) {
  const placed: PlotPoint[] = []
  const clamp = (n: number, lo: number, hi: number) => Math.max(lo, Math.min(n, hi))
  const directions = [[0,-1],[0,1],[1,0],[-1,0],[.65,-1],[-.65,-1],[.65,1],[-.65,1],[1,.65],[1,-.65],[-1,.65],[-1,-.65]]
  const order = points.map(p => ({ p, space: Math.min(...points.filter(q => q !== p).map(q => Math.hypot(q.x-p.x, q.y-p.y))) }))
  for (const { p } of order.sort((a,b) => a.space-b.space || b.p.width-a.p.width)) {
    let best = Infinity
    for (let gap = width < 530 ? 27 : 34; gap < 190; gap += 7) {
      for (const [dx,dy] of directions) {
        const left = clamp(p.x + dx * (p.width/2 + gap) - p.width/2, pad+2, width-p.width-2)
        const top = clamp(p.y + dy * (p.height/2 + gap) - p.height/2, 1, height-p.height-3)
        const right = left+p.width, bottom = top+p.height
        const endX = clamp(p.x, left+4, right-4), endY = clamp(p.y, top+3, bottom-3)
        const dist = Math.hypot(endX-p.x, endY-p.y)
        let cost = dist + gap*.12 + (dx && dy ? 9 : 0) + (dy ? 0 : 4)
        if (p === points[0] && dy !== 1) cost += 26
        if (top < points[0].y+5 && bottom > points[0].y-5 && right > points[0].x) cost += 44
        if (p !== points[0] && left < points[0].x+4 && right > points[0].x-4 && top < points[0].y) cost += 26
        if (cost >= best) continue
        for (const q of placed) {
          if (q.left+q.width+8 > left && q.left-8 < right && q.top+q.height+11 > top && q.top-11 < bottom) cost += 15000
          for (let t=.1; t<1; t+=.1) {
            const x = p.x+t*(endX-p.x), y = p.y+t*(endY-p.y)
            const u = q.x+t*(q.endX-q.x), v = q.y+t*(q.endY-q.y)
            if (x > q.left-3 && x < q.left+q.width+3 && y > q.top-3 && y < q.top+q.height+3) cost += 150
            if (u > left-3 && u < right+3 && v > top-3 && v < bottom+3) cost += 150
          }
        }
        for (const q of points) {
          const d = q === p ? 16 : 13
          if (q.x > left-d && q.x < right+d && q.y > top-d && q.y < bottom+d) cost += 8000
          if (q === p) continue
          const t = clamp(((q.x-p.x)*(endX-p.x)+(q.y-p.y)*(endY-p.y))/(dist*dist || 1), 0, 1)
          if (Math.hypot(q.x-p.x-t*(endX-p.x), q.y-p.y-t*(endY-p.y)) < 7) cost += 65
        }
        if (cost < best) {
          best = cost
          Object.assign(p, { left, top, endX, endY })
        }
      }
    }
    placed.push(p)
  }
}

function taskChart() {
  const section = element("#bench")
  const get = <T extends HTMLElement = HTMLElement>(s: string) => section.querySelector<T>(s)!
  const field = get("#field"), grid = get("#grid"), ink = get("#wash")
  const frontier = section.querySelector<SVGPathElement>(".frontier path")!
  const drops = section.querySelector<SVGElement>(".ink-drops")!
  const filter = get<HTMLInputElement>("input"), picker = get<HTMLSelectElement>("select")
  const limits = Array.from(section.querySelectorAll<HTMLButtonElement>("#limits button"))
  const stats = Array.from(section.querySelectorAll<HTMLElement>(".task-stats strong"))
  const nativeRows = Array.from(section.querySelectorAll<HTMLTableRowElement>("[data-native]"))
  const agents = Array.from(section.querySelectorAll<HTMLElement>(".point"), el => {
    const tag = el.querySelector<HTMLButtonElement>(".tag")!, name = tag.textContent!
    const native = nativeRows.find(row => row.cells[0].firstChild!.textContent!.trim() === name)
    const [bytes, startup, rss] = native?.dataset.native?.split(",").map(Number) ?? []
    const sample = (data: string) => {
      const [time, cost, total, ...counts] = data.split(",").map(Number)
      return { time, cost, total, counts }
    }
    const dot = el.querySelector<HTMLElement>(".dot")!, line = el.querySelector<HTMLElement>(".leader")!
    return { name, el, tag, dot, line, native, disk: bytes/1e6, startup, memory: rss/1e6,
      samples: [sample(el.dataset.all!), sample(el.dataset.complete!)] }
  })
  let tab = 0, limit = 1, selected = agents[0], frame = 0, width = 0
  const live = new Map<HTMLElement, Position>()
  const data = (agent: typeof selected) => agent.samples[Number(filter.checked)]
  const solves = (agent: typeof selected) => data(agent).counts[tab === 1 ? limit : 4]
  const money = (n: number) => "$" + n.toFixed(6)
  const time = (n: number) => n.toFixed(2) + " s"
  const when = () => tab === 1 && limit !== 4 ? " within " + limits[limit].textContent : ""
  function select(agent: typeof selected) {
    selected = agent
    const a = data(agent), count = solves(agent), native = tab >= 2
    const labels = native ? ["on disk", "first screen", "memory"] : [when() ? "in time" : "success rate", "median time", "cost / solve"]
    const values = native ? Array.from(agent.native!.cells).slice(1).map(c => c.textContent!) :
      [(100 * count / a.total).toFixed(1) + "%", time(a.time), money(a.cost)]
    stats.forEach((el,i) => {
      el.previousElementSibling!.textContent = labels[i]
      el.textContent = values[i]
      el.classList.toggle("active", i === [2,0,0,1,2][tab])
    })
    get(".task-agent b").textContent = picker.value = agent.name
    get(".task-agent span").textContent = native ? agent.native!.querySelector("span")!.textContent : count + "/" + a.total + " solved" + when()
    for (const a of agents) {
      a.el.classList.toggle("selected", a === agent)
      a.tag.ariaPressed = String(a === agent)
    }
  }

  function update(duration = 0) {
    const native = tab >= 2, deadline = tab === 1
    const rows = native ? agents.filter(a => a.native) : agents
    const me = agents[0]
    const score = (a: typeof me) => native ? [a.disk,a.startup,a.memory][tab-2] : -solves(a)
    const next = rows.slice(1).sort((a,b) => score(a)-score(b))[0]
    const lede = get("#lede")
    const title = document.createElement("strong"), result = document.createElement("strong")
    title.textContent = me.name
    result.textContent = native ? me.native!.cells[tab-1].textContent : solves(me) + " of " + data(me).total
    const rival = native ? next.native!.cells[tab-1].textContent : solves(next)
    lede.replaceChildren(title, [" solved ", " solved ", " takes ", " showed its first screen in ", " used "][tab], result,
      [" attempts with the lowest cost per solve and the fastest median time.",
       ` attempts${when()}. ${next.name} solved ${rival}.`,
       ` on disk. The next smallest executable, ${next.name}, takes ${rival}.`,
       `. ${next.name} came next at ${rival}.`, ` of memory. ${next.name} used ${rival}.`][tab])
    get(".task-copy").hidden = get(".task-results").hidden = get(".bs-foot label").hidden = native
    get(".native-copy").hidden = get(".native-metrics").hidden = get(".bs-foot span").hidden = !native
    get(".task-copy span").textContent = filter.checked ? "4" : "5"
    if (native) get(".native-copy span").textContent = ["We measured the executable alone.", "Startup includes setup or sign-in screens.",
      "We measured resident memory two seconds after startup, excluding child processes."][tab-2]
    get<HTMLAnchorElement>(".bs-foot-detail").href = native ? "./compare.json" : "./tasks.csv"
    section.querySelectorAll<HTMLTableElement>(".task-results table").forEach((table,i) => table.hidden = i !== Number(filter.checked))
    get("#limits").hidden = !deadline
    limits.forEach((b,i) => b.ariaPressed = String(i === limit))
    agents.forEach((a,i) => {
      a.el.hidden = picker.options[i].hidden = picker.options[i].disabled = native && !a.native
    })
    select(selected.el.hidden ? me : selected)

    width = field.clientWidth
    const height = field.clientHeight, small = width < 610
    const left = small ? 46 : 68, right = width - (small ? 16 : 23)
    const missed = (a: typeof me) => data(a).total - solves(a)
    const max = Math.min(data(me).total + 3, Math.ceil((Math.max(...rows.map(missed)) + 2)/5)*5)
    const step = [1,2,3,5,10,15,20].find(v => max/v <= 7)!
    const axis = (label: string, min: number, max: number, ticks: number[], value: (a: typeof me) => number,
                  format: (v: number) => string = String, log = true) => ({
      label: label + (log ? " · log" : ""), ticks, value, format,
      at: (n: number) => log ? Math.log(n/min)/Math.log(max/min) : (n-min)/(max-min)
    })
    const speed = axis("median time", 10, 70, small ? [10,15,25,40,60] : [10,12,15,20,25,30,40,50,60], a => data(a).time, n => n+"s")
    const cost = axis("USD per solve", .001, .007, [.001,.002,.003,.004,.005,.006,.007], a => data(a).cost, n => "$"+n.toFixed(3), false)
    const misses = axis("unsolved" + (when() ? " at " + limits[limit].textContent : ""), 0, max,
      Array.from({length: Math.floor(max/step)+1}, (_,i) => i*step), missed, String, false)
    const disk = axis("on disk (MB)", .1, 800, small ? [.1,1,10,100,500] : [.1,.3,1,3,10,30,100,300,600], a => a.disk)
    const start = axis("first screen (ms)", 2, 3200, small ? [5,25,100,500,2000] : [2,5,10,25,50,100,250,500,1000,2000], a => a.startup)
    const memory = axis("memory (MB)", 1, 500, small ? [1,5,20,100,400] : [1,2,5,10,20,50,100,200,400], a => a.memory)
    const x = [speed,speed,start,memory,disk][tab], y = [cost,misses,disk,start,memory][tab]
    get("#ylabel").textContent = y.label
    get(".caption span+span").textContent = x.label + " →"
    grid.style.left = left + "px"
    grid.style.width = right-left + "px"
    const ticks = (a: typeof x, horizontal: boolean) => a.ticks.map(v => {
      const tick = document.createElement("i"), label = document.createElement("span")
      tick.className = horizontal ? "vert" : "hori"
      tick.style[horizontal ? "left" : "top"] = (horizontal ? a.at(v) : 1-a.at(v))*100 + "%"
      label.textContent = a.format(v)
      tick.append(label)
      return tick
    })
    grid.replaceChildren(...ticks(x,true), ...ticks(y,false))
    if (still.matches) duration = 0
    if (duration) grid.animate([{ opacity: .4 }, { opacity: 1 }], { duration: 110 })
    const points = rows.map(a => {
      const { tag, dot, line } = a
      const sample = data(a)
      const detail = native ? Array.from(a.native!.cells).slice(1).map(c => c.textContent).join(", ") :
        `${solves(a)}/${sample.total} solved${when()}, ${time(sample.time)} median, ${money(sample.cost)} per solve`
      tag.ariaLabel = a.name + ", " + detail
      return { tag, dot, line, width: tag.offsetWidth, height: tag.offsetHeight,
        x: left+x.at(x.value(a))*(right-left), y: (1-y.at(y.value(a)))*height, left: 0, top: 0, endX: 0, endY: 0 }
    })
    arrange(points, width, height, left)
    const from = points.map(p => live.get(p.tag) ?? p)
    const begin = performance.now()
    const move = (el: HTMLElement, x: number, y: number) => el.style.transform = `translate(${x}px,${y}px)`
    function draw(now: number) {
      const t = duration ? Math.min(1, Math.max(0,(now-begin)/duration)) : 1
      const ease = 1 - (1-t)**3
      const positions = points.map((p,i) => {
        const mix = (key: keyof Position) => from[i][key] + (p[key]-from[i][key])*ease
        const pos = { x: mix("x"), y: mix("y"), left: mix("left"), top: mix("top"), endX: mix("endX"), endY: mix("endY") }
        live.set(p.tag, pos)
        move(p.tag, pos.left, pos.top)
        move(p.dot, pos.x, pos.y)
        const dx = pos.endX-pos.x, dy = pos.endY-pos.y
        p.line.style.transform = `translate(${pos.x}px,${pos.y}px) rotate(${Math.atan2(dy,dx)}rad) scaleX(${Math.hypot(dx,dy)})`
        return pos
      })
      // Trace the non-dominated points from left to right.
      positions.sort((a,b) => a.x-b.x || b.y-a.y)
      let path = "", bottom = -1, last = 0
      for (const p of positions) {
        if (p.y <= bottom) continue
        path += (path ? "H"+p.x : "M"+p.x+" 0") + "V"+p.y
        last = p.x
        bottom = p.y
      }
      path += "H"+right
      frontier.setAttribute("d", path)
      ink.style.clipPath = 'path("' + path + 'V0Z")'
      drops.style.left = last + (right-last)*.24 + "px"
      drops.style.top = bottom + "px"
      drops.style.width = (right-last)*.7 + "px"
      if (t < 1) frame = requestAnimationFrame(draw)
    }
    cancelAnimationFrame(frame)
    draw(begin)
  }
  for (const agent of agents) agent.tag.onclick = agent.dot.onclick = () => select(agent)
  picker.onchange = () => { select(agents[picker.selectedIndex]); playSfx("tick") }
  filter.onchange = () => { playSfx("tick"); update(125) }
  limits.forEach((button,i) => button.onclick = () => { if (limit !== i) { limit = i; update(125) } })
  update()
  void document.fonts.ready.then(() => update())
  new ResizeObserver(() => { if (width !== field.clientWidth) update() }).observe(field)
  return (index: number) => { tab = index; update(190) }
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
