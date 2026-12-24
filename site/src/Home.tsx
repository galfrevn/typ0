import { Fragment, useEffect, useState, type ReactNode } from "react"
import { BloodMetricVal, BloodStamp, BloodTabSpot, CopyHint, suggestTravel, useCopy } from "./blood/bloodUi"
import { InkFieldBg } from "./blood/InkFieldBg"
import { ChartDeck, useSectionKeys } from "./blood/BenchCharts"
import { Tabs } from "./blood/FeatureSections"
import { NeoBloodCode, type NeoLineSpec } from "./blood/NeoBloodCode"
import { Pages } from "./blood/Travel"
import { clicks } from "./blood/Click"
import { jumps } from "./blood/Jump"
import { Footer, Masthead, OutArrow, REPO, SITE, SheetInk } from "./sheet"
import { Scale } from "./Scale"
import { Try } from "./Try"
import data from "./data.json"
import "@xterm/xterm/css/xterm.css"
import "./blood/landing.css"
import "./blood/home-preview.css"
import "./site.css"

const size = Math.round(data.size.disk.typ0 / 1000), frame = Math.round(data.start.frame.typ0)

const starts = {
  terminal: `curl -fsSL ${SITE}/install.sh | sh`,
  agent: `Read ${SITE}/install.md and install typ0.`,
}
type Start = keyof typeof starts
const ways = Object.keys(starts) as Start[]

// Long addresses may only wrap after a slash.
const Breaks = ({ text }: { text: string }) => text.split(/\b\/\b/).map((s, i) => i ? <Fragment key={i}>/<wbr/>{s}</Fragment> : s)

function Command({ way }: { way: Start }) {
  const text = starts[way]!, [copied, copy] = useCopy(text)
  return <button type="button" className="bs-command start-command" onClick={copy} aria-label={way === "agent" ? "Copy the prompt for a coding agent" : "Copy the install command"}>
    <span className="start-lines">{text.split("\n").map(line => <span key={line} className="start-line">
      {line.split(/(https:\S+)/).map((s, i) => i % 2 ? <span key={i} className="start-url"><Breaks text={s}/></span> : s)}</span>)}</span>
    <CopyHint copied={copied}/>
  </button>
}

function Install() {
  const [way, choose] = useState<Start>(ways[0]!)
  return <div className="bs-install-inline">
    <div className="bs-install-bar"><div className="bs-tabs" role="tablist" aria-label="Ways to install">
      {ways.map((key, i) => <button key={key} role="tab" tabIndex={way === key ? 0 : -1} aria-selected={way === key} data-current={way === key ? "" : undefined}
        onClick={() => { suggestTravel(ways.indexOf(way), i); choose(key) }}>{key}</button>)}
      <BloodTabSpot/>
    </div></div>
    <Pages index={ways.indexOf(way)} className="ink-pages start-pages">{ways.map(key => <div key={key}>
      <Command way={key}/>
      <a className="start-github" href={REPO}>GitHub <OutArrow/></a>
      <span className="start-hosts">macOS on Apple silicon, Linux on x86-64 and arm64</span>
    </div>)}</Pages>
  </div>
}

function Header() {
  return <header id="top" className="bs-hero">
    <InkFieldBg/>
    <Masthead/>
    <h1 className="bs-sr-only">Blood Type 0: typ0, a tiny coding agent for your terminal</h1>
    <div className="bs-hero-sub">
      <p className="bs-hero-lead">
        a <BloodStamp href="#try">tiny</BloodStamp> coding agent for your terminal.<br/>
        one <BloodStamp href="#scale">{size} KB</BloodStamp> file. first frame in <BloodStamp href="#bench">{frame} ms</BloodStamp>.<br/>
        written in <a href="https://blood-lang.org">Blood</a>.
      </p>
      <p className="hero-warning"><strong>early, v{data.version}.</strong> <code>--mode ask</code> makes it ask before it acts.</p>
      <Install/>
    </div>
  </header>
}

type Pair = { typ0: number; fx: number }
type Suite = "size" | "start" | "stream" | "shell" | "memory" | "prompt"
const ms = (n: number) => ({ n, d: 2, suffix: " ms" })
const bytes = (n: number) => n < 1e6 ? { n: n / 1000, d: n < 1e5 ? 1 : 0, suffix: " kB" } : { n: n / 1e6, d: 1, suffix: " MB" }
const suites: { id: Suite; show: (n: number) => { n: number; d: number; suffix: string }; more: string; less: string; rows: [string, Pair][]; text: string }[] = [
  { id: "size", show: bytes, more: "smaller", less: "larger", rows: [["on disk", data.size.disk], ["download", data.size.download]], text: "smaller than fx." },
  { id: "start", show: ms, more: "faster", less: "slower", rows: [["first output", data.start.output], ["first frame", data.start.frame], ["quit", data.start.quit], ["--version", data.start.version]], text: "faster to the first output." },
  { id: "stream", show: ms, more: "faster", less: "slower", rows: [["first word", data.stream.first], ["each word", data.stream.word]], text: "faster from model to screen." },
  { id: "shell", show: ms, more: "faster", less: "slower", rows: [["one command", data.shell]], text: "less waiting per command." },
  { id: "memory", show: bytes, more: "less", less: "more", rows: [["idle", data.memory.idle], ["starting", data.memory.start], ["150 steps", data.memory.long]], text: "less memory at rest." },
  { id: "prompt", show: bytes, more: "smaller", less: "larger", rows: [["first request", data.prompt]], text: "smaller first request." },
]
const suiteTabs = suites.map(({ id }) => [id, id] as const)
const digits = (n: number) => n >= 10 ? 0 : 2

function Benchmarks() {
  const [tab, choose] = useState<Suite>("size")
  const suite = suites.find(s => s.id === tab)!
  const step = (d: 1 | -1) => choose(old => suites[(suites.findIndex(s => s.id === old) + d + suites.length) % suites.length]!.id)
  const lead = (s: typeof suite) => s.rows[0]![1].fx / s.rows[0]![1].typ0
  const rows = suite.rows.map(([label, { typ0, fx }]) => {
    const wins = typ0 <= fx, n = wins ? fx / typ0 : typ0 / fx
    return { label, frac: Math.min(1, typ0 / fx), loss: !wins, gain: { n, d: digits(n), suffix: `× ${wins ? suite.more : suite.less}` }, bloodVal: suite.show(typ0), rivalVal: suite.show(fx) }
  })
  return <section id="bench" className="bs-band" aria-label="Benchmarks">
    <div className="bs-rail">
      <h2>really light</h2>
      <div className="bench-headlines">
        <p><BloodStamp className="speed-stamp"><BloodMetricVal value={{ n: lead(suite), d: digits(lead(suite)), suffix: "×" }}/></BloodStamp> {suite.text}</p>
        {suites.map(s => <p key={s.id} aria-hidden="true"><BloodStamp className="speed-stamp">{lead(s).toFixed(digits(lead(s)))}×</BloodStamp> {s.text}</p>)}
      </div>
      <a className="bs-rail-link" href="./bench.txt">full results <OutArrow/></a>
    </div>
    <div className="bs-body tool-charts">
      <ChartDeck bloodName="typ0" maxRows={4} tabs={suiteTabs} tab={tab} onSelect={choose} onStep={step} ariaLabel="Benchmarks"
        active={{ rows, workloadCol: "", gainCol: "", bloodCol: "typ0", rivalCol: "fx", rivalTitle: "", footLeft: "", detailLabel: "full results", detailHref: "./bench.txt" }}/>
      <p className="try bench-note">medians, fx {data.fx}, {data.machine}.</p>
    </div>
  </section>
}

// Shortened from src/tui.blood and src/sys.blood.
const code = (text: string, mark: string): NeoLineSpec[] => text.split("\n").map((line, i) => ({ id: `${mark}${i}`, code: line, mark: line.includes(mark) ? mark : undefined }))
const sources = {
  loop: code(`while !ui.quit {
    let ev = app.sys.C.wait(app_timeout(ui, now))
    if (ev & app.sys.EV_STDIN) != 0 {
        app_read_keys(mut ui, mut keys, mut io_buf)
    }
    ui.a.poll(mut events)
    app_handle_events(mut ui, move events, now, prev_used)
    if app_should_paint(ui, now) { app_draw(mut ui, now) }
}`, "wait"),
  kernel: code(`pub extern service C {
    fn wait(timeout_ms: i32) -> u32 = "sys_wait";
    fn stdin_read(mut out: [u8]) -> i64 = "sys_stdin_read";
    fn stdout_write(data: [u8]) -> i32 = "sys_stdout_write";
    fn net_open(url: [u8], headers: [u8], body: [u8]) -> i32 = "sys_net_open";
    fn net_read(h: i32, mut out: [u8]) -> i64 = "sys_net_read";
    fn proc_spawn(cmd: [u8], cwd: [u8]) -> i32 = "sys_proc_spawn";
}`, "extern"),
}
type Source = keyof typeof sources
const sourceTabs: [Source, string][] = [["loop", "loop"], ["kernel", "kernel"]]
function Loop() {
  const [tab, choose] = useState<Source>("loop"), index = sourceTabs.findIndex(([id]) => id === tab)
  return <section id="loop" className="bs-band" aria-label="How it works">
    <div className="bs-rail"><h2>one loop</h2><p>one thread. it waits, reads and draws.</p>
      <a className="bs-rail-link" href={`${REPO}/tree/HEAD/src`}>src <OutArrow/></a></div>
    <div className="bs-body">
      <Tabs items={sourceTabs} value={tab} onChange={choose} label="Source"/>
      <Pages index={index}>{sourceTabs.map(([id]) => <NeoBloodCode key={id} lines={sources[id]}/>)}</Pages>
    </div>
  </section>
}

const fits: [string, ReactNode][] = [
  ["edits", <>diffs, syntax checks</>],
  ["undo", <><code>/undo</code> and <code>/redo</code>, in a git repository for commands too</>],
  ["sandbox", <>commands stay in your project, away from your keys</>],
  ["permissions", <><code>auto</code>, <code>ask</code>, <code>full</code></>],
  ["models", <>any on the Vercel AI Gateway, Ollama, your own server</>],
  ["many at once", <><code>typ0 each</code>, one agent per line. <code>typ0 race</code>, the first that passes wins</>],
  ["git", <><code>typ0 commit</code>, <code>typ0 pr</code></>],
  ["sees", <>pictures, PDFs, notebooks</>],
  ["extend", <>skills, MCP, editors over ACP</>],
  ["sessions", <>search, resume, fork, compact</>],
  ["scripts", <><code>typ0 ask</code>, text, JSON or your schema</>],
  ["looks", <>21 themes</>],
]

function Fits() {
  return <section id="fits" className="bs-band" aria-label="Features">
    <div className="bs-rail"><h2>what fits in {size} KB</h2></div>
    <dl className="bs-body fits">{fits.map(([name, text]) => <div key={name}><dt>{name}</dt><dd>{text}</dd></div>)}</dl>
  </section>
}

export function Home() {
  useSectionKeys()
  useEffect(clicks, [])
  useEffect(jumps, [])
  return <div className="blood-root"><SheetInk/>
    <div className="blood-sheet bs-has-ink bs-full bs-home rd-page">
      <main className="bs-wide-main"><Header/><Try/><Benchmarks/><Scale/><Loop/><Fits/></main>
      <Footer/>
    </div>
  </div>
}
