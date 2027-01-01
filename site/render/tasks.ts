// The two batches used the same five binaries. Keep every attempt, including failures.
export function taskCharts(name: string, csv: string) {
  const agents = new Map(Object.entries({ self: Bun.escapeHTML(name), pikachu: "Pikachu", pi: "Pi", opencode: "OpenCode", fx: "fx" }))
  const attempts = csv.trim().split("\n").slice(1).map(line => {
    const [pass, task, id, solved, seconds, usd, duration] = line.split(",")
    if (!agents.has(id) || !/^[1-6]$/.test(pass) || !/^[01]$/.test(solved) || !(+seconds > 0 && +usd > 0)
        || !["measured", "lower-bound"].includes(duration)) throw Error("Invalid coding task result")
    return { group: pass + "/" + task, id, solved: +solved, time: +seconds, cost: +usd, measured: duration === "measured" }
  })
  const groups = new Set(attempts.map(a => a.group))
  const limited = new Set(attempts.filter(a => !a.measured).map(a => a.group))
  if (groups.size !== 156 || limited.size !== 6 || attempts.length !== 780 ||
      Array.from(limited).some(group => !group.endsWith("/raman-fitting")) ||
      new Set(attempts.map(a => a.group + "/" + a.id)).size !== attempts.length) throw Error("Unpaired coding task results")

  function summarize(complete: boolean) {
    return Array.from(agents, ([id, label]) => {
      const rows = attempts.filter(a => a.id === id && !(complete && limited.has(a.group))).sort((a, b) => a.time - b.time)
      const solves = rows.reduce((sum, a) => sum + a.solved, 0)
      const cost = rows.reduce((sum, a) => sum + a.cost, 0) / solves
      const mid = rows.length / 2
      const time = (rows[mid - 1].time + rows[mid].time) / 2
      return { id, label, time, cost, score: solves + "/" + rows.length }
    })
  }

  const all = summarize(false)
  function table(rows: typeof all) {
    return `<table aria-label="Task results"><thead><tr><th scope="col">agent</th><th scope="col">solved</th><th scope="col">median</th><th scope="col">USD/solve</th></tr></thead>
      <tbody>${rows.map(a => `<tr><th scope="row">${a.label}</th><td>${a.score}</td><td>${a.time.toFixed(2)} s</td><td>$${a.cost.toFixed(6)}</td></tr>`).join("")}</tbody></table>`
  }

  function plot(rows: typeof all, complete: boolean) {
    const x = (seconds: number) => ((seconds - 15) / 13 * 100).toFixed(3)
    const y = (usd: number) => ((.006 - usd) / .005 * 100).toFixed(3)
    const frontier = rows.filter(a => !rows.some(b => b.time <= a.time && b.cost <= a.cost && (b.time < a.time || b.cost < a.cost)))
      .sort((a, b) => a.time - b.time)
    const path = frontier.map((a, i) => (i ? "H" + x(a.time) : "M" + x(a.time) + " 0") + "V" + y(a.cost)).join("") + "H100"
    const points = rows.map(a => {
      const stats = `${a.score} solved, ${a.time.toFixed(2)} s median, $${a.cost.toFixed(6)} per solve`
      return `<button type="button" class="task-point ${a.id}" style="left:${x(a.time)}%;top:${y(a.cost)}%" aria-label="${a.label}, ${stats}" aria-pressed="${a.id === 'self'}"
            data-time="${a.time.toFixed(2)} s" data-cost="$${a.cost.toFixed(6)}" data-score="${a.score}"><span>${a.label}</span></button>`
    }).join("")
    const first = rows[0]
    return `<div class="task-sample" ${complete ? "hidden" : ""}>
      <div class="task-stats" aria-live="polite">
        <b class="bs-stamp">${first.label}</b>
        <span>solved<strong>${first.score}</strong></span>
        <span>median<strong>${first.time.toFixed(2)} s</strong></span>
        <span>per solve<strong>$${first.cost.toFixed(6)}</strong></span>
      </div>
      <div class="task-axis"><span>cost per solve (USD)</span><span>Pareto frontier</span></div>
      <div class="task-plot" role="group" aria-label="Median time and cost per solve. Select an agent for exact results.">
        ${[16,18,20,22,24,26,28].map(t => `<i class="time-grid" style="left:${x(t)}%"><span>${t}s</span></i>`).join("")}
        ${[.002,.003,.004,.005,.006].map(p => `<i class="cost-grid" style="top:${y(p)}%"><span>$${p.toFixed(3)}</span></i>`).join("")}
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <path d="${path}V0Z" fill="url(#zone${+complete})"/>
          <defs><pattern id="zone${+complete}" width="1.2" height="3" patternUnits="userSpaceOnUse"><path d="M0 3L1.2 0" stroke="currentColor" stroke-opacity=".17" vector-effect="non-scaling-stroke"/></pattern></defs>
          <path d="${path}" stroke="currentColor" stroke-dasharray="5 4" stroke-width="1.5" vector-effect="non-scaling-stroke" fill="none"/>
        </svg>${points}
      </div>
      <div class="task-caption"><span>↙ lower is better</span><span>median time</span></div>
      <details class="bench-results"><summary>all measurements</summary>${table(rows)}</details>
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
