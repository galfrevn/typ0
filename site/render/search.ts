import type { render } from "./index"
import { guides } from "./guides"
import { markdown } from "./markdown"

const mdPath = (path: string) => path.slice(0, -1) + ".md"

// Editorial dates survive shallow checkouts and rebuilds without content changes.
function lastModified(path: string) {
  switch (path) {
    case "/":
    case "/benchmarks/": return "2027-01-02"
    case "/github-actions/": return "2027-01-01"
    case "/play/": return "2026-12-27"
    default: return "2026-12-31"
  }
}

function jsonLD(data: object) {
  const text = JSON.stringify({ "@context": "https://schema.org", ...data }).replaceAll("<", "\\u003c")
  return `<script type="application/ld+json">${text}</script>`
}

export async function search(out: string, pages: Awaited<ReturnType<typeof render>>, name: string, version: string, css: string, preview: (html: string) => string) {
  const { site, header, report } = pages
  const docsHeader = header.replace(/ aria-label="Star on GitHub, [^"]+"/, "")
  const repo = `https://github.com/galfrevn/${name}`
  const docs = await guides(name, version, site, repo)
  docs.push({ ...report, group: "Compare", path: "/benchmarks/", label: "Benchmarks" })
  const root = site + "/"
  const software = root + "#software"
  const source = root + "#source-code"
  const author = { "@id": root + "#author" }
  const license = repo + "/blob/HEAD/LICENSE"
  const home = jsonLD({ "@graph": [
    { "@type": "Person", ...author, name: "galfrevn", url: "https://github.com/galfrevn" },
    { "@type": "WebSite", name, url: root, inLanguage: "en", about: { "@id": software }, author },
    { "@type": "SoftwareApplication", "@id": software, name, url: root, softwareVersion: version,
      description: "Open-source AI coding agent for the terminal with local and hosted models.",
      applicationCategory: "DeveloperApplication", operatingSystem: ["macOS", "Linux"], license,
      author, sameAs: [repo], downloadUrl: repo + "/releases",
      offers: { "@type": "Offer", price: 0, priceCurrency: "USD", url: site + "/docs/installation/" },
      isAccessibleForFree: true, softwareHelp: { "@type": "WebPage", url: site + "/docs/" } },
    { "@type": "SoftwareSourceCode", "@id": source, name, url: repo, codeRepository: repo,
      programmingLanguage: ["Blood", "C"], license, author, targetProduct: { "@id": software } },
  ] })
  const verification = [
    ["google-site-verification", process.env.GOOGLE_SITE_VERIFICATION],
    ["msvalidate.01", process.env.BING_SITE_VERIFICATION],
  ].map(([key, value]) => value ? `<meta name="${key}" content="${Bun.escapeHTML(value)}">` : "").join("\n")

  const full: string[] = []
  const index: { href: string, label: string, heading: string, text: string }[] = []
  for (const [i, guide] of docs.entries()) {
    const { path, label, title, summary, body, group } = guide
    const url = site + path
    const comparison = path.startsWith("/compare/")
    const pageTitle = comparison ? title + " | Terminal coding agents" : path === "/benchmarks/" ? title : title + " | " + name
    const nav = docs.map((d, j) => {
      const heading = d.group !== docs[j - 1]?.group ? `<h2>${d.group}</h2>` : ""
      const icon = d.path.startsWith("/compare/") ? `<img alt="" src="/agents/${d.path.split("/")[2].replace("-", "")}.svg">` : ""
      return `${heading}<a href="${d.path}"${d === guide ? ' aria-current="page"' : ""}>${icon}${d.label}</a>`
    }).join("\n")
    const sections: {id: string, text: string}[] = []
    const article = body.replace(/<h2(?: id="([^"]+)")?>([^<]+)<\/h2>/g, (_, existing, text) => {
      const id = existing ?? text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/-$/, "")
      sections.push({id, text})
      return `<h2 id="${id}"><a href="#${id}">${text}</a></h2>`
    })
    const content = summary + "\n\n" + markdown(body, url)
    const document = `# ${title}\n\n[Documentation](${url})\n\n${content}\n`
    await Bun.write(out + mdPath(path), document)
    full.push(document)
    const parts = content.split(/^## .*\n/gm)
    if (parts.length !== sections.length + 1) throw Error("Invalid sections in " + path)
    parts.forEach((part, j) => {
      const section = sections[j - 1]
      const text = part.replace(/\[([^\]]+)\]\(https?:\/\/[^)]+\)/g, "$1")
        .replace(/^~~~\w*|^\| ---.*$/gm, "").replace(/[`|*]/g, "").replace(/\s+/g, " ").trim()
      index.push({ href: section ? path + "#" + section.id : path, label, heading: section?.text ?? title, text })
    })
    const prev = docs[i - 1], next = docs[i + 1]
    const crumbs = [[name, root]]
    if (path !== "/docs/") crumbs.push(["Docs", site + "/docs/"])
    crumbs.push([label, url])
    const schema = jsonLD({ "@type": "WebPage", url, name: title, description: summary, inLanguage: "en",
      dateModified: lastModified(path), about: { "@id": software }, breadcrumb: { "@type": "BreadcrumbList",
        itemListElement: crumbs.map(([name, item], i) => ({ "@type": "ListItem", position: i + 1, name, item })) } })
    await Bun.write(out + path + "index.html", preview(`<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${pageTitle}</title><meta name="description" content="${summary}">
<link rel="canonical" href="${url}"><link rel="icon" href="/favicon.svg">
<link rel="alternate" type="text/markdown" href="${site}${mdPath(path)}">
<meta property="og:type" content="article"><meta property="og:url" content="${url}">
<meta property="og:title" content="${pageTitle}"><meta property="og:description" content="${summary}">
<link rel="stylesheet" href="/${css}"><link rel="stylesheet" href="/guides.css">
${schema}
<script type="module" src="/Guides.js"></script>
</head><body>
<div class="blood-sheet bs-full rd-page guide">
${docsHeader}
<main class="manual">
<nav class="chapters" aria-label="Documentation">
<button class="doc-search" type="button" aria-haspopup="dialog" aria-keyshortcuts="Meta+K Control+K" hidden>
<svg aria-hidden="true" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="8" cy="8" r="5.8"/><path d="m12 12 5.5 5.5"/></svg>
Search <kbd>⌘ K</kbd></button>
<details><summary>Documentation</summary>
<div class="chapters-list">${nav}</div></details>
</nav>
<article tabindex="-1">
<div class="intro">
<div class="crumbs"><a href="/docs/">Docs</a><span>/</span>${group}</div>
<h1>${comparison ? title : path === "/faq/" ? "Frequently asked questions" : label}</h1>
${path === "/docs/" ? '<img class="machine" src="/orbit-idle.webp" alt="" width="560" height="304">' : ""}
<p>${summary}</p>
</div>
${article}
<a class="markdown" href="${mdPath(path)}">View Markdown ↗</a>
<footer>
${prev ? `<a rel="prev" href="${prev.path}"><span>← Previous</span>${prev.label}</a>` : ""}
${next ? `<a rel="next" href="${next.path}"><span>Next →</span>${next.label}</a>` : ""}
</footer>
</article>
<aside class="outline">
<nav aria-label="On this page"><h2>On this page</h2>${sections.map(s => `<a href="#${s.id}">${s.text}</a>`).join("\n")}</nav>
<a href="${repo}/releases">v${version} ↗</a>
</aside>
</main>
<dialog class="finder" aria-label="Search documentation">
<div class="query"><input type="search" aria-label="Search docs" placeholder="Search docs and commands…" autocomplete="off" autofocus>
<button type="button" aria-label="Close search">Esc</button></div>
<div role="status"></div>
<nav aria-label="Search results"></nav>
</dialog>
</div>
</body></html>\n`))
  }

  const paths = ["/", ...docs.map(d => d.path), "/play/"]
  await Bun.write(out + "/docs-index.json", JSON.stringify(index))
  await Bun.write(out + "/llms-full.txt", full.join("\n---\n\n"))
  await Bun.write(out + "/robots.txt", `User-agent: *\nAllow: /\nSitemap: ${site}/sitemap.xml\n`)
  await Bun.write(out + "/sitemap.xml", `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${paths.map(path => `  <url><loc>${site}${path}</loc><lastmod>${lastModified(path)}</lastmod></url>`).join("\n")}
</urlset>
`)
  await Bun.write(out + "/llms.txt", `# ${name}

> Open-source AI coding agent for the terminal. Use local or hosted models to explore code, edit files, run checks and review diffs.

## Documentation

- [Complete documentation](${site}/llms-full.txt)
${docs.map(d => `- [${d.title}](${site}${mdPath(d.path)}): ${d.summary}`).join("\n")}

## Reference

- [Installation](${site}/install.md)
- [Source code](${repo})
- [Command guide](${repo}/blob/HEAD/GUIDE.md)
- [Releases](${repo}/releases)
`)
  return home + "\n" + verification
}
