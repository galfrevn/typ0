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

  const defaultLimit = 30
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

  function deadlines(rows: typeof all) {
    return `<div class="solves-view" hidden>
      <div class="solve-head">
        <span>Solved within</span>
        <div role="group" aria-label="Time limit">${limits.map(limit =>
          `<button type="button" aria-pressed="${limit === defaultLimit}">${limit === Infinity ? 'All' : limit + 's'}</button>`
        ).join("")}</div>
      </div>
      <div class="solve-list" aria-live="polite" aria-atomic="true">${rows.map(a => {
        const count = a.counts[limits.indexOf(defaultLimit)]
        return `<div class="solve-row" data-counts="${a.counts.join(',')}" data-total="${a.total}">
          <span class="bs-lbl">${icon(a.id)}${a.label}</span>
          <span aria-hidden="true" class="solve-cells" style="--columns:${a.total / 3};--solves:${a.solves};--count:${count}"></span>
          <span class="solve-count">${count}/${a.total}</span><strong>${(count * 100 / a.total).toFixed(1)}%</strong>
        </div>`
      }).join("")}</div>
      <div class="solve-key"><span>in time</span><span>solved later</span><span>failed</span></div>
    </div>`
  }

  function plot(rows: typeof all, complete: boolean) {
    const x = (seconds: number) => (Math.log(seconds / 10) / Math.log(6) * 100).toFixed(3)
    const y = (usd: number) => ((.007 - usd) / .007 * 100).toFixed(3)
    const frontier = rows.filter(a => !rows.some(b => b.time <= a.time && b.cost <= a.cost && (b.time < a.time || b.cost < a.cost)))
      .sort((a, b) => a.time - b.time)
    const path = frontier.map((a, i) => (i ? "H" + x(a.time) : "M" + x(a.time) + " 0") + "V" + y(a.cost)).join("") + "H100"
    const points = rows.map(a => {
      const stats = `${a.score} solved, ${a.time.toFixed(2)} s median, $${a.cost.toFixed(6)} per solve`
      return `<button type="button" class="task-point ${a.id}" style="left:${x(a.time)}%;top:${y(a.cost)}%" aria-label="${a.label}, ${stats}" aria-pressed="${a.id === 'self'}"
            data-time="${a.time.toFixed(2)} s" data-cost="$${a.cost.toFixed(6)}" data-rate="${a.rate}" data-score="${a.score}"><span>${icon(a.id)}${a.label}</span></button>`
    }).join("")
    const first = rows[0]
    return `<div class="task-sample" ${complete ? "hidden" : ""}>
      <div class="pareto-view">
        <div class="task-stats" aria-live="polite" aria-atomic="true">
          <div class="task-agent"><label class="bs-stamp"><b>${first.label}</b><select aria-label="Select agent">
            ${rows.map(a => `<option>${a.label}</option>`).join("")}
          </select></label><span><em>${first.score}</em> solved</span></div>
          <div><span>success rate</span><strong>${first.rate}</strong></div>
          <div><span>median time</span><strong>${first.time.toFixed(2)} s</strong></div>
          <div><span>cost / solve</span><strong>$${first.cost.toFixed(6)}</strong></div>
        </div>
        <div class="task-axis"><span>USD per solve</span><span>Pareto frontier</span></div>
        <div class="task-plot" role="group" aria-label="Median time and cost per solve. Select an agent for exact results.">
          ${[10,12,15,20,25,30,40,50,60].map(t => `<i class="time-grid" style="left:${x(t)}%"><span>${t}s</span></i>`).join("")}
          ${[.001,.002,.003,.004,.005,.006,.007].map(p => `<i class="cost-grid" style="top:${y(p)}%"><span>$${p.toFixed(3)}</span></i>`).join("")}
          <svg class="task-ink" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            <path d="${path}V0Z" fill="currentColor"/>
          </svg>
          <svg class="frontier" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            <path d="${path}" stroke="currentColor" stroke-width="1.5" vector-effect="non-scaling-stroke" fill="none"/>
          </svg>
          <svg class="ink-drops" style="top:${y(frontier.at(-1)!.cost)}%" viewBox="0 0 200 18" preserveAspectRatio="none" shape-rendering="crispEdges" aria-hidden="true">
            <path fill="#921022" d="M2 0h30v1h-9v1h-3v4h-2V3h-2V2h-5v1H8V1H2zM69 0h45v1H98v1h-7v2h-2v6h-1v3h1v2h-3v-2h1V5h-1V3h-2V2h-4V1H69zM95 1h3v4h-2V3h-1zM155 0h33v1h-6v1h-8v1h-2v5h-2V2h-6V1h-9z"/>
            <path fill="#dc1f3a" d="M13 0h8v1h-2v3h-1V1h-5zM81 0h12v1h-4v2h-1v6h-1V2h-2V1h-4zM86 13h2v2h-2zM169 0h5v1h-3v5h-1V1h-1zM18 8h2v2h-2zM170 11h2v2h-2z"/>
            <path fill="#ff897e" d="M86 13h1v1h-1zM18 8h1v1h-1zM170 11h1v1h-1z"/>
          </svg>${points}
        </div>
        <div class="task-caption"><span>↙ lower is better</span><span>median time (log) →</span></div>
        <details class="bench-results"><summary>all measurements</summary>${table(rows)}</details>
      </div>
      ${deadlines(rows)}
    </div>`
  }

  return {
    chart: `<div class="task-metrics">
      ${plot(all, false)}${plot(summarize(true), true)}
      <div class="bs-foot"><label><input type="checkbox"> exclude spectrum fitting</label><a class="bs-foot-detail" href="./tasks.csv">raw data ↗</a></div>
    </div>`,
    table: `<div class="bench-results">${table(all)}</div>`,
  }
}
