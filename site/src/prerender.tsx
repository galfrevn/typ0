import { renderToStaticMarkup } from "react-dom/server"
import { Home, ResultsTable } from "./Home"
import { Lockup, SheetInk, REPO, SITE } from "./sheet"
import data from "./data.json"

export { SITE, REPO }
export const portsInk = () => renderToStaticMarkup(<SheetInk/>)
export const portsBrand = () => renderToStaticMarkup(<Lockup/>).replace(' tabindex="0"', "")
export const html = () => renderToStaticMarkup(<div className="prerendered"><Home/></div>)

export function report(css: string, cpu: string, runs: number) {
  const [project, ...others] = data.comparison.agents
  const title = `Terminal coding agent benchmarks | ${project.name} vs ${others.map(a => a.name).join(", ")}`
  const description = `Compare executable size, time to first screen and resident memory for ${data.comparison.agents.length} terminal coding agents on ${cpu}. Includes raw samples and a reproducible test.`
  const url = SITE + "/benchmarks/"
  return "<!doctype html>" + renderToStaticMarkup(<html lang="en">
    <head>
      <meta charSet="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
      <title>{title}</title><meta name="description" content={description}/>
      <link rel="canonical" href={url}/><link rel="icon" href="../favicon.svg"/>
      <meta property="og:title" content={title}/><meta property="og:description" content={description}/>
      <meta property="og:url" content={url}/><meta property="og:image" content={SITE + "/og.png"}/>
      <link rel="stylesheet" href={"../" + css}/>
    </head>
    <body style={{margin: 0}}>
      <main className="blood-sheet report">
        <a href="../">← {project.name}</a>
        <h1>Terminal coding agent <span>benchmarks</span></h1>
        <p>On {cpu}, {project.name} {project.version} took {(project.size / 1000).toFixed(1)} KB on disk, showed its first screen in {project.start.toFixed(1)} ms and used {(project.memory / 1e6).toFixed(2)} MB of resident memory two seconds later.</p>
        <div className="bench-results"><ResultsTable/></div>
        <h2>What does startup measure?</h2>
        <p>We timed each CLI from process launch to its first recognizable screen. Setup and sign-in screens count. We sent no prompts. Model speed and coding quality were outside the scope of this test.</p>
        <h2>How were the results collected?</h2>
        <p>Each executable ran once to warm the cache, then {runs} times in shuffled order on macOS. Each launch used an empty home and working directory. The table shows median startup time and median main-process RSS. Disk size counts only the native executable. Helpers, child processes and additional assets are excluded.</p>
        <nav aria-label="Benchmark resources">
          <a href="../#bench">Interactive charts</a>
          <a href="../compare.json">Raw samples</a>
          <a href={REPO + "/blob/HEAD/site/README.md#benchmarks"}>Reproduce this run ↗</a>
          <a href="../#try">Try {project.name} →</a>
        </nav>
      </main>
    </body>
  </html>)
}
