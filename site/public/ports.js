const $ = selector => document.querySelector(selector)
const tabs = [...document.querySelectorAll("nav button")]
const search = $("input"), modal = $("dialog"), profile = $("#profile")
const { repo, name: app, site } = document.body.dataset
const local = repo.startsWith("%")
const windowsRun = repo + "/actions/runs/52007259198"
if (local) {
  $(".brand").href = "dist/index.html"
  $(".github").hidden = true
  $("#bench").href = "bench/results.md"
}
const issue = name => {
  if (local) return "../.github/ISSUE_TEMPLATE/device.yml"
  const url = new URL(repo + "/issues/new")
  url.searchParams.set("template", "device.yml")
  if (name) url.searchParams.set("title", "[Device] " + name)
  return url.href
}
const groups = ["full", "ask", "acp", "fleet", "ask acp", "ask fleet", "acp fleet", "ask acp fleet"]
const titles = ["Full terminal", "Ask", "Editor protocol", "Parallel jobs", "Ask + editor", "Ask + jobs", "Editor + jobs", "All headless commands"]
const apple = [297504, 186104, 190608, 199600, 200232, 210912, 215512, 224056]
const win = "Use Windows Terminal. F8 approves a tool call. Esc declines it."
const alpine = "Use Alpine Linux with libcurl and CA certificates."
const mobile = "Use Termux on 64-bit Android 9 or later. Shell commands run without a sandbox."
const standard = "Build from the repository root on a matching system."
const targets = [
  // Name, target ID, platform, CPU, runtime, status, evidence, command, guide, requirements, reference sizes.
  ["Windows x64", "windows-x64", "Windows", "x64", "Win32", "Preview", "Native CI", "tools/windows/build.sh x64", "tools/windows", win, [290816]],
  ["Windows ARM64", "windows-arm64", "Windows", "ARM64", "Win32", "Preview", "Native CI", "tools/windows/build.sh arm64", "tools/windows", win, [268800]],
  ["Android", "android-arm64", "Android", "ARM64", "Bionic", "Preview", "Docker", "tools/android/build.sh", "tools/android", mobile, [291327, 176978]],
  ["macOS", "macos-arm64", "macOS", "ARM64", "Darwin", "Released", "Apple M3 Pro", "tools/build.sh", "README.md#build-from-source", standard, apple],
  ["Linux x86-64", "linux-x86_64", "Linux", "x86-64", "glibc", "Released", "Native CI", "tools/build.sh", "README.md#build-from-source", standard, [298780]],
  ["Linux ARM64", "linux-arm64", "Linux", "ARM64", "glibc", "Released", "Native CI", "tools/build.sh", "README.md#build-from-source", standard, [294838]],
  ["Alpine ARM64", "musl-aarch64", "Linux", "ARM64", "musl", "Preview", "Docker", "tools/musl.sh aarch64", "tools/README.md#alpine-linux", alpine, [293575, 179540]],
  ["Alpine x86-64", "musl-x86_64", "Linux", "x86-64", "musl", "Preview", "Cross-build", "tools/musl.sh x86_64", "tools/README.md#alpine-linux", alpine, [297099]],
  ["WebAssembly", "web-jspi", "Web", "Portable", "JSPI", "Demo", "Browser · Node", "site/embed/build.sh build/embed", "site/embed", "Use Bun and wasm-ld. The host provides virtual files, shell and transport. The browser module ships separately from the 300 KB native executable.", [1577074]],
].map(([name, id, os, cpu, runtime, status, evidence, build, guide, note, sizes]) =>
  ({ name, id, os, cpu, runtime, status, evidence, build, guide, note, sizes }))
const profiles = groups.map((_, n) => ({ ...targets[3], n, status: n ? "Source" : targets[3].status, name: titles[n] }))
// Each entry names a configuration to try. Only reports below establish a result.
const byId = Object.fromEntries(targets.map(t => [t.id, t]))
const pi = "https://www.raspberrypi.com/software/operating-systems/"
const deck = "https://store.steampowered.com/hardware/steamdeck"
const ally = "https://rog.asus.com/gaming-handhelds/rog-ally-series/"
const mac = "https://support.apple.com/108052"
const additions = [
  ["macos-arm64", "Laptop", mac, ["MacBook Pro 14″ M3 Pro", "MacBook Pro 14″ M1 Pro", "MacBook Pro 16″ M1 Max", "MacBook Pro 14″ M2 Pro", "MacBook Pro 16″ M3 Max", "MacBook Pro 14″ M4 Pro"]],
  ["linux-arm64", "Board", pi, ["Raspberry Pi Zero 2 W", "Raspberry Pi 3 Model B", "Raspberry Pi 3 Model B+", "Raspberry Pi 3 Model A+", "Raspberry Pi 4 Model B", "Raspberry Pi 5", "Raspberry Pi Compute Module 4", "Raspberry Pi Compute Module 5"]],
  ["linux-arm64", "Desktop", pi, ["Raspberry Pi 400", "Raspberry Pi 500"]],
  ["linux-x86_64", "Handheld", deck, ["Steam Deck OLED", "Steam Deck LCD"]],
  ["windows-x64", "Handheld", ally, ["ASUS ROG Ally", "ASUS ROG Ally X", "ROG Xbox Ally", "ROG Xbox Ally X"]],
  ["windows-arm64", "Laptop", "https://support.microsoft.com/en-us/surface/models/surface-laptop-7th-edition-features", ["Surface Laptop 7 · Snapdragon"]],
  ["ssh-client", "Phone", "", ["iPhone"]],
  ["ssh-client", "Tablet", "", ["iPad"]],
]
byId["ssh-client"] = { id: "ssh-client", runtime: "SSH", guide: "tools/remote", sizes: [], cpu: "–" }
const reports = new Map([
  ["MacBook Pro 14″ M3 Pro", { status: "Tested", evidence: "../benchmarks/" }],
])
function device(id, type, name, source, alias = "") {
  const host = byId[id]
  const remote = id === "ssh-client"
  const os = remote ? (type === "Phone" ? "iOS" : "iPadOS") : host.os
  const method = { Win32: "PowerShell", Bionic: "Termux", Darwin: "Terminal", SSH: "Remote SSH" }[host.runtime] ||
    (name.startsWith("Steam Deck") ? "Desktop mode" : name.startsWith("Raspberry Pi") ? "64-bit Pi OS" : "64-bit Linux")
  return { ...host, name, type, source, alias, os, method, evidence: "", status: remote ? "Remote" : "Untested", ...reports.get(name) }
}
const featured = ["MacBook Pro 14″ M3 Pro", "Nintendo Switch OLED", "Raspberry Pi Zero 2 W", "Steam Deck OLED", "Google Pixel 9 Pro Fold", "ASUS ROG Ally X", "NVIDIA Shield TV 2019 Pro", "NanoPi R4S", "Google Jamboard", "Pinebook Pro", "CM3588 NAS", "Raspberry Pi 5", "AYN Odin 2", "Surface Laptop 7 · Snapdragon", "iPhone"]
const devices = additions.flatMap(([id,type,source,names]) => names.map(name => device(id, type, name, source)))
for (const [name, type, file] of candidates) {
  const android = file.endsWith(".yml")
  const link = android ? "LineageOS/lineage_wiki/blob/" + revisions.lineage + "/_data/devices/" :
    "armbian/build/blob/" + revisions.armbian + "/config/boards/"
  devices.push(device(android ? "android-arm64" : "linux-arm64", type, name, "https://github.com/" + link + file, file.split(".")[0]))
}
const rank = name => featured.includes(name) ? featured.indexOf(name) : featured.length
devices.sort((a,b) => rank(a.name) - rank(b.name) || a.name.localeCompare(b.name,"en"))
const icons = {
  Windows: "M1 2l6-1v6H1zm7-1 7-1v7H8zM1 8h6v6l-6-1zm7 0h7v8l-7-2z",
  Android: "M4 5 2 2l1-.5 2 3a8 8 0 0 1 6 0l2-3 1 .5-2 3a8 8 0 0 1 4 7H0a8 8 0 0 1 4-7Zm0 3v1.6h1.6V8Zm6.4 0v1.6H12V8Z",
  macOS: "M11 0q0 3-3.3 4Q7.8 1 11 0ZM8 5Q3 2 1.8 8q-.4 3.5 3 7 1 1 2.2 0a3 3 0 0 1 2.9 0q2.3 1.5 4.4-3.4-4.8-2.5-.5-6Q11 3 8 5Z",
  Linux: "M5 5q0-5 3-5t3 5l3 6-1 1 2 2-4 1-1-1H6l-1 1-4-1 2-2-1-1zm3 1-2-1 2-.7 2 .7zm0 1q-2-1-3 4 0 2 3 2t3-2Q10 6 8 7Z",
  Web: "M0 1h7a1.5 1.5 0 0 0 3 0h6v14H0Zm2 6 1 6h1l1-3 1 3h1l1-6H7l-.7 4L5.5 8h-1l-.7 3L3 7zm7 6h1.4l.3-1h1.6l.3 1H14l-1.7-6h-1.6zm2-2 .5-2 .5 2z",
}
const glyph = os => '<svg viewBox="0 0 16 16" width="16" height="16" fill="currentColor" fill-rule="evenodd" aria-hidden="true"><path d="' + (icons[os] || icons.macOS) + '"/></svg>'
const canChoose = t => t.runtime !== "Win32" && t.runtime !== "JSPI" && !!t.build
const command = (t, n) => n ? (t.build === "tools/build.sh" ? "tools/profile.py" : t.build) + " " + groups[n] : t.build
const bytes = n => n ? n.toLocaleString("en-US") : "–"
const shapes = {
  Handheld: "M4 4h16v2h2v12h-2v2H4v-2H2V6h2z M8 8h8v8H8z M4 11h2m-1-1v2m13-1h2m-2 3h2",
  Phone: "M6 2h12v20H6z M10 5h4m-3 14h2",
  Foldable: "M3 3h18v18H3z M12 3v18m-6-3h3",
  Tablet: "M4 2h16v20H4z M10 19h4",
  Laptop: "M4 5h16v12H4z M1 19h22",
  Board: "M3 3h18v18H3z M7 7h7v7H7z M17 7h4m-4 4h4M6 17h2m2 0h2m2 0h2",
  TV: "M2 5h20v13H2z M8 21h8m-4-3v3",
  Desktop: "M2 3h20v14H2z M7 21h10m-5-4v4",
  Router: "M2 13h20v7H2z M5 13V3m14 10V3M5 16h2m2 0h2",
  NAS: "M4 3h16v18H4z M8 7v10m4-10v10m4-10v10",
}
const deviceIcon = type => '<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="' + shapes[type] + '"/></svg>'
const rows = [devices, targets, profiles]
const views = ["devices", "builds", "profiles"]
const filters = [["kind","type"], ["system","os"], ["state","status"]]
const viewport = $("main"), table = $("table"), head = $("thead tr"), body = $("tbody")
const overscan = 8
let view = 0, sort = -1, direction = 1, selected, columns, results
let first = 0, end = 0, height = 0, frame = 0
function fields(t) {
  if (t.type) return [t.name, t.type, t.os, t.cpu, t.method, t.status]
  const n = t.n || 0
  const has = key => !n || groups[n].split(" ").includes(key)
  const native = t.runtime !== "JSPI", suite = native && t.runtime !== "Win32"
  return [t.name, t.os, t.cpu, t.runtime, t.sizes[n] || 0, !n, native && has("ask"), suite && has("acp"), suite && has("fleet"), t.status, t.evidence]
}
const fold = s => s.toLowerCase().replace(/plus/g,"+").replace(/[\s._-]/g,"")
const deviceColumns = ["Device", "Type", "Platform", "Arch", "Run with", "Status"]
const order = new Intl.Collator("en", { numeric: true })
const deviceKeys = ["name","type","os","cpu","method","status"]
for (const t of devices) t.key = fold([...fields(t),t.id,t.alias].join("|"))

function spacer() {
  const row = document.createElement("tr")
  row.className = "spacer"
  row.setAttribute("aria-hidden", "true")
  row.insertCell()
  return row
}
const above = spacer(), below = spacer()

function makeRow(t, index) {
  const row = document.createElement("tr"), th = document.createElement("th"), title = document.createElement("button")
  th.scope = "row"
  th.append(title)
  if (t.type) {
    row.className = "device"
    title.innerHTML = deviceIcon(t.type)
  } else {
    const sub = document.createElement("small")
    sub.textContent = t.id + (t.n ? "-" + groups[t.n].split(" ").sort().join("-") : "")
    th.append(sub)
  }
  const label = document.createElement("span")
  label.textContent = t.name
  title.append(label)
  row.append(th)
  fields(t).forEach((value,i) => {
    if (!i) return
    const cell = row.insertCell()
    if (columns[i] === "Platform") {
      const label = document.createElement("span")
      label.className = "host"
      label.innerHTML = glyph(t.os)
      label.append(value)
      cell.append(label)
    } else if (columns[i] === "Bytes") { cell.className = "num"; cell.textContent = bytes(value) }
    else if (typeof value === "boolean") { cell.className = value ? "yes" : "no"; cell.textContent = value ? "Yes" : "No" }
    else {
      if (columns[i] === "Status") cell.className = t.type ? "result " + value.toLowerCase() : value === "Preview" ? "preview" : ""
      cell.textContent = value
    }
  })
  row.onclick = () => details(t)
  const cell = row.insertCell()
  if (t.type) {
    cell.className = "open"
    cell.textContent = "→"
  } else {
    const btn = document.createElement("button")
    btn.className = "copy"
    btn.textContent = "Copy build"
    btn.setAttribute("aria-label", "Copy build for " + t.name)
    btn.onclick = event => { event.stopPropagation(); copy(btn, command(t,t.n || 0)) }
    cell.append(btn)
  }
  row.setAttribute("aria-rowindex", index + 2)
  return row
}

// Keep overlapping rows mounted so links and buttons retain focus.
function paint() {
  frame = 0
  if (view || !results.length) return
  const top = Math.min(Math.max(0, viewport.scrollTop), (results.length - 1) * height)
  const start = Math.max(0, Math.floor(top / height) - overscan)
  const stop = Math.min(results.length, Math.ceil((top + viewport.clientHeight) / height) + overscan)
  if (first === start && end === stop) return
  while (first < start && first < end) { above.nextSibling.remove(); first++ }
  while (end > stop && end > first) { below.previousSibling.remove(); end-- }
  if (first === end) first = end = start
  while (first > start) {
    first--
    above.after(makeRow(results[first], first))
  }
  while (end < stop) {
    below.before(makeRow(results[end], end))
    end++
  }
  above.style.height = start * height + "px"
  below.style.height = (results.length - stop) * height + "px"
}

function schedule() {
  if (!view && !frame) frame = requestAnimationFrame(paint)
}
viewport.addEventListener("scroll", schedule, { passive: true })
new ResizeObserver(schedule).observe(viewport)

// Fast key repeat can reach the edge of the mounted rows before the next frame.
body.addEventListener("keydown", event => {
  if (view || event.altKey || event.ctrlKey || event.metaKey) return
  const index = Number(event.target.closest("tr").getAttribute("aria-rowindex")) - 2
  let next
  switch (event.key) {
    case "Tab": next = index + (event.shiftKey ? -1 : 1); break
    case "ArrowDown": next = index + 1; break
    case "ArrowUp": next = index - 1; break
    case "Home": next = 0; break
    case "End": next = results.length - 1; break
    default: return
  }
  if (next < 0 || next >= results.length) return
  if (next < first || next >= end) {
    viewport.scrollTop = next * height
    cancelAnimationFrame(frame)
    paint()
  }
  event.preventDefault()
  body.rows[next - first + 1].querySelector("button").focus()
})

function render() {
  cancelAnimationFrame(frame)
  frame = first = end = 0
  viewport.scrollTo(0,0)
  table.toggleAttribute("data-devices", !view)
  columns = view === 0 ? deviceColumns :
    [view === 1 ? "Build" : "Profile", "Platform", "Arch", "Runtime", "Bytes", "TUI", "Ask", "ACP", "Fleet", "Status", "Verified on"]
  head.replaceChildren()
  body.replaceChildren()
  columns.forEach((title, i) => {
    const th = document.createElement("th"), button = document.createElement("button")
    if (title === "Bytes") th.className = "num"
    button.textContent = title
    if (sort === i) {
      th.setAttribute("aria-sort", direction > 0 ? "ascending" : "descending")
      button.insertAdjacentHTML("beforeend", "<span>" + (direction > 0 ? "↑" : "↓") + "</span>")
    }
    button.onclick = () => { direction = sort === i ? -direction : 1; sort = i; render(); head.cells[i].firstChild.focus() }
    th.append(button)
    head.append(th)
  })
  head.insertAdjacentHTML("beforeend", '<th aria-label="Actions"></th>')
  const words = search.value.trim().split(/\s+/).map(fold).filter(Boolean)
  const active = view ? [] : filters.map(([key,field]) => [field, $("#" + key).value]).filter(([,value]) => value)
  results = rows[view].filter(t => {
    if (active.some(([field,value]) => t[field] !== value)) return false
    if (!words.length) return true
    if (t.type) return words.every(w => t.key.includes(w))
    const terms = fields(t).map((v,i) => typeof v === "boolean" ? v ? columns[i] : "" : v)
    const haystack = fold([...terms,t.id].join("|"))
    return words.every(w => haystack.includes(w))
  })
  if (sort >= 0) {
    const value = view ? t => fields(t)[sort] : t => t[deviceKeys[sort]]
    results.sort((t,u) => {
      const a = value(t), b = value(u)
      return direction * (typeof a === "string" ? order.compare(a,b) : a - b)
    })
  }
  table.setAttribute("aria-rowcount", results.length + 1)
  if (view) body.append(...results.map(makeRow))
  else if (results.length) {
    body.append(above, below)
    height = parseFloat(getComputedStyle(table).getPropertyValue("--row-height"))
    paint()
  }
  $("#empty").hidden = !!results.length
  $("#count").textContent = results.length + " " + (results.length === 1 ? columns[0].toLowerCase() : views[view])
  $("#reset").hidden = !active.length && !search.value
  $("#suggest").href = issue(search.value.trim().slice(0,100))
}
async function copy(btn, value) {
  try {
    await navigator.clipboard.writeText(value)
    if (btn.textContent === "Copied") return
    const old = btn.textContent
    btn.textContent = "Copied"
    setTimeout(() => { btn.textContent = old }, 1300)
  } catch { window.prompt("Copy this command", value) }
}
function instructions(t) {
  if (t.runtime === "SSH") return ["Use an SSH app to connect to a computer running the agent. Your code stays on that computer.", "", ""]
  if (t.runtime === "Bionic") {
    return ["Copy the Android build to your Termux home. Commands run without a sandbox.",
      "Start in Termux", "chmod +x " + app + "-" + t.id + " && ./" + app + "-" + t.id]
  }
  if (t.runtime === "Win32") return ["Download or build the " + t.cpu + " executable. Open PowerShell in its folder.",
    "Start in PowerShell", ".\\" + app + "-" + t.id + ".exe"]
  const hint = t.method === "Desktop mode" ? "Open Konsole in SteamOS Desktop Mode." :
    t.runtime === "Darwin" ? "Open Terminal on Apple silicon." :
    "Use 64-bit Linux with glibc, libcurl and a terminal."
  return [hint, "Install the matching release", "curl -fsSL " + site + "/install.sh | sh"]
}
function configure() {
  const n = Number(profile.value) || 0
  if (view === 2) $("#title").textContent = titles[n]
  const size = selected.sizes[n]
  $("#meta").textContent = selected.id + (size ? " · " + bytes(size) + " bytes" : "") + " · " + selected.evidence
  $("code").textContent = command(selected,n)
  $(".cmd .copy").textContent = "Copy"
}
function details(t) {
  selected = t
  const device = !!t?.type
  $("#title").textContent = t?.name || "How it works"
  const guide = t?.guide || "tools/README.md"
  $("#guide").href = local ? "../" + guide : repo + (guide.includes(".md") ? "/blob/HEAD/" : "/tree/HEAD/") + guide
  $("#guide").textContent = t?.runtime === "SSH" ? "SSH guide ↗" : "Build guide ↗"
  $("#report").href = issue(t?.name)
  $("#source").hidden = !t?.source
  if (t?.source) $("#source").href = t.source
  const windows = !device && t?.runtime === "Win32"
  $("#bench").hidden = device ? !t.evidence : !!t && !windows && t.os !== "macOS"
  $("#bench").href = windows ? windowsRun : local ? "bench/results.md" : "../benchmarks/"
  $("#bench").textContent = windows ? "CI results ↗" : device ? "Test results ↗" : "Benchmarks ↗"
  $("#share").hidden = !device
  $("#share").textContent = "Copy link"
  $(".actions").hidden = !t || device || !canChoose(t)
  $("#meta").textContent = ""
  $("#step").textContent = ""
  $("code").textContent = ""
  $(".cmd .copy").textContent = "Copy"
  if (device) {
    $("#meta").textContent = [t.status,t.os === "Android" ? "Android 9+" : t.os,t.cpu === "–" ? "" : t.cpu,t.method].filter(Boolean).join(" · ")
    const [note,step,cmd] = instructions(t)
    $("#note").textContent = note
    $("#step").textContent = local ? "" : step
    $("code").textContent = local ? "" : cmd
    if (!$("#bench").hidden && !local) $("#bench").href = t.evidence
  } else if (t) {
    $("#note").textContent = t.note
    $("#step").textContent = "Build from the repository root"
    if (windows) $("#note").textContent = t.note + (t.cpu === "x64" ? " First frame 5.40 ms · idle 4.20 MB." : " First frame 11.81 ms · idle 5.69 MB.")
    setProfile(t.n || 0)
    configure()
  } else {
    $("#note").textContent = "Tested means the agent ran on that device. Untested means a build matches the listed platform, but we need a hardware report. Remote runs on another machine. Use Add device to suggest a model or report a result."
    $("#report").textContent = "Add device ↗"
  }
  if (t) $("#report").textContent = "Report a result ↗"
  $(".cmd").hidden = !$("code").textContent
  $("#step").hidden = !$("#step").textContent
  modal.showModal()
  $("#title").focus()
  modal.scrollTop = 0
  if (device) history.replaceState(null, "", "#device/" + encodeURIComponent(t.name))
}
// Arc UI Select, ported to a single DOM listbox per field. See licenses/arc-ui.txt.
let openMenu
function closeMenu() {
  if (!openMenu) return
  const { trigger, list } = openMenu
  openMenu = null
  trigger.setAttribute("aria-expanded", "false")
  trigger.removeAttribute("aria-activedescendant")
  if (list.hidePopover && list.matches(":popover-open")) list.hidePopover()
  list.hidden = true
}

function selectField(trigger, options, change) {
  const label = trigger.getAttribute("aria-label")
  const list = document.createElement("div")
  list.className = "options"
  list.id = trigger.id + "-options"
  list.setAttribute("role", "listbox")
  list.setAttribute("aria-label", label)
  list.hidden = true
  if (list.showPopover) list.popover = "manual"
  const parent = trigger.closest("dialog") || document.body
  parent.append(list)
  trigger.setAttribute("role", "combobox")
  trigger.setAttribute("aria-controls", list.id)
  trigger.setAttribute("aria-expanded", "false")
  trigger.innerHTML = '<span></span><svg class="chevron" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3.5 6 4.5 4.5L12.5 6"/></svg>'
  let current = 0, active = 0, prefix = "", lastKey = 0
  const items = options.map(([value,text], i) => {
    const item = document.createElement("div")
    item.id = list.id + "-" + i
    item.setAttribute("role","option")
    item.setAttribute("aria-selected","false")
    if (i && trigger.id === "kind") item.innerHTML = deviceIcon(value)
    if (i && trigger.id === "system") item.innerHTML = glyph(value)
    if (i && trigger.id === "state") item.className = "result " + value.toLowerCase()
    item.append(text)
    item.onpointermove = e => { if (e.pointerType === "mouse") highlight(i, false) }
    item.onclick = () => choose(i)
    list.append(item)
    return item
  })
  function set(i) {
    items[current].setAttribute("aria-selected","false")
    current = i
    const [value,text] = options[i]
    items[i].setAttribute("aria-selected","true")
    trigger.value = value
    trigger.firstChild.textContent = text
    trigger.classList.toggle("active", !!value && trigger !== profile)
  }
  function choose(i) {
    closeMenu()
    set(i)
    trigger.focus({preventScroll:true})
    change()
  }
  function highlight(i, scroll = true) {
    if (!scroll && active === i) return
    items[active].removeAttribute("data-highlighted")
    active = i
    items[i].setAttribute("data-highlighted","")
    trigger.setAttribute("aria-activedescendant", items[i].id)
    if (scroll) {
      const top = items[i].offsetTop, bottom = top + items[i].offsetHeight
      if (top < list.scrollTop) list.scrollTop = top
      else if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight
    }
  }
  function open() {
    closeMenu()
    trigger.focus({preventScroll:true})
    openMenu = { trigger, list }
    trigger.setAttribute("aria-expanded","true")
    const r = trigger.getBoundingClientRect()
    list.hidden = false
    const width = Math.min(innerWidth - 20, Math.max(r.width, trigger === profile ? 236 : 186))
    list.style.width = width + "px"
    list.style.left = Math.max(10, Math.min(r.left, innerWidth - 10 - width)) + "px"
    if (list.showPopover) list.showPopover()
    const bottom = innerHeight - r.bottom, up = bottom < Math.min(336, list.scrollHeight + 18) && r.top > bottom
    list.classList.toggle("up", up)
    list.style.maxHeight = Math.min(324, (up ? r.top : bottom) - 16) + "px"
    list.style.top = up ? "auto" : r.bottom + 6 + "px"
    list.style.bottom = up ? innerHeight - r.top + 6 + "px" : "auto"
    highlight(current)
  }
  list.onmousedown = e => e.preventDefault()
  trigger.onclick = () => openMenu?.trigger === trigger ? closeMenu() : open()
  trigger.onkeydown = e => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.isComposing) return
    const expanded = openMenu?.trigger === trigger
    if (e.key === "Tab") { closeMenu(); return }
    if (e.key === "Escape" && !expanded) return
    if (e.key.length === 1 && e.key !== " ") {
      prefix = (e.timeStamp - lastKey < 600 ? prefix : "") + e.key.toLowerCase()
      lastKey = e.timeStamp
      const i = options.findIndex(([,text]) => text.toLowerCase().startsWith(prefix))
      if (i >= 0) { if (!expanded) open(); highlight(i) }
    } else if (e.key === "Escape") closeMenu()
    else if (e.key === "Enter" || e.key === " ") expanded ? choose(active) : open()
    else if (["ArrowDown","ArrowUp","Home","End"].includes(e.key)) {
      if (!expanded) open()
      if (e.key === "Home") highlight(0)
      else if (e.key === "End") highlight(items.length - 1)
      else if (expanded) highlight(Math.min(items.length - 1, Math.max(0, active + (e.key === "ArrowDown" ? 1 : -1))))
    } else return
    e.preventDefault()
    e.stopPropagation()
  }
  set(0)
  return set
}
function dismiss(e) {
  if (openMenu && !openMenu.trigger.contains(e.target) && !openMenu.list.contains(e.target)) closeMenu()
}
document.addEventListener("pointerdown", dismiss, true)
document.addEventListener("focusin", dismiss)
window.addEventListener("resize", closeMenu)
viewport.addEventListener("scroll", closeMenu, {passive:true})
modal.addEventListener("scroll", closeMenu, {passive:true})

const setProfile = selectField(profile, titles.map((text,i) => [String(i),text]), configure)
const resetFilters = filters.map(([key,field]) => {
  const trigger = $("#" + key)
  const values = [...new Set(devices.map(t => t[field]))].sort()
  return selectField(trigger, [["",trigger.textContent], ...values.map(v => [v,v])], render)
})

function clear() {
  closeMenu()
  search.value = ""
  for (const reset of resetFilters) reset(0)
  render()
}
function show(i) {
  view = i
  search.placeholder = "Search " + views[i]
  tabs.forEach((t,n) => t.setAttribute("aria-pressed", String(n === i)))
  $(".picks").hidden = i !== 0
  sort = -1
  clear()
}
tabs.forEach((btn,i) => btn.onclick = () => { history.replaceState(null,"","#" + views[i]); show(i) })
$(".cmd .copy").onclick = e => copy(e.currentTarget, $("code").textContent)
$("#close").onclick = () => modal.close()
modal.onclose = () => {
  closeMenu()
  if (location.hash.startsWith("#device/")) history.replaceState(null, "", "#devices")
}
modal.onclick = event => {
  if (event.target !== modal) return
  const rect = modal.getBoundingClientRect()
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) modal.close()
}
$("#share").onclick = e => copy(e.currentTarget, location.href)
$("#help").onclick = () => details()
$("#all").onclick = $("#reset").onclick = clear
// Arc UI Search Field keeps a fixed slot for the shortcut and clear button.
if (/Mac|iPhone|iPad/.test(navigator.platform)) $("kbd").textContent = "⌘ K"
$(".search").onclick = () => search.focus()
$("#erase").onclick = () => {
  search.value = ""
  search.focus()
  render()
}
search.oninput = () => render()
document.addEventListener("keydown", e => {
  if (modal.open || e.isComposing) return
  if (e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); search.focus(); search.select() }
  if (document.activeElement !== search) return
  if (e.key === "Escape") {
    e.preventDefault()
    if (search.value) $("#erase").click()
    else search.blur()
  }
  if (e.key === "ArrowDown" || e.key === "Enter") {
    e.preventDefault()
    viewport.scrollTop = 0
    cancelAnimationFrame(frame)
    paint()
    body.querySelector("button")?.focus()
  }
})
show(Math.max(0, views.indexOf(location.hash.slice(1))))
if (location.hash.startsWith("#device/")) {
  const match = devices.find(t => encodeURIComponent(t.name) === location.hash.slice(8))
  if (match) details(match)
}
