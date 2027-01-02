// Keep every attempt, including failures. Each task and pass must have all seven agents.
export function taskCharts(name: string, csv: string) {
  const agents = new Map(Object.entries({ self: Bun.escapeHTML(name), pikachu: "Pikachu", pi: "Pi", opencode: "OpenCode", fx: "fx", codex: "Codex", claude: "Claude Code" }))
  const attempts = csv.trim().split("\n").slice(1).map(line => {
    const [pass, task, id, solved, seconds, usd, duration] = line.split(",")
    if (!agents.has(id) || !/^[1-3]$/.test(pass) || !/^[01]$/.test(solved) || !(+seconds > 0 && +usd > 0)
        || !["measured", "lower-bound", "watchdog"].includes(duration)) throw Error("Invalid coding task result")
    return { group: pass + "/" + task, id, solved: +solved, time: +seconds, cost: +usd, measured: duration === "measured" }
  })
  const groups = new Set(attempts.map(a => a.group))
  const cases = new Set(attempts.map(a => a.group.split("/")[1]))
  const pairs = new Set(attempts.map(a => a.group + "/" + a.id))
  if (cases.size !== 26 || !cases.has("raman-fitting") || groups.size !== 78 ||
      attempts.length !== groups.size * agents.size || pairs.size !== attempts.length ||
      attempts.some(a => !a.measured && (a.solved || !a.group.endsWith("/raman-fitting")))) throw Error("Unpaired coding task results")

  const limits = [15, 30, 60, 120, Infinity]
  function summarize(complete: boolean) {
    return Array.from(agents, ([id, label]) => {
      const rows = attempts.filter(a => a.id === id && !(complete && a.group.endsWith("/raman-fitting"))).sort((a, b) => a.time - b.time)
      const counts = limits.map(limit => rows.filter(a => a.solved && a.time <= limit).length)
      const solves = counts.at(-1)!
      const cost = rows.reduce((sum, a) => sum + a.cost, 0) / solves
      const mid = rows.length / 2
      const time = (rows[Math.ceil(mid) - 1].time + rows[Math.floor(mid)].time) / 2
      const rate = (solves * 100 / rows.length).toFixed(1) + "%"
      return { id, label, time, cost, score: solves + "/" + rows.length, rate, counts, solves, total: rows.length }
    })
  }

  const all = summarize(false)
  function table(rows: typeof all) {
    return `<table aria-label="Task results"><thead><tr><th scope="col">agent</th><th scope="col">solved</th><th scope="col">median</th><th scope="col">USD/solve</th></tr></thead>
      <tbody>${rows.map(a => `<tr><th scope="row">${a.label}</th><td>${a.score}</td><td>${a.time.toFixed(2)} s</td><td>$${a.cost.toFixed(6)}</td></tr>`).join("")}</tbody></table>`
  }

  function icon(id: string) {
    if (id === "self") return '<svg viewBox="-341 -1776 1792 1792" fill="currentColor" aria-hidden="true"><use href="#zero"/></svg>'
    if (id === "pikachu") return '<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 0h6L9 6h5L4 16l2-7H2z"/></svg>'
    return `<img src="./agents/${id === "claude" ? "claudecode" : id}.svg" loading="lazy" width="18" height="18" alt="">`
  }

  const complete = summarize(true)
  const first = all[0]
  const sample = (a: typeof first) => [a.time, a.cost, a.total, ...a.counts].join(",")
  return {
    chart: `<div class="task-stats" aria-live="polite" aria-atomic="true">
        <div class="task-agent"><label class="bs-stamp"><b>${first.label}</b><select aria-label="Select agent">
          ${all.map(a => `<option>${a.label}</option>`).join("")}
        </select></label><span>${first.score} solved</span></div>
        <div><span>success rate</span><strong>${first.rate}</strong></div>
        <div><span>median time</span><strong>${first.time.toFixed(2)} s</strong></div>
        <div><span>cost / solve</span><strong class="active">$${first.cost.toFixed(6)}</strong></div>
      </div>
      <div class="kicker">
        <span id="ylabel">USD per solve</span>
        <div id="limits" role="group" aria-label="Time limit" hidden>
          ${limits.map(t => `<button type="button" aria-pressed="${t === 30}">${t === Infinity ? "All" : t + "s"}</button>`).join("")}
        </div>
        <span id="key">Pareto frontier</span>
      </div>
      <div id="field" role="group" aria-label="Select an agent for exact results">
        <div id="grid" aria-hidden="true"></div>
        <svg class="frontier" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2"/></svg>
        <div id="wash"></div>
        <svg class="ink-drops" viewBox="0 0 200 18" preserveAspectRatio="none" shape-rendering="crispEdges" aria-hidden="true">
            <path fill="#921022" d="M2 0h30v1h-9v1h-3v4h-2V3h-2V2h-5v1H8V1H2zM69 0h45v1H98v1h-7v2h-2v6h-1v3h1v2h-3v-2h1V5h-1V3h-2V2h-4V1H69zM95 1h3v4h-2V3h-1zM155 0h33v1h-6v1h-8v1h-2v5h-2V2h-6V1h-9z"/>
            <path fill="#dc1f3a" d="M13 0h8v1h-2v3h-1V1h-5zM81 0h12v1h-4v2h-1v6h-1V2h-2V1h-4zM86 13h2v2h-2zM169 0h5v1h-3v5h-1V1h-1zM18 8h2v2h-2zM170 11h2v2h-2z"/>
            <path fill="#ff897e" d="M86 13h1v1h-1zM18 8h1v1h-1zM170 11h1v1h-1z"/>
          </svg>
        ${all.map((a, i) => `<div class="point" data-all="${sample(a)}" data-complete="${sample(complete[i])}" hidden>
          <span class="leader"></span><button type="button" class="dot" tabindex="-1" aria-hidden="true"></button>
          <button type="button" class="tag" aria-pressed="${i === 0}">${icon(a.id)}${a.label}</button></div>`).join("")}
      </div>
      <div class="caption"><span>↙ lower is better</span><span>median time · log →</span></div>
      <details class="bench-results task-results"><summary>all measurements</summary>${table(all)}${table(complete).replace("<table ", "<table hidden ")}</details>`,
    table: `<div class="bench-results">${table(all)}</div>`,
  }
}
