type Entry = { href: string, label: string, heading: string, text: string }

export function finder() {
  const open = document.querySelector<HTMLButtonElement>(".doc-search")!
  const dialog = document.querySelector<HTMLDialogElement>(".finder")!
  const input = dialog.querySelector("input")!
  const status = dialog.querySelector('[role="status"]')!
  const list = dialog.querySelector("nav")!
  let entries: Entry[] | undefined
  let results: HTMLAnchorElement[] = []
  if (!/Mac|iPhone|iPad/.test(navigator.platform)) open.querySelector("kbd")!.textContent = "Ctrl K"
  open.hidden = false

  function render() {
    if (!entries) return
    const query = input.value.trim().toLowerCase()
    const terms = query.split(/\s+/)
    function rank(entry: Entry) {
      const page = !entry.href.includes("#")
      if (!query) return page ? 1 : 0
      const name = entry.label.toLowerCase(), heading = entry.heading.toLowerCase()
      const text = entry.text.toLowerCase()
      const all = name + " " + heading + " " + text
      if (!terms.every(term => all.includes(term))) return 0
      if (page && name === query) return 100
      if (page && name.startsWith(query)) return 95
      if (page && name.includes(query)) return 90
      if (heading.includes(query)) return 80
      if (text.includes(query)) return 50
      return page ? 20 : 10
    }
    const matches = entries.map(entry => ({ entry, score: rank(entry) })).filter(m => m.score)
      .sort((a, b) => b.score - a.score)
    status.textContent = !query ? "Documentation" : matches.length ? matches.length + (matches.length === 1 ? " match" : " matches") : "No matches. Try a command or a topic."
    results = matches.map(({entry}) => {
      const a = document.createElement("a")
      a.href = entry.href
      a.textContent = entry.label + (entry.href.includes("#") ? " / " + entry.heading : "")
      const detail = document.createElement("span")
      const position = entry.text.toLowerCase().indexOf(terms[0])
      const start = Math.max(0, position - 28)
      detail.textContent = (start ? "…" : "") + entry.text.slice(start, start + 140)
      a.append(detail)
      return a
    })
    list.replaceChildren(...results)
    list.scrollTop = 0
  }

  async function show() {
    if (dialog.open) return
    input.value = ""
    dialog.showModal()
    if (!entries) {
      status.textContent = "Loading documentation…"
      try {
        const response = await fetch("/docs-index.json")
        if (!response.ok) throw Error()
        entries = await response.json()
      } catch {
        status.textContent = "Couldn’t load the index. Reopen search to retry."
        return
      }
    }
    render()
  }

  open.onclick = show
  input.oninput = render
  dialog.querySelector("button")!.onclick = () => dialog.close()
  dialog.onclick = e => {
    if (e.target === dialog || e.target instanceof Element && e.target.closest("a")) dialog.close()
  }
  document.addEventListener("keydown", e => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault()
      if (dialog.open) dialog.close()
      else void show()
      return
    }
    if (!dialog.open || e.isComposing || e.altKey || e.ctrlKey || e.metaKey) return
    if (e.key === "Escape") {
      e.preventDefault()
      dialog.close()
    }
    if (e.key === "Enter" && e.target === input) {
      e.preventDefault()
      results[0]?.click()
    }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault()
      const active = results.indexOf(document.activeElement as HTMLAnchorElement)
      const next = active + (e.key === "ArrowDown" ? 1 : -1)
      if (next < 0) input.focus()
      else results[next]?.focus()
    }
  })
}
