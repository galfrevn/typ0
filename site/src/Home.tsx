import { Fragment, useEffect, useState, type ReactNode } from "react"
import { BloodMetricVal, BloodStamp, BloodTabSpot, CopyHint, suggestTravel, useCopy } from "./blood/bloodUi"
import { Wave } from "./Wave"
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

const { agents } = data.comparison
const project = agents[0]
const size = (project.size / 1000).toFixed(1)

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
    </div>)}</Pages>
    <span className="start-hosts">macOS (Apple silicon) · Linux (x86-64, arm64)</span>
  </div>
}

function Header({ choose }: { choose: (tab: Metric) => void }) {
  return <header className="bs-hero">
    <Masthead/>
    <div className="hero-copy">
      <p className="hero-kicker"><a href="https://blood-lang.org">Built with Blood</a> · v{data.version}</p>
      <h1 className="hero-title"><span>A <em>tiny</em></span> coding agent</h1>
      <div className="hero-actions">
        <div>
          <p>Write code, run tests, and review diffs in your terminal. One {size} KB binary, no runtime to install.</p>
          <a className="try-link" href="#try">Try it in your browser ↓</a>
        </div>
        <Install/>
      </div>
    </div>
    <Wave>
      <a href="#bench" onClick={() => choose("size")}><b>{size} KB</b>on disk</a>
      <a href="#bench" onClick={() => choose("start")}><b>{project.start.toFixed(1)} ms</b>first screen</a>
      <a href="#bench" onClick={() => choose("memory")}><b>{(project.memory / 1e6).toFixed(2)} MB</b>RSS at 2s</a>
    </Wave>
  </header>
}

type Metric = "size" | "start" | "memory"
const metrics: [Metric, string][] = [["size", "on disk"], ["start", "first screen"], ["memory", "memory"]]
const columns = { size: "on disk", start: "startup", memory: "memory" }
const notes = {
  size: "on disk. We count the native executable alone.",
  start: "to the first screen, including setup or sign-in.",
  memory: "of resident memory two seconds after the first screen. Child processes are excluded.",
}

function measurement(metric: Metric, n: number) {
  if (metric === "start") return { n, d: 1, suffix: " ms" }
  if (n < 1e6) return { n: n / 1000, d: 1, suffix: " KB" }
  return { n: n / 1e6, d: n < 1e7 ? 2 : 1, suffix: " MB" }
}

function AllResults() {
  return <details className="bench-results">
    <summary>all measurements</summary>
    <table aria-label="Coding agent benchmarks">
      <thead><tr><th scope="col">agent</th>{metrics.map(([key]) => <th scope="col" key={key}>{columns[key]}</th>)}</tr></thead>
      <tbody>{agents.map(agent => <tr key={agent.name}>
        <th scope="row">{agent.name} <span>v{agent.version}</span></th>
        {metrics.map(([key]) => {
          const { n, d, suffix } = measurement(key, agent[key])
          return <td key={key}>{n.toFixed(d)}{suffix}</td>
        })}
      </tr>)}</tbody>
    </table>
  </details>
}

function Benchmarks({ tab, choose }: { tab: Metric; choose: (tab: Metric) => void }) {
  const index = metrics.findIndex(([key]) => key === tab)
  const step = (delta: 1 | -1) => choose(metrics[(index + delta + metrics.length) % metrics.length][0])
  const largest = Math.max(...agents.map(a => a[tab]))
  const rows = agents.map(agent => {
    const value = agent[tab], ratio = value / project[tab]
    return {
      label: agent.name,
      icon: agent === project ? "./favicon.svg" : `./agents/${agent.name.toLowerCase().replaceAll(" ", "")}.svg`,
      frac: value / largest,
      gain: { n: ratio, d: ratio >= 100 || agent === project ? 0 : ratio < 10 ? 2 : 1, suffix: "×" },
      bloodVal: measurement(tab, value),
      rivalVal: { text: agent.version },
    }
  })
  return <section id="bench" className="bs-band" aria-label="Coding agent benchmarks">
    <div className="bs-rail">
      <h2>benchmarks</h2>
      <p aria-live="polite"><BloodStamp className="bench-stamp"><BloodMetricVal value={rows[0].bloodVal}/></BloodStamp> {notes[tab]}</p>
      <a className="bs-rail-link" href={`${REPO}/blob/HEAD/site/README.md#benchmarks`}>how we measured <OutArrow/></a>
    </div>
    <div className="bs-body agent-charts">
      <ChartDeck bloodName="" maxRows={rows.length} tabs={metrics} tab={tab} onSelect={choose} onStep={step} ariaLabel="Benchmark metric"
        active={{ rows, workloadCol: "agent", gainCol: `vs ${project.name}`, bloodCol: columns[tab], rivalCol: "version", rivalHead: "",
          rivalTitle: "", footLeft: "lower is better", detailLabel: "raw data", detailHref: "./compare.json" }}/>
      <AllResults/>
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
  const [tab, choose] = useState<Metric>("size")
  useSectionKeys()
  useEffect(clicks, [])
  useEffect(jumps, [])
  return <div className="blood-root"><SheetInk/>
    <div id="top" className="blood-sheet bs-full bs-home rd-page">
      <aside className="community" aria-label="Community">
        <svg width="16" height="14" viewBox="0 0 11 9" fill="currentColor" aria-hidden="true">
          <path d="M1 0h3v1h1v1h1V1h1V0h3v1h1v3h-1v1H9v1H8v1H7v1H6v1H5V8H4V7H3V6H2V5H1V4H0V1h1z"/>
        </svg>
        <span>we welcome <a href={`${REPO}#contribute`}>contributors</a> and <a href={`${REPO}#sponsor`}>sponsors</a>.</span>
      </aside>
      <main className="bs-wide-main"><Header choose={choose}/><Try/><Benchmarks tab={tab} choose={choose}/><Scale/><Loop/><Fits/></main>
      <Footer name={project.name} version={data.version}/>
    </div>
  </div>
}
