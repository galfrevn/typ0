import { supported } from "../term/host"
import { setupAccess, openAccess, getAccess, currentModel } from "./access"
import {
  runAgent,
  clearConversation,
  prepareAgent,
  usageLabel,
  type AgentUsage,
  type CodePreview,
  type Project,
} from "./live"
import { diff, shareLink, sharedHash, readRemix, makeCover, publish, readPublished } from "./share"
import { maxVersions, linkId } from "./archive"
const $ = <T extends HTMLElement = HTMLButtonElement>(id: string) => document.getElementById(id) as T
const cmd = $<HTMLTextAreaElement>("cmd"),
  form = $("ask")
const stage = $("stage"),
  state = $("state"),
  output = $("output"),
  source = $("source")
const versions: Project[] = []
const redo: Project[] = []
const receipts = new WeakMap<Project, string>()
const checkpoints = new WeakMap<Project, string>()
const timeline = $("timeline")
const draft = $("draft")
const samples: Record<string, ArrayBuffer> = {}
let font: ArrayBuffer,
  original: Project,
  frame: HTMLIFrameElement | undefined,
  snapshot = "",
  task: AbortController | undefined,
  selected = "dive.js"
const panel = $("console"),
  commands = $("commands")
const menu = $("menu")
const suggestion = $("suggestion")
if (matchMedia("(pointer: coarse)").matches) $("invite").querySelector("b")!.textContent = "Tap"
const prompts = [
  "Give me a submarine",
  "Add a minimap",
  "Make light repel eels",
  "Give me a harpoon",
  "Let me dash with F",
  "Add automatic sonar",
  "Make kelp glow",
  "Add a diving drone",
  "Let coral refill my air",
  "Give me a shield",
  "Reveal caves on sonar",
  "Let me ride the current",
  "Give me a decoy",
  "Turn wrecks into refuges",
  "Make sonar recharge air",
  "Tame the leviathan",
  "Turn water into space",
  "Let me phase through rock",
]
const leviathanIdeas = [
  "Befriend the giant",
  "Build a distraction",
  "Make me invisible",
  "Let me sing to it",
  "Give me camouflage",
]
const wreckIdeas = ["Salvage the wreck", "Rebuild its engine", "Let me pilot this ship"]
const gateIdeas = ["Fix the pressure gate", "Build a tunnel under the gate", "Let me teleport past the gate"]
const remixIdeas = ["Give me a dash", "Add a second player", "Change the gravity", "Add a new level"]
let next = 0
let previousGroup = prompts
function rotatePrompts(contextOnly = false) {
  let group = prompts
  try {
    const saved = snapshot && JSON.parse(snapshot)
    const game = saved?.game
    if (saved?.blocked) group = gateIdeas
    else if (game?.guardian?.near && !game.guardian.passed) group = leviathanIdeas
    else if (game?.wreckage > 0.3) group = wreckIdeas
    else if (saved && !Array.isArray(game?.found)) group = remixIdeas
  } catch {}
  if (previousGroup !== group) {
    next = 0
    previousGroup = group
  } else if (contextOnly) return
  suggestion.textContent = group[next++ % group.length]
  suggestion.setAttribute("aria-label", "Try " + suggestion.textContent)
}
rotatePrompts()
window.setInterval(() => {
  if (document.hidden || !panel.hidden || task || cmd.value || document.querySelector("dialog[open]")) return
  if (!suggestion.matches(":hover, :focus, :active")) rotatePrompts()
}, 6000)
suggestion.onclick = () => {
  cmd.value = suggestion.textContent ?? ""
  promptAgent()
  cmd.setSelectionRange(cmd.value.length, cmd.value.length)
}
function modelLabel() {
  const id = currentModel()
  $("model-name").textContent = id.slice(id.lastIndexOf("/") + 1)
  $("model").title = id + " · /model"
}
function log(text: string, kind = "") {
  const row = document.createElement("div")
  row.className = kind
  row.textContent = text
  output.append(row)
  while (output.childElementCount > 80) output.firstElementChild?.remove()
  output.scrollTop = output.scrollHeight
}
function message(text: string, error = false) {
  log(text, error ? "error" : "")
  if (error) {
    expand(true)
    menu.hidden = true
    output.hidden = false
    output.scrollTop = output.scrollHeight
  }
}
function status(value: string) {
  state.title = state.textContent = value
  if (value === "Repairing…") log("├ Startup or edit failed · repairing once", "tool")
}
function viewport() {
  frame?.contentWindow?.postMessage(
    { type: "viewport", width: stage.clientWidth, height: stage.clientHeight, split: !source.hidden },
    "*",
  )
}
new ResizeObserver(viewport).observe(stage)
function syncInput() {
  const value = !panel.hidden || !!document.querySelector("dialog[open]")
  frame?.contentWindow?.postMessage({ type: "typing", value }, "*")
}
function expand(open: boolean) {
  panel.hidden = !open
  $("terminal").classList.toggle("expanded", open)
  $("agent").setAttribute("aria-expanded", String(open))
  $("agent").setAttribute("aria-label", open ? "Hide agent" : "Open agent")
  if (open) {
    suggest()
    resize()
    output.scrollTop = output.scrollHeight
  } else {
    menu.hidden = true
    cmd.blur()
    frame?.focus()
  }
  syncInput()
}
function promptAgent(slash = false) {
  if (slash && !cmd.value && !task) cmd.value = "/"
  if (!slash && !cmd.value && !task && !output.childElementCount)
    log(
      supported()
        ? "Describe any change. The agent edits the code as you play."
        : "Browser tools · Your AI provider edits the game code as you play.",
      "note",
    )
  expand(true)
  cmd.focus()
}
$("agent").onclick = () => (panel.hidden ? promptAgent() : expand(false))
$("invite").onclick = () => promptAgent()
$("collapse").onclick = () => expand(false)
$("help").onclick = () => {
  if (!cmd.value || cmd.value === "/") promptAgent(true)
  else {
    log(helpText(), "note")
    cmd.focus()
  }
}
$("model").onclick = openAccess
const remix = $<HTMLDialogElement>("remix")
const gameUrl = $<HTMLInputElement>("game-url")
const shareStatus = $("remix-status")
const cover = $<HTMLImageElement>("cover")
const includeHistory = $<HTMLInputElement>("include-history")
const local = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname)
let shareRequest = 0
function showShare(title: string, note: string) {
  $("remix-title").textContent = title
  $("remix-note").textContent = note
  $("remix-files").textContent = shareStatus.textContent = gameUrl.value = ""
  $("link-row").hidden = $("remix-actions").hidden = true
  $("publish-actions").hidden = $("with-history").hidden = cover.hidden = true
  includeHistory.disabled = includeHistory.checked = false
  remix.showModal()
  return ++shareRequest
}
remix.onclose = () => {
  $("play-remix").onclick = null
  $("publish").onclick = $("portable").onclick = null
  cover.removeAttribute("src")
  gameUrl.value = ""
}
$("close-remix").onclick = $("original").onclick = () => remix.close()
gameUrl.onclick = () => gameUrl.select()
$("copy-url").onclick = async () => {
  try {
    await navigator.clipboard.writeText(gameUrl.value)
    shareStatus.textContent = "Link copied."
  } catch {
    gameUrl.focus()
    gameUrl.select()
    shareStatus.textContent = "Copy the selected link with your browser."
  }
}
function changedFiles(files: Project, before: Project) {
  return Object.keys(files).filter((name) => before[name] !== files[name])
}
function displayLink(link: string) {
  gameUrl.value = link
  $("link-row").hidden = false
  $("publish-actions").hidden = $("with-history").hidden = true
  shareStatus.textContent = local
    ? "Local preview. This link only works on this computer."
    : link.length > 2000
      ? "Long link. Some apps may shorten or truncate it."
      : ""
  gameUrl.focus()
  gameUrl.select()
}
async function shareGame() {
  const files = versions.at(-1)
  if (!files || task || !frame) return
  const names = changedFiles(files, original)
  const request = showShare(
    "/share",
    names.length
      ? "Create a link to share this code and cover. Anyone with the link can play and edit. Chat, account and dive progress stay here."
      : "Share the original game. Make an edit to share your own version.",
  )
  const active = () => remix.open && request === shareRequest
  if (!names.length) return displayLink(await shareLink(original, files))
  $("remix-files").textContent = names.join(" · ")
  $("publish-actions").hidden = false
  $("with-history").hidden = versions.length <= 2
  $("publish").disabled = true
  $("portable").disabled = false
  $("portable").title = "Keep changes in the URL without uploading a cover or saving the code on a server."
  shareStatus.textContent = "Capturing cover…"
  let portable = false
  $("portable").onclick = async () => {
    portable = true
    $("publish").disabled = $("portable").disabled = true
    try {
      const link = await shareLink(original, files)
      if (active()) {
        displayLink(link)
        cover.hidden = true
        $("remix-note").textContent =
          "This link contains your latest edits only. It needs the same base version of Sonar."
      }
    } catch (e) {
      if (!active()) return
      portable = false
      $("portable").disabled = false
      $("publish").disabled = !!cover.hidden
      shareStatus.textContent = e instanceof Error ? e.message : "Couldn’t create a link."
    }
  }
  try {
    const image = await makeCover(frame)
    if (!active() || portable) return
    cover.src = image
    cover.hidden = false
    $("publish").disabled = false
    shareStatus.textContent = local ? "Local preview. Links are saved on this computer." : ""
    $("publish").onclick = async () => {
      $("publish").disabled = $("portable").disabled = includeHistory.disabled = true
      shareStatus.textContent = "Creating link…"
      try {
        const steps = includeHistory.checked ? versions.slice(1) : [files]
        const link = await publish(steps, image)
        if (active()) {
          displayLink(link)
          $("remix-note").textContent = "Anyone with this link can play, edit and share this version."
        }
      } catch (e) {
        if (active()) shareStatus.textContent = e instanceof Error ? e.message : "Couldn’t create this link."
      } finally {
        if (active()) $("publish").disabled = $("portable").disabled = includeHistory.disabled = false
      }
    }
  } catch {
    if (active() && !portable) shareStatus.textContent = "No canvas preview available. Try a code-only link."
  }
}
$("share").onclick = shareGame
async function offerRemix(encoded: string | null, id: string | null) {
  const request = showShare("Shared game", "Checking the shared files…")
  try {
    const shared: Project[] = []
    if (id !== null) shared.push(...(await readPublished(id)))
    else if (encoded !== null) {
      const result = await readRemix(original, encoded)
      if (result) shared.push(result.files)
    }
    if (!remix.open || request !== shareRequest) return
    const files = shared.at(-1)
    if (!files) {
      $("remix-note").textContent = "This link uses a different version of Sonar. Close to play the original."
      return
    }
    if (id && linkId.test(id)) {
      cover.src = "/api/remix?cover=" + id
      cover.hidden = false
    }
    const names = changedFiles(files, original)
    $("remix-note").textContent =
      "This version runs code edited by another player. Only open links you trust. You can keep editing and share your own version."
    $("remix-files").textContent = (shared.length > 1 ? shared.length + " versions · " : "") + names.join(" · ")
    $("remix-actions").hidden = false
    $("play-remix").onclick = async () => {
      $("play-remix").disabled = true
      $("original").disabled = $("close-remix").disabled = true
      remix.oncancel = (e) => e.preventDefault()
      shareStatus.textContent = "Starting remix…"
      try {
        await launch(files, undefined, "")
        for (const version of shared) remember(version, "Shared code")
        selected = names[0] ?? "game.js"
        log("Playing shared code · " + names.join(", "), "note")
        remix.close()
        sync()
        frame?.focus()
      } catch {
        shareStatus.textContent = "The remix failed to start. The original is still available."
      } finally {
        $("play-remix").disabled = $("original").disabled = $("close-remix").disabled = false
        remix.oncancel = null
      }
    }
  } catch {
    if (!remix.open || request !== shareRequest) return
    $("remix-note").textContent = "Couldn’t load this link. Check the URL or close to play the original."
  }
}
function remember(files: Project, label: string) {
  versions.push(files)
  receipts.set(files, label)
  if (versions.length > maxVersions + 1) versions.splice(1, 1)
  redo.length = 0
}
function showHistory(show: boolean) {
  if (show && source.hidden) $("file").click()
  timeline.hidden = !show
  $("history").setAttribute("aria-expanded", String(show))
  if (show) renderHistory()
}
function renderHistory() {
  timeline.replaceChildren()
  const items = [...versions, ...redo.toReversed()]
  for (let i = items.length - 1; i >= 0; i--) {
    const files = items[i]
    const button = document.createElement("button")
    const number = document.createElement("b")
    number.textContent = "v" + i
    const name = document.createElement("span")
    name.textContent = i === 0 ? "Original game" : changedFiles(files, items[i - 1]).join(" · ")
    const info = document.createElement("small")
    info.textContent = receipts.get(files) ?? ""
    name.append(info)
    const action = document.createElement("span")
    const current = i === versions.length - 1
    action.textContent = current ? "Playing" : "Restore"
    button.disabled = !!task || current
    button.setAttribute("aria-current", String(current))
    button.append(number, name, action)
    button.onclick = () => void submit(i)
    timeline.append(button)
  }
}
$("history").onclick = () => showHistory(!!timeline.hidden)
function sync() {
  if (!timeline.hidden) renderHistory()
  $("share").disabled = !versions.length || !!task
  $("undo").disabled = !!task || versions.length <= 1
  $("file").disabled = !versions.length
  $("help").disabled = $("connect").disabled = $("model").disabled = !!task
  $("send").disabled = !versions.length
  $("terminal").classList.toggle("working", !!task)
  $("send").textContent = task ? "stop" : "send"
  $("send").title = task ? "Cancel" : "Send (Enter)"
  $("send").setAttribute("aria-label", task ? "Cancel" : "Send to agent")
  cmd.placeholder = task
    ? "Write a follow-up…"
    : versions.length > 1
      ? "What should change next?"
      : "What would you like to change?"
  syncInput()
}
function changes(before: string, after: string) {
  const lines = before.split("\n")
  const patches = diff(before, after)
  const details = document.createElement("details")
  const summary = document.createElement("summary")
  summary.textContent = patches.length === 1 ? "Changes at line " + (patches[0][0] + 1) : patches.length + " changes"
  details.open = true
  const pre = document.createElement("pre")
  for (const [at, removed, added] of patches.slice(0, 100)) {
    if (patches.length > 1) pre.append("L" + (at + 1) + "\n")
    for (const [tag, sign, group] of [
      ["del", "− ", lines.slice(at, at + removed)],
      ["ins", "+ ", added],
    ] as const) {
      if (!group.length) continue
      const chunk = document.createElement(tag)
      chunk.textContent = group.map((line) => sign + line).join("\n")
      pre.append(chunk)
    }
  }
  if (patches.length > 100) pre.append("Showing first 100 changes.")
  details.append(summary, pre)
  return details
}
let previewFrame = 0
let incoming: CodePreview | undefined
let previewOpened = false
function preview(change: CodePreview) {
  incoming = change
  if (previewFrame) return
  previewFrame = requestAnimationFrame(() => {
    previewFrame = 0
    if (!incoming || !task || task.signal.aborted) return
    if (!previewOpened) {
      previewOpened = true
      showHistory(false)
      if (incoming.path && Object.hasOwn(versions.at(-1)!, incoming.path)) selected = incoming.path
      if (source.hidden) $("file").click()
      else inspect()
    }
    const { path, tool, before, after } = incoming
    draft.hidden = false
    $("draft-name").textContent = "● Live · " + tool + " " + path
    draft.querySelector("del")!.textContent = before
    draft.querySelector("ins")!.textContent = after
    draft.scrollTop = draft.scrollHeight
  })
}
function endPreview() {
  incoming = undefined
  cancelAnimationFrame(previewFrame)
  previewFrame = 0
  draft.hidden = true
}
function inspect() {
  const files = versions.at(-1)!
  const tabs = $("tabs")
  tabs.replaceChildren()
  for (const name of Object.keys(files)) {
    const b = document.createElement("button")
    b.textContent = name
    b.classList.toggle("selected", name === selected)
    b.onclick = () => {
      selected = name
      inspect()
    }
    tabs.append(b)
  }
  tabs.querySelector(".selected")?.scrollIntoView({ block: "nearest", inline: "nearest" })
  source.querySelector("details")?.remove()
  const pre = $("listing")
  $("total").textContent = Object.keys(files).length + " files"
  const prior = versions.at(-2)
  const changed = prior && prior[selected] !== files[selected]
  if (changed) pre.before(changes(prior[selected] ?? "", files[selected]))
  const lines = files[selected].split("\n")
  if (lines.length > 5000) {
    pre.textContent = files[selected]
    pre.scrollTop = pre.scrollLeft = 0
    return
  }
  const rows = document.createDocumentFragment()
  const tokens =
    /\/\/.*|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\b(?:export|import|from|const|let|class|function|if|else|return|for|of|new|true|false|this|\d+(?:\.\d+)?)\b/g
  for (const line of lines) {
    const row = document.createElement("span")
    let at = 0
    if (selected.endsWith(".js") && line.length < 2048)
      for (const match of line.matchAll(tokens)) {
        const token = match[0]
        const tag = document.createElement(token.startsWith("//") ? "i" : /^['"\d]/.test(token) ? "em" : "b")
        tag.textContent = token
        row.append(line.slice(at, match.index), tag)
        at = match.index + token.length
      }
    row.append(line.slice(at))
    rows.append(row)
  }
  pre.replaceChildren(rows)
  pre.scrollTop = pre.scrollLeft = 0
  if (changed) {
    const before = (prior[selected] ?? "").split("\n")
    const line = lines.findIndex((text, i) => before[i] !== text)
    pre.children[line < 0 ? lines.length - 1 : line]?.scrollIntoView({ block: "center" })
  }
}
$("file").onclick = () => {
  source.hidden = !source.hidden
  $("game").classList.toggle("split", !source.hidden)
  resize()
  $("file").setAttribute("aria-expanded", String(!source.hidden))
  if (!source.hidden) inspect()
  if (panel.hidden) frame?.focus()
  else cmd.focus()
}
$("close-source").onclick = () => $("file").click()
function report(reason: unknown) {
  status("Error")
  message(reason instanceof Error ? reason.message : String(reason), true)
}

// Only the opaque child executes edited code. Keep the old frame until the new one renders.
function launch(files: Project, signal?: AbortSignal, resume = snapshot) {
  return new Promise<void>((resolve, reject) => {
    const child = document.createElement("iframe")
    child.title = "Sonar"
    if (frame) child.className = "pending"
    child.sandbox.add("allow-scripts")
    child.allow = "autoplay"
    child.src = "/play/sandbox/"
    let booted = false
    let timeout = 0
    function watch() {
      clearTimeout(timeout)
      if (!document.hidden)
        timeout = window.setTimeout(() => {
          fail(booted ? "The game module timed out while loading." : "The game frame didn’t respond.")
        }, 10000)
    }
    function cleanup() {
      clearTimeout(timeout)
      document.removeEventListener("visibilitychange", watch)
      window.removeEventListener("message", receive)
      signal?.removeEventListener("abort", abort)
    }
    function fail(error: string) {
      cleanup()
      child.remove()
      reject(Error(error))
    }
    function abort() {
      fail("Canceled")
    }
    function receive(e: MessageEvent) {
      if (e.source !== child.contentWindow || e.origin !== "null") return
      if (e.data?.type === "boot" && !booted) {
        booted = true
        watch()
        child.contentWindow!.postMessage(
          { type: "start", files, font, samples, snapshot: resume, checking: !!frame },
          "*",
        )
      }
      if (e.data?.type === "failed") fail("Couldn’t run the game. " + String(e.data.message).slice(0, 400))
      if (e.data?.type === "ready") {
        cleanup()
        const playing = frame && document.activeElement === frame
        frame?.remove()
        $("loading").hidden = true
        frame = child
        viewport()
        snapshot = resume
        child.className = ""
        if (playing && panel.hidden && !document.querySelector("dialog[open]")) child.focus()
        syncInput()
        resolve()
      }
    }
    window.addEventListener("message", receive)
    document.addEventListener("visibilitychange", watch)
    watch()
    signal?.addEventListener("abort", abort, { once: true })
    stage.append(child)
  })
}
window.addEventListener("message", (e) => {
  if (!frame || e.source !== frame.contentWindow || e.origin !== "null") return
  const data = e.data
  if (data?.type === "close-code" && !source.hidden && !document.querySelector("dialog[open]")) $("file").click()
  if (data?.type === "agent" && !document.querySelector("dialog[open]")) promptAgent(data.commands === true)
  if (data?.type === "save" && typeof data.snapshot === "string" && data.snapshot.length < 65536) {
    snapshot = data.snapshot
    if (panel.hidden && !suggestion.matches(":hover, :focus, :active")) rotatePrompts(true)
  }
  if (data?.type === "failed")
    report(
      "Game error. " +
        String(data.message).slice(0, 400) +
        (versions.length > 1 ? "\nUse /undo to revert the last code change." : ""),
    )
})
function resize() {
  cmd.style.height = "auto"
  cmd.style.height = cmd.scrollHeight + "px"
  form.classList.toggle("typed", !!cmd.value)
}
const actions: Record<string, [string, () => void]> = {
  help: ["show available slash commands", () => log(helpText(), "note")],
  intro: [
    "show the quick guide",
    () =>
      log(
        "Swim with WASD or drag. Find three beacons and reach the pod.\nPress Tab to ask the agent for any change. It edits the live game. Use /undo to go back.",
        "note",
      ),
  ],
  code: ["toggle source view", () => $("file").click()],
  share: ["copy a link to this game", shareGame],
  model: ["choose a model", openAccess],
  login: ["connect your provider", openAccess],
  undo: ["revert the last edit and keep diving", () => void submit(versions.length - 2)],
  redo: ["restore an undone edit", () => void submit(versions.length)],
  history: ["browse and restore versions", () => showHistory(true)],
  clear: [
    "start a fresh conversation",
    () => {
      clearConversation()
      output.replaceChildren()
    },
  ],
}
const helpText = () =>
  Object.entries(actions)
    .map(([name, [label]]) => "/" + name.padEnd(8) + label)
    .join("\n")
let choice = 0
function highlight(index: number) {
  const rows = commands.querySelectorAll("button")
  if (!rows.length) return
  choice = (index + rows.length) % rows.length
  rows.forEach((row, i) => row.classList.toggle("selected", i === choice))
  rows[choice].scrollIntoView({ block: "nearest" })
}
function suggest() {
  commands.replaceChildren()
  if (!task && cmd.value.startsWith("/"))
    for (const [name, [label, action]] of Object.entries(actions)) {
      if (!("/" + name).startsWith(cmd.value.toLowerCase())) continue
      const button = document.createElement("button")
      const title = document.createElement("span")
      title.textContent = "/" + name
      const group = document.createElement("small")
      group.textContent =
        name === "code" || name === "undo" || name === "share" || name === "redo" || name === "history"
          ? "Project"
          : name === "model" || name === "login"
            ? "Account"
            : "General"
      button.append(title, label, group)
      button.onclick = () => {
        cmd.value = ""
        resize()
        suggest()
        cmd.focus()
        action()
      }
      commands.append(button)
    }
  output.hidden = !!commands.childElementCount
  menu.hidden = !output.hidden
  highlight(0)
}
// Both edits and undo carry the live dive into the replacement frame.
function captureDive() {
  return new Promise<string>((resolve, reject) => {
    const { port1, port2 } = new MessageChannel()
    function finish(data: unknown) {
      clearTimeout(timer)
      port1.close()
      if (typeof data === "string" && data.length && data.length < 65536) resolve(data)
      else reject(Error("Couldn’t capture the current dive. Your game is unchanged."))
    }
    const timer = setTimeout(finish, 1000)
    port1.onmessage = (e) => finish(e.data)
    frame?.contentWindow?.postMessage({ type: "capture" }, "*", [port2])
  })
}
async function submit(target?: number) {
  const undo = target !== undefined
  if (task) return
  if (undo && target < 0) return log("No edit to undo.", "note")
  if (undo && target >= versions.length + redo.length) return log("No edit to redo.", "note")
  if (panel.hidden && !undo) expand(true)
  if (!undo && !menu.hidden) {
    commands.querySelectorAll("button")[choice]?.click()
    return
  }
  const current = versions.at(-1),
    prompt = cmd.value.trim()
  if (!current || (!undo && !prompt)) {
    cmd.focus()
    return
  }
  if (!undo && prompt.startsWith("/")) {
    log("Unknown command. Try /help.", "error")
    return
  }
  if (!undo) {
    try {
      getAccess()
    } catch {
      openAccess()
      return
    }
  }
  task = new AbortController()
  const signal = task.signal
  let usage: AgentUsage | undefined
  previewOpened = false
  const started = performance.now()
  const elapsed = () => ((performance.now() - started) / 1000).toFixed(1) + "s"
  const clock = window.setInterval(() => {
    $("elapsed").textContent = elapsed() + (usage?.usd != null ? " · " + usageLabel(usage).split(" · ").at(-1) : "")
  }, 250)
  sync()
  async function applyCode(files: Project) {
    let resume: string | undefined
    try {
      resume = await captureDive()
      signal.throwIfAborted()
      checkpoints.set(current!, resume)
      await launch(files, signal, resume)
      return true
    } catch (error) {
      signal.throwIfAborted()
      // A different game may use an incompatible save format or lack a capture handler.
      const prior = checkpoints.get(files) ?? (files === original ? "" : undefined)
      if (!undo || prior === undefined || prior === resume) throw error
      await launch(files, signal, prior)
      return false
    }
  }
  try {
    if (undo) {
      const reverting = target === versions.length - 2
      const chosen = versions[target] ?? redo[redo.length - 1 - (target - versions.length)]
      status("Restoring v" + target + "…")
      const continued = await applyCode(chosen)
      while (target < versions.length - 1) redo.push(versions.pop()!)
      while (target >= versions.length) versions.push(redo.pop()!)
      if (!Object.hasOwn(chosen, selected)) selected = "game.js"
      clearConversation()
      status(reverting ? "Edit reverted" : "Restored v" + target)
      if (continued) message(state.textContent + ". Your game continues.")
      else {
        status(checkpoints.has(chosen) ? "Last compatible save restored" : "Original game restored")
        message(state.textContent + ". This version couldn't use the current save.")
      }
    } else {
      log(prompt, "prompt")
      cmd.value = ""
      resize()
      const result = await runAgent(
        current,
        prompt,
        status,
        signal,
        snapshot,
        (tool) => log("├ " + tool, "tool"),
        async (files) => {
          status("Testing changes…")
          endPreview()
          await applyCode(files)
        },
        preview,
        (value) => {
          usage = value
        },
      )
      const changed = Object.keys(result.files).filter((name) => result.files[name] !== current[name])
      if (changed.length) {
        remember(result.files, usageLabel(result.usage))
        selected = changed[0]
        status("Edited · " + changed.join(", "))
      } else status("No code changes")
      log("└ " + state.textContent, "tool")
      log(usageLabel(result.usage), "receipt")
      message(result.reply)
      if (changed.length && source.hidden && !previewOpened) {
        $("file").click()
        return
      }
    }
    if (!source.hidden) inspect()
  } catch (e) {
    if (usage?.calls) log("Reported before interruption · " + usageLabel(usage), "receipt")
    if (signal.aborted) {
      status("Canceled")
      message("The previous version is still running.")
    } else report(e)
  } finally {
    endPreview()
    clearInterval(clock)
    $("elapsed").textContent = ""
    task = undefined
    sync()
    if (!panel.hidden) suggest()
  }
}
$("undo").onclick = () => void submit(versions.length - 2)
$("send").onclick = () => (task ? task.abort() : void submit())
cmd.onkeydown = (e) => {
  if (!menu.hidden && ["ArrowDown", "ArrowUp"].includes(e.key)) {
    e.preventDefault()
    highlight(choice + (e.key === "ArrowDown" ? 1 : -1))
  }
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    if (!task) void submit()
  }
}
cmd.onfocus = () => expand(true)
cmd.oninput = () => {
  resize()
  suggest()
}
window.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector("dialog[open]")) return
  if (e.key === "Tab" && !e.shiftKey && panel.hidden && !source.contains(document.activeElement)) {
    e.preventDefault()
    if (!e.repeat) promptAgent()
    return
  }
  if (e.key === "Escape") {
    if (!menu.hidden) {
      cmd.value = ""
      suggest()
      resize()
      cmd.focus()
    } else if (!panel.hidden) expand(false)
    else if (!source.hidden) $("file").click()
  } else if (e.target !== cmd && !(e.target instanceof HTMLButtonElement) && (e.key === "/" || e.key === "Enter")) {
    e.preventDefault()
    promptAgent(e.key === "/")
  }
})
window.addEventListener("blur", () => {
  if (document.activeElement === frame && !panel.hidden && !document.querySelector("dialog[open]")) expand(false)
})
window.addEventListener("resize", resize)
for (const name of ["keydown", "keyup"] as const)
  window.addEventListener(name, (e) => {
    if (
      e.ctrlKey ||
      e.altKey ||
      e.metaKey ||
      e.target === cmd ||
      document.querySelector("dialog[open]") ||
      !panel.hidden ||
      source.contains(document.activeElement)
    )
      return
    if (!/^(?:[a-z0-9 ]|ArrowUp|ArrowDown|ArrowRight|ArrowLeft|Shift)$/i.test(e.key)) return
    if (e.key === " " && e.target instanceof HTMLButtonElement) return
    e.preventDefault()
    frame?.contentWindow?.postMessage(
      { type: "key", key: e.key, code: e.code, shiftKey: e.shiftKey, down: name === "keydown", repeat: e.repeat },
      "*",
    )
  })
window.addEventListener("accesslogout", () => {
  cmd.value = ""
  resize()
  output.replaceChildren()
  suggest()
  log("Signed out. Your game and code are still in this tab.", "note")
})
window.addEventListener("accesschange", () => {
  task?.abort()
  clearConversation()
  modelLabel()
  try {
    getAccess()
    status("")
    if (supported()) void prepareAgent().catch(() => {})
    if (cmd.value) promptAgent()
  } catch {
    status("Signed out")
  }
})
async function asset(url: string) {
  const r = await fetch(url)
  if (!r.ok) throw Error("Missing asset " + url)
  return r
}
async function start() {
  const [project] = await Promise.all([
    asset("/play/project.json").then((r) => r.json() as Promise<Project>),
    asset("/fonts/openmono-regular-latin.woff2").then(async (r) => {
      font = await r.arrayBuffer()
    }),
    ...["water", "breath", "hull"].map(async (name) => {
      samples[name] = await (await asset("/sonar/" + name + ".mp3")).arrayBuffer()
    }),
  ])
  await launch(project)
  original = project
  versions.push(project)
  status("")
  sync()
  const encoded = sharedHash()
  const id = new URLSearchParams(location.search).get("remix")
  if (id !== null || encoded !== null) await offerRemix(encoded, id)
}
setupAccess()
for (const dialog of document.querySelectorAll("dialog"))
  new MutationObserver(syncInput).observe(dialog, { attributes: true, attributeFilter: ["open"] })
modelLabel()
sync()

function connectGame() {
  const loading = $("loading")
  loading.disabled = true
  loading.textContent = "Loading dive…"
  status("Loading…")
  output.replaceChildren()

  void start().catch((error) => {
    report(error)
    loading.textContent = "↻ Retry"
    loading.disabled = false
  })
}
$("loading").onclick = connectGame
connectGame()
