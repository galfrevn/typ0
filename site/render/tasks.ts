// Keep every attempt, including failures. Each task and pass must have all seven agents.
export function taskCharts(name: string, csv: string) {
  const agents = new Map(Object.entries({ self: Bun.escapeHTML(name), pikachu: "Pikachu", pi: "Pi", opencode: "OpenCode", fx: "fx", codex: "Codex", claude: "Claude Code" }))
  const attempts = csv.trim().split("\n").slice(1).map(line => {
    const [pass, task, id, solved, seconds, usd, duration] = line.split(",")
    if (!agents.has(id) || !/^[1-3]$/.test(pass) || !/^[01]$/.test(solved) || !(+seconds > 0 && +usd > 0)
        || !["measured", "lower-bound", "watchdog"].includes(duration)) throw Error("Invalid coding task result")
    return { group: pass + "/" + task, task, id, solved: +solved, time: +seconds, cost: +usd, measured: duration === "measured" }
  })
  const groups = new Set(attempts.map(a => a.group))
  const cases = new Set(attempts.map(a => a.task))
  const terminal = new Set(["constraints-scheduling", "fix-git", "multi-source-data-merger", "prove-plus-comm", "raman-fitting"])
  const pairs = new Set(attempts.map(a => a.group + "/" + a.id))
  if (cases.size !== 26 || [...terminal].some(task => !cases.has(task)) || groups.size !== 78 ||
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
      return { id, label, time, cost, score: solves + "/" + rows.length, counts, total: rows.length }
    })
  }

  const all = summarize(false)
  const self = all[0]
  function score(inTerminalBench: boolean) {
    const subset = attempts.filter(a => a.id === self.id && terminal.has(a.task) === inTerminalBench)
    return subset.filter(a => a.solved).length + "/" + subset.length
  }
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
  const sample = (a: typeof all[number]) => [a.time, a.cost, a.total, ...a.counts].join(",")
  const rows = all.map((a, i) => {
    const count = a.counts[1], rate = 100 * count / a.total
    return { count, html: `<div class="runner" data-all="${sample(a)}" data-complete="${sample(complete[i])}"${i ? "" : " data-self"}>
      <button type="button" aria-describedby="stats-${a.id}">
        <span class="agent-name">${icon(a.id)}${a.label}</span>
        <span class="track" aria-hidden="true"><span style="width:${rate}%"></span></span>
        <b>${count}/${a.total}</b><span class="relative">${rate.toFixed(1)}%</span>
      </button>
      <div class="breakdown" role="tooltip" id="stats-${a.id}"></div>
    </div>` }
  }).sort((a,b) => b.count - a.count)
  return {
    summary: `passed <strong>${self.score} attempts</strong>, including ${self.counts[1]} within 30 seconds. It passed ${score(false)} local attempts and ${score(true)} attempts on Terminal-Bench 2.1. Median time was ${self.time.toFixed(2)} s and cost per solve was $${self.cost.toFixed(6)}.`,
    chart: `<div class="bench-key">
        <div id="limits" role="group" aria-label="Time limit">
          <span>Time limit</span>
          ${limits.map(t => `<button type="button" aria-pressed="${t === 30}">${t === Infinity ? "All" : t + "s"}</button>`).join("")}
        </div>
        <span class="metric" hidden></span>
        <span class="legend">1 block = 1 attempt</span>
      </div>
      <div id="field" role="group" aria-label="Attempts solved within 30s" style="--blocks:${all[0].total}">
        ${rows.map(r => r.html).join("")}
      </div>
      <details class="bench-results task-results"><summary>all measurements</summary>${table(all)}${table(complete).replace("<table ", "<table hidden ")}</details>`,
    table: `<div class="bench-results">${table(all)}</div>`,
  }
}
