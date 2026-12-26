const $ = selector => document.querySelector(selector)
const tabs = [...document.querySelectorAll("nav button")]
const search = $("input"), modal = $("dialog"), profile = $("#profile")
const repo = document.body.dataset.repo
const local = repo.startsWith("%")
if (local) {
  $(".brand").href = "dist/index.html"
  $(".github").hidden = true
  $(".links a:nth-child(2)").href = "../.github/ISSUE_TEMPLATE/device.yml"
  $(".links a:last-child").href = "bench/results.md"
}
const groups = ["full", "ask", "acp", "fleet", "ask acp", "ask fleet", "acp fleet", "ask acp fleet"]
const titles = ["Full terminal", "Ask", "Editor protocol", "Parallel jobs", "Ask + editor", "Ask + jobs", "Editor + jobs", "All headless commands"]
const apple = [297504, 186104, 190608, 199600, 200232, 210912, 215512, 224056]
const win = "Cross-build with Blood, LLVM 23 and LLD. In a Windows terminal, open the executable to chat. Press F8 to allow one tool call or Esc to deny it. Commands use cmd.exe. Use sandbox.ps1 to opt into AppContainer on a dedicated NTFS checkout."
const alpine = "Cross-build with Docker and LLVM 23. Install libcurl and certificates on the target. Verify the kernel sandbox with doctor before running commands."
const mobile = "Set ANDROID_NDK_HOME to your NDK. Run in the private Termux home folder with libcurl, certificates, Bash and Git. The command sandbox is unavailable."
const standard = "Build on the matching host with Blood and LLVM 23. Headless profiles also need Python 3."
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
const devices = [
  [3, "Apple M3 Pro", "Hardware", "11 launches on macOS. Use the benchmarks link for methodology and release results."],
  [2, "Android 13", "Container", "The ARM64 build ran against Android 13 Bionic. A phone still needs to confirm kernel policy, page size and performance."],
  [0, "Windows Server 2025", "Native CI", "Windows x64, 11 warm launches on GitHub Actions. Median first frame 5.40 ms, idle working set 4.20 MB. Streaming and AppContainer verified."],
  [1, "Windows 11 on Arm", "Native CI", "Windows ARM64, 11 warm launches on GitHub Actions. Median first frame 11.81 ms, idle working set 5.69 MB. Streaming and AppContainer verified."],
  [5, "Raspberry Pi", "Unverified", "Build on a 64-bit glibc system. Share the board model, OS, first frame and idle memory."],
  [8, "Browser or Node", "Virtual", "Requires WebAssembly JSPI support."],
  [null, "iPhone or iPad", "Remote", "Use an SSH client with the agent on a remote checkout."],
].map(([index, name, evidence, note]) => ({ ...(targets[index] ?? { os: "iOS", cpu: "ARM64", runtime: "SSH", status: "Remote", guide: "tools/remote", id: "ssh-client", sizes: [] }), ...(evidence === "Unverified" ? { status: evidence } : {}), name, evidence, note: note + " " + (targets[index]?.note ?? "") }))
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
const rows = [targets, profiles, devices]
let view = 0, sort = -1, direction = 1, selected
function fields(t, n) {
  const has = key => n === 0 || groups[n].split(" ").includes(key)
  const native = !!t.build && t.runtime !== "JSPI"
  const suite = native && t.runtime !== "Win32"
  return [t.name, t.os, t.cpu, t.runtime, t.sizes[n] || 0, !!t.build && n === 0, native && has("ask"), suite && has("acp"), suite && has("fleet"), t.status, t.evidence]
}
function render() {
  const columns = [["Build","Profile","Device"][view], "Platform", "Arch", "Runtime", "Bytes", "TUI", "Ask", "ACP", "Fleet", "Status", "Verified on"]
  $("thead tr").replaceChildren()
  columns.forEach((title, i) => {
    const th = document.createElement("th")
    const button = document.createElement("button")
    if (i === 4) th.className = "num"
    button.textContent = title
    if (sort === i) {
      th.setAttribute("aria-sort", direction > 0 ? "ascending" : "descending")
      button.innerHTML += "<span>" + (direction > 0 ? "↑" : "↓") + "</span>"
    }
    button.onclick = () => { direction = sort === i ? -direction : 1; sort = i; render(); $("thead tr").cells[i].firstChild.focus() }
    th.append(button)
    $("thead tr").append(th)
  })
  $("thead tr").insertAdjacentHTML("beforeend", '<th aria-label="Build command"></th>')
  const body = $("tbody")
  body.replaceChildren()
  const words = search.value.toLowerCase().trim().split(/\s+/)
  const results = rows[view].filter(t => {
    const values = fields(t, t.n || 0)
    const haystack = [...values.slice(0, 5), t.id, ...columns.filter((_,i) => values[i] === true), t.status, t.evidence].join(" ").toLowerCase()
    return words.every(w => haystack.includes(w))
  })
  if (sort >= 0) results.sort((t,u) => {
    const a = fields(t, t.n || 0)[sort], b = fields(u, u.n || 0)[sort]
    return direction * (typeof a === "string" ? a.localeCompare(b) : a - b)
  })
  for (const t of results) {
    const row = body.insertRow(), n = t.n || 0
    const th = document.createElement("th")
    th.scope = "row"
    th.innerHTML = '<button>' + t.name + '</button><small>' + t.id + (n ? "-" + groups[n].split(" ").sort().join("-") : "") + '</small>'
    row.append(th)
    fields(t, n).slice(1).forEach((value, i) => {
      const cell = row.insertCell()
      if (i === 0) cell.innerHTML = '<span class="host">' + glyph(t.os) + value + '</span>'
      else if (i === 3) { cell.className = "num"; cell.textContent = bytes(value) }
      else if (typeof value === "boolean") { cell.className = value ? "yes" : "no"; cell.textContent = value ? "Yes" : "No" }
      else if (value === "Preview") { cell.className = "preview"; cell.textContent = value }
      else cell.textContent = value
    })
    row.onclick = () => details(t)
    if (t.build) {
      const cell = row.insertCell()
      const btn = document.createElement("button")
      btn.className = "copy"
      btn.textContent = "Copy build"
      btn.setAttribute("aria-label", "Copy build for " + t.name)
      btn.onclick = event => { event.stopPropagation(); copy(btn, command(t,n)) }
      cell.append(btn)
    } else row.insertCell()
  }
  $("#empty").hidden = !!results.length
}
async function copy(btn, value) {
  try {
    await navigator.clipboard.writeText(value)
    const old = btn.textContent
    btn.textContent = "Copied"
    setTimeout(() => { if (old !== "Copied") btn.textContent = old }, 1300)
  } catch { window.prompt("Copy this command", value) }
}
function configure() {
  const n = Number(profile.value) || 0
  if (view === 1) $("#title").textContent = titles[n]
  const size = selected.sizes[n]
  $("#meta").textContent = selected.id + (size ? " · " + bytes(size) + " bytes in a reference build" : "")
  $("code").textContent = command(selected,n) || ""
  $(".cmd .copy").textContent = "Copy"
}
function details(t) {
  selected = t
  $("#title").textContent = t?.name || "How to use"
  $("#note").textContent = t?.note || "Search by platform or architecture. Sort a column to compare builds. Select a row to choose commands and copy the build command, then run it from the repository root. Profiles show reference sizes on Apple silicon. Preview builds require testing on the target device. The native limit is 300,000 bytes."
  const guide = t?.guide || "tools/README.md"
  $("#guide").href = local ? "../" + guide : repo + (guide.includes(".md") ? "/blob/HEAD/" : "/tree/HEAD/") + guide
  $(".actions").hidden = !t || !canChoose(t)
  $(".cmd").hidden = !t?.build
  $("#meta").textContent = ""
  if (t) {
    profile.replaceChildren(...titles.map((title,i) => new Option(title,String(i))))
    profile.value = String(t.n || 0)
    configure()
  }
  modal.showModal()
}
tabs.forEach((btn, i) => btn.onclick = () => {
  view = i
  tabs.forEach(t => t.setAttribute("aria-pressed", String(t === btn)))
  search.value = ""
  sort = -1
  $("main").scrollTo(0, 0)
  render()
})
profile.onchange = configure
$(".cmd .copy").onclick = e => copy(e.currentTarget, $("code").textContent)
$("#close").onclick = () => modal.close()
$("#help").onclick = () => details()
search.oninput = render
document.addEventListener("keydown", e => {
  if (modal.open) return
  if (e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); search.focus(); search.select() }
  if (e.key === "Escape" && document.activeElement === search) { search.value = ""; render(); search.blur() }
})
render()
