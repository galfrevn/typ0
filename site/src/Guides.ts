import { finder } from "./Finder"
import { watchStars } from "./stars"

finder()
watchStars()
if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
  const once = new AbortController()
  function animate() {
    once.abort()
    void import("./blood/Rubies").then(({ rubies }) => rubies()).catch(() => {})
  }
  for (const icon of document.querySelectorAll(".repo-link,.heart")) {
    icon.addEventListener("pointerenter", animate, { signal: once.signal })
    icon.addEventListener("focus", animate, { signal: once.signal })
  }
}

const chapters = document.querySelector<HTMLDetailsElement>(".chapters details")!
const manual = document.querySelector<HTMLElement>(".manual")!
const compact = matchMedia("(max-width:760px)")
let topInset = 0
function sizeRails() {
  if (compact.matches) return
  const top = Math.max(32, Math.ceil(chapters.parentElement!.getBoundingClientRect().top))
  if (top === topInset) return
  topInset = top
  manual.style.setProperty("--rail-top", top + "px")
}
function fit() {
  chapters.open = !compact.matches
  sizeRails()
  const link = chapters.querySelector<HTMLElement>("[aria-current]")
  if (!link || compact.matches) return
  const box = link.getBoundingClientRect(), frame = chapters.getBoundingClientRect()
  if (box.top < frame.top || box.bottom > frame.bottom) {
    chapters.scrollTop += box.top - frame.top - frame.height / 2
  }
}
compact.addEventListener("change", fit)
addEventListener("scroll", sizeRails, { passive: true })
addEventListener("resize", () => { if (!compact.matches) fit() })
fit()

let links: HTMLAnchorElement[]
let headings: HTMLElement[]
let current: HTMLAnchorElement | undefined
function highlight() {
  const last = scrollY + innerHeight >= document.documentElement.scrollHeight - 2
  const i = last ? links.length - 1 : headings.findLastIndex(h => h.getBoundingClientRect().top <= innerHeight * .3)
  const next = links[Math.max(0, i)]
  if (next === current) return
  current?.removeAttribute("aria-current")
  next.setAttribute("aria-current", "location")
  current = next
}
addEventListener("scroll", highlight, { passive: true })
addEventListener("resize", highlight)

const icon = (path: string) => `<svg aria-hidden="true" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"><path d="${path}"/></svg>`
const copy = icon("M6 6H17V17H6ZM3 13H2V2H13V3")
const check = icon("M3 10L8 15L17 5")

function addCopy(parent: HTMLElement, source: () => string, label: string, text: string) {
  const button = document.createElement("button")
  button.className = "copy"
  button.ariaLabel = label
  button.title = label
  button.innerHTML = copy + text
  let reset: number
  button.onclick = async () => {
    let ok = false
    try {
      await navigator.clipboard.writeText(source())
      ok = true
    } catch {
      const range = document.createRange()
      range.selectNodeContents(parent.querySelector("code") ?? document.querySelector("article")!)
      const selection = getSelection()!
      selection.removeAllRanges()
      selection.addRange(range)
    }
    button.toggleAttribute("data-copied", ok)
    button.ariaLabel = ok ? "Copied" : "Selected for manual copy"
    button.innerHTML = ok ? check + (text ? "Copied" : "") : copy + text
    clearTimeout(reset)
    reset = window.setTimeout(() => {
      button.removeAttribute("data-copied")
      button.ariaLabel = label
      button.innerHTML = copy + text
    }, 1600)
  }
  parent.append(button)
}

function examples() {
  const palettes = document.querySelector<HTMLFieldSetElement>(".palettes")
  if (palettes) {
    const select = palettes.querySelector("select")!
    const sample = palettes.querySelector<HTMLElement>(".theme-sample")!
    const paint = () => { sample.style.cssText = select.value }
    select.onchange = paint
    palettes.querySelectorAll("button").forEach((button, i) => {
      button.onclick = () => {
        select.selectedIndex = (select.selectedIndex + (i ? 1 : -1) + select.length) % select.length
        paint()
      }
    })
    paint()
    palettes.disabled = false
  }
  const builder = document.querySelector<HTMLFieldSetElement>(".builder")
  if (builder) {
    const output = builder.nextElementSibling!.querySelector(".line")!
    const options = [...builder.querySelectorAll("select")]
    const update = () => {
      output.textContent = [builder.dataset.prefix, ...options.map(s => s.value), '"' + builder.dataset.prompt + '"']
        .filter(Boolean).join(" ")
    }
    output.setAttribute("aria-live", "polite")
    builder.onchange = update
    update()
    builder.disabled = false
  }
}

function prepare() {
  examples()
  for (const code of document.querySelectorAll("pre code")) {
    addCopy(code.parentElement!, () => code.textContent!, "Copy code", "")
  }
  addCopy(document.querySelector<HTMLElement>(".outline")!, () =>
    [...document.querySelectorAll<HTMLElement>("article > :not(footer,nav)")]
      .map(el => el.innerText).join("\n\n"), "Copy page", "Copy page")
  links = [...document.querySelectorAll<HTMLAnchorElement>(".outline nav a")]
  headings = links.map(a => document.getElementById(a.hash.slice(1))!)
  highlight()
}
prepare()

// Each URL is also a complete static page for direct visits and crawlers.
const pages = new Map([...chapters.querySelectorAll("a")].map(a => [a.pathname, a]))
const meta = ['link[rel="canonical"]', 'link[rel="alternate"]', 'meta[name="description"]', 'meta[property="og:url"]',
  'meta[property="og:title"]', 'meta[property="og:description"]', 'script[type="application/ld+json"]']
let displayed = location.pathname
let request: AbortController | undefined

async function navigate(url: URL, back: boolean) {
  request?.abort()
  const link = pages.get(url.pathname)
  if (!link) return
  if (displayed !== url.pathname) {
    request = new AbortController()
    const { signal } = request
    try {
      const response = await fetch(url, { signal, mode: "same-origin" })
      if (!response.ok) throw Error("Page unavailable")
      const page = new DOMParser().parseFromString(await response.text(), "text/html")
      if (signal.aborted) return
      const article = page.querySelector(".manual article")
      const outline = page.querySelector(".outline")
      if (!article || !outline) throw Error("Missing documentation")
      if (!back) {
        history.replaceState({ y: scrollY }, "", location.href)
        history.pushState(null, "", url)
      }
      document.title = page.title
      for (const selector of meta) {
        const tag = page.head.querySelector(selector)
        if (tag) document.head.querySelector(selector)?.replaceWith(tag)
      }
      document.querySelector(".manual article")!.replaceWith(article)
      document.querySelector(".outline")!.replaceWith(outline)
      chapters.querySelector("[aria-current]")?.removeAttribute("aria-current")
      link.setAttribute("aria-current", "page")
      displayed = url.pathname
      prepare()
    } catch {
      if (!signal.aborted) location.assign(url)
      return
    }
  }
  if (compact.matches) chapters.open = false
  document.querySelector<HTMLElement>(".manual article")!.focus({ preventScroll: true })
  const target = document.getElementById(url.hash.slice(1))
  if (target) target.scrollIntoView()
  else scrollTo(0, back ? history.state?.y ?? 0 : 0)
  fit()
  highlight()
}

document.addEventListener("click", e => {
  if (e.defaultPrevented || e.button || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey) return
  const a = e.target instanceof Element ? e.target.closest<HTMLAnchorElement>("a[href]") : null
  if (!a || a.target || a.hasAttribute("download") || a.origin !== location.origin || !pages.has(a.pathname)) return
  request?.abort()
  if (a.pathname === displayed && a.hash) return
  e.preventDefault()
  void navigate(new URL(a.href), false)
})
addEventListener("popstate", () => {
  request?.abort()
  if (displayed !== location.pathname) void navigate(new URL(location.href), true)
})
