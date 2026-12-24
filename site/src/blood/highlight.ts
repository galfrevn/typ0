/** Blood text, highlighted with the site's `tk-*` classes (the same palette as the package's Rust and TS). */

type Role = "k" | "s" | "n" | "t" | "f" | "a" | "c" | "p"

const KEYWORDS = "namespace pub fn struct enum const type where test let loop while if else match continue break return requires ensures view mut move self Self true false for in is as linear trait impl service layer extern needs fails fail try catch provide assert quote suspends defer errdefer scope fork all race race_ok bundle default shareable from"
const SCALARS = "u8 u16 u32 u64 i8 i16 i32 i64 f32 f64 bool str"

const RULES: [RegExp, Role | null][] = [
  [/\/\/[^\n]*/y, "c"],
  [/"(?:\\.|[^"\\\n])*"?/y, "s"],
  [/@[a-z_]+/y, "a"],
  [/#[0-9a-f]{6,64}\b/y, "n"],
  [/-?\b\d[\d_]*(?:\.\d+)?(?:e-?\d+)?(?:[ui](?:8|16|32|64)|f32|f64)?\b|\b0x[\da-f_]+(?:[ui](?:8|16|32|64))?\b/y, "n"],
  [/\br#[A-Za-z_]\w*/y, null], // a raw identifier such as r#test is a name, never a keyword
  [new RegExp(`\\b(?:${KEYWORDS.split(" ").join("|")})\\b`, "y"), "k"],
  [new RegExp(`\\b(?:${SCALARS.split(" ").join("|")})\\b`, "y"), "t"],
  [/[A-Z]\w*/y, "t"],
  [/[a-z_]\w*(?=\s*\()/y, "f"],
  [/[A-Za-z_]\w*/y, null],
  [/->|=>|::|[{}()[\];,<>=:|&.+*/%-]/y, "p"],
]

const escape = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")

type Run = { role: Role | null; text: string }

/** Text as runs of one role each under a rule table; a run's trailing whitespace belongs to no role. */
function scan(code: string, rules: [RegExp, Role | null][]): Run[] {
  const runs: Run[] = []
  const push = (role: Role | null, text: string) => {
    const last = runs.at(-1)
    if (last && (last.role === role || (last.role && /^\s+$/.test(text)))) last.text += text
    else runs.push({ role, text })
  }
  let i = 0
  outer: while (i < code.length) {
    for (const [re, role] of rules) {
      re.lastIndex = i
      const m = re.exec(code)
      if (m && m[0].length > 0) {
        push(role, m[0])
        i += m[0].length
        continue outer
      }
    }
    push(null, code[i]!)
    i++
  }
  return runs
}

/** Blood text as runs of one role each; a run's trailing whitespace belongs to no role. */
export function bloodRuns(code: string): Run[] {
  return scan(code, RULES)
}

/** A character of code and the class of the token it belongs to. */
export interface InkCell { ch: string; cls: string }

/** One line of code as character cells, each with its token's class. An empty line is one blank cell. */
export function inkCells(line: string): InkCell[] {
  const runs = bloodRuns(line)
  const cells: InkCell[] = []
  for (const run of runs) {
    const body = run.text.trimEnd().length
    for (let i = 0; i < run.text.length; i++) cells.push({ ch: run.text[i]!, cls: run.role && i < body ? `tk-${run.role}` : "" })
  }
  if (cells.length === 0) cells.push({ ch: " ", cls: "" })
  return cells
}

/** Cells as HTML: one span for each run of a class. */
export function cellsHtml(cells: readonly InkCell[]): string {
  let html = ""
  for (let i = 0; i < cells.length;) {
    let j = i
    while (j < cells.length && cells[j]!.cls === cells[i]!.cls) j++
    const text = escape(cells.slice(i, j).map(c => c.ch).join(""))
    html += cells[i]!.cls ? `<span class="${cells[i]!.cls}">${text}</span>` : text
    i = j
  }
  return html
}
