// Only the elements emitted by the guide templates and the benchmark report.
export function markdown(body: string, url: string) {
  const entities: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', "#x27": "'", "#39": "'" }
  const text = body.trim().replace(/<fieldset class="example [^>]*>[\s\S]*?<\/fieldset>\s*/g, "")
    .replace(/\n +(?=<)/g, "\n")
    .replace(/<\/?span[^>]*>/g, "")
    .replace(/<pre class="(\w+)"><code>([\s\S]*?)<\/code><\/pre>/g, (_, lang, code) =>
      "~~~" + (lang === "shell" ? "sh" : lang === "prompt" ? "text" : lang) + "\n" + code + "\n~~~\n")
    .replace(/<code>(.*?)<\/code>/g, (_, code) => "`" + code + "`")
    .replace(/<\/?strong>/g, "**")
    .replace(/<a href="([^"]+)">([^<]+)<\/a>/g, (_, href, label) => "[" + label + "](" + new URL(href, url).href + ")")
    .replace(/<table[^>]*>([\s\S]*?)<\/table>/g, (_, table: string) => {
      const rows = Array.from(table.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/g), row =>
        Array.from(row[1].matchAll(/<t[dh]\b[^>]*>([\s\S]*?)<\/t[dh]>/g), cell => cell[1].trim().replace(/\s*\n\s*/g, " ").replaceAll("|", "\\|")))
      if (rows.length < 2 || rows.some(row => !row.length || row.length !== rows[0].length)) throw Error("Invalid table in " + url)
      rows.splice(1, 0, rows[0].map(() => "---"))
      return rows.map(row => "| " + row.join(" | ") + " |").join("\n") + "\n"
    })
    .replace(/<\/?div[^>]*>/g, "")
    .replace(/<nav[^>]*>([\s\S]*?)<\/nav>/g, (_, links: string) => links.trim().split(/\n\s*/).map(link => "- " + link).join("\n"))
    .replace(/<h2[^>]*>([^<]+)<\/h2>\s*/g, "## $1\n\n")
    .replace(/<p>/g, "").replace(/<\/p>/g, "\n").trim()
  if (text.includes("<")) throw Error("Unhandled markup in " + url)
  return text.replace(/&(\w+|#\w+);/g, (entity, key) => entities[key] ?? entity)
}
