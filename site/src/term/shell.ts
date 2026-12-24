// A few commands over the files the program pushed before it ran one. Everything else is "not found":
// a browser has no processes.
export type Change = { kind: 1 | 2 | 3; path: string; data: string; time?: number }
export type Disk = { files: Map<string, string>; dirs: Set<string> }
type Out = { out: string; code: number }

const ok = (out = ""): Out => ({ out, code: 0 })
const bad = (out: string, code = 1): Out => ({ out: out + "\n", code })

function resolve(cwd: string, path: string): string {
  const parts: string[] = []
  for (const p of (path.startsWith("/") ? path : `${cwd}/${path}`).split("/")) {
    if (p === "..") parts.pop()
    else if (p && p !== ".") parts.push(p)
  }
  return "/" + parts.join("/")
}

/** Words, quotes and the operators ; && || | > >> */
function words(line: string): { text: string; op: boolean }[] {
  const out: { text: string; op: boolean }[] = []
  const re = /\s*(?:(&&|\|\||>>|2>&1|2>\/dev\/null|[;|>\n])|((?:"(?:\\.|[^"\\])*"|'[^']*'|\\.|[^\s;|>&"'\\])+))/gy
  for (let m = re.exec(line); m; m = re.exec(line)) {
    if (m[1]) { if (!m[1].startsWith("2>")) out.push({ text: m[1] === "\n" ? ";" : m[1], op: true }) }
    else out.push({ text: m[2]!.replace(/"((?:\\.|[^"\\])*)"|'([^']*)'|\\(.)/g, (_, d, s, e) => d !== undefined ? d.replace(/\\(["\\$`])/g, "$1") : s ?? e), op: false })
  }
  return out
}

export function run(line: string, start: string, disk: Disk, changes: Change[]): Out {
  let cwd = start
  const { files, dirs } = disk
  dirs.add(start)
  const write = (path: string, data: string) => { files.set(path, data); changes.push({ kind: 1, path, data }) }
  const under = (dir: string) => [...files.keys()].filter(f => f.startsWith(dir + "/")).sort()
  const names = (dir: string) => {
    const at = dir === "/" ? "/" : dir + "/"
    const all = [...files.keys(), ...[...dirs].map(d => d + "/")].filter(f => f.startsWith(at) && f !== at)
    return [...new Set(all.map(f => { const r = f.slice(at.length), i = r.indexOf("/"); return i < 0 ? r : r.slice(0, i + 1) }))].sort()
  }
  // Reads the named files, or stdin when none is named.
  const read = (cmd: string, args: string[], input: string): { name: string; text: string }[] | Out => {
    if (!args.length) return [{ name: "", text: input }]
    const got = []
    for (const a of args) {
      const text = files.get(resolve(cwd, a))
      if (text === undefined) return bad(`${cmd}: ${a}: No such file or directory`)
      got.push({ name: a, text })
    }
    return got
  }
  const rows = (s: string) => { const r = s.split("\n"); if (r.at(-1) === "") r.pop(); return r }

  function one(argv: string[], input: string): Out {
    const [cmd = "", ...rest] = argv
    const flags = rest.filter(a => /^-[a-zA-Z0-9]/.test(a)).join("").replaceAll("-", "")
    const args = rest.filter(a => !/^-[a-zA-Z0-9]/.test(a))
    switch (cmd) {
      case "": case ":": case "true": return ok()
      case "false": return { out: "", code: 1 }
      case "pwd": return ok(cwd + "\n")
      case "echo": return ok(rest.filter(a => a !== "-n" && a !== "-e").join(" ") + (rest[0] === "-n" ? "" : "\n"))
      case "date": return ok(new Date().toString() + "\n")
      case "uname": return ok("Browser\n")
      case "whoami": return ok("you\n")
      case "cd": {
        const to = resolve(cwd, args[0] ?? start)
        if (!dirs.has(to)) return bad(`cd: ${args[0]}: No such file or directory`)
        cwd = to
        return ok()
      }
      case "ls": {
        const at = resolve(cwd, args[0] ?? ".")
        if (files.has(at)) return ok(args[0] + "\n")
        if (!dirs.has(at)) return bad(`ls: ${args[0]}: No such file or directory`)
        const list = names(at).filter(n => flags.includes("a") || !n.startsWith("."))
        if (!flags.includes("l")) return ok(list.map(n => n + "\n").join(""))
        return ok(list.map(n => {
          const dir = n.endsWith("/"), size = dir ? 0 : new TextEncoder().encode(files.get(resolve(at, n))!).length
          return `${dir ? "drwxr-xr-x" : "-rw-r--r--"} ${String(size).padStart(6)} ${n}\n`
        }).join(""))
      }
      case "cat": { const got = read(cmd, args, input); return Array.isArray(got) ? ok(got.map(f => f.text).join("")) : got }
      case "head": case "tail": {
        const i = rest.indexOf("-n"), n = Number(i >= 0 ? rest[i + 1] : flags.replace(/\D/g, "")) || 10
        const got = read(cmd, args.filter(a => i < 0 || a !== rest[i + 1]), input)
        if (!Array.isArray(got)) return got
        return ok(got.map(f => { const r = rows(f.text); return (cmd === "head" ? r.slice(0, n) : r.slice(-n)).map(l => l + "\n").join("") }).join(""))
      }
      case "wc": {
        const got = read(cmd, args, input)
        if (!Array.isArray(got)) return got
        return ok(got.map(({ name, text }) => {
          const n = { l: rows(text).length, w: text.split(/\s+/).filter(Boolean).length, c: new TextEncoder().encode(text).length }
          const show = flags ? [...flags].map(f => n[f as "l"] ?? 0) : [n.l, n.w, n.c]
          return show.map(v => String(v).padStart(7)).join("") + (name && ` ${name}`) + "\n"
        }).join(""))
      }
      case "sort": { const got = read(cmd, args, input); return Array.isArray(got) ? ok(got.flatMap(f => rows(f.text)).sort().map(l => l + "\n").join("")) : got }
      case "grep": {
        const [pattern = "", ...where] = args
        let re: RegExp
        try { re = new RegExp(flags.includes("F") ? pattern.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") : pattern, flags.includes("i") ? "i" : "") } catch { return bad(`grep: bad pattern: ${pattern}`, 2) }
        const targets = where.length || !/[rR]/.test(flags) ? where : ["."]
        const list = targets.flatMap(a => { const at = resolve(cwd, a); return dirs.has(at) ? under(at).map(f => f.slice(cwd.length + 1)) : [a] })
        const got = read(cmd, list, input)
        if (!Array.isArray(got)) return got
        const hits = got.flatMap(({ name, text }) => rows(text).flatMap((l, i) => re.test(l) !== flags.includes("v") ? [`${got.length > 1 ? name + ":" : ""}${flags.includes("n") ? i + 1 + ":" : ""}${l}\n`] : []))
        return { out: flags.includes("c") ? hits.length + "\n" : flags.includes("q") ? "" : hits.join(""), code: hits.length ? 0 : 1 }
      }
      case "find": { const at = resolve(cwd, args[0] ?? "."); return ok(under(at).map(f => (args[0] ?? ".") + f.slice(at.length) + "\n").join("")) }
      case "mkdir": for (const a of args) { const path = resolve(cwd, a); dirs.add(path); changes.push({ kind: 2, path, data: "" }) } return ok()
      case "touch": for (const a of args) if (!files.has(resolve(cwd, a))) write(resolve(cwd, a), ""); return ok()
      case "rm": for (const a of args) {
        const path = resolve(cwd, a)
        if (!files.has(path) && !dirs.has(path)) { if (flags.includes("f")) continue; return bad(`rm: ${a}: No such file or directory`) }
        if (dirs.has(path) && !/[rR]/.test(flags)) return bad(`rm: ${a}: is a directory`)
        for (const f of under(path)) files.delete(f)
        files.delete(path); dirs.delete(path); changes.push({ kind: 3, path, data: "" })
      } return ok()
      case "cp": case "mv": {
        const from = resolve(cwd, args[0] ?? ""), text = files.get(from)
        if (text === undefined || !args[1]) return bad(`${cmd}: ${args[0] ?? ""}: No such file or directory`)
        let to = resolve(cwd, args[1])
        if (dirs.has(to)) to += "/" + from.split("/").pop()
        write(to, text)
        if (cmd === "mv" && to !== from) { files.delete(from); changes.push({ kind: 3, path: from, data: "" }) }
        return ok()
      }
      default: return bad(`sh: ${cmd}: not found (this page has a small shell; install the real thing for yours)`, 127)
    }
  }

  let out = "", code = 0, input = "", skip = false, argv: string[] = [], target = "", append = false
  const list = [...words(line), { text: ";", op: true }]
  for (let i = 0; i < list.length; i++) {
    const w = list[i]!
    if (!w.op) { argv.push(w.text); continue }
    if (w.text === ">" || w.text === ">>") { target = list[++i]?.text ?? ""; append = w.text === ">>"; continue }
    if (!skip) {
      const r = one(argv, input)
      code = r.code
      input = ""
      if (target && target !== "/dev/null") { const path = resolve(cwd, target); write(path, (append ? files.get(path) ?? "" : "") + r.out) }
      else if (w.text === "|") input = r.out
      else if (!target) out += r.out
    }
    argv = []; target = ""
    if (w.text === "&&") skip = code !== 0
    else if (w.text === "||") skip = code === 0
    else if (w.text === ";") skip = false
  }
  return { out, code }
}
