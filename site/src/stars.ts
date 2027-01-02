export async function fetchStars(name: string) {
  const res = await fetch(`https://api.github.com/repos/galfrevn/${name}`, {
    signal: AbortSignal.timeout(3000), cache: "no-cache", referrerPolicy: "no-referrer",
  })
  if (!res.ok) return
  const count = (await res.json()).stargazers_count
  if (Number.isSafeInteger(count) && count >= 0) return count as number
}

export function watchStars() {
  const link = document.querySelector<HTMLAnchorElement>(".masthead .repo-link")
  const badge = link?.querySelector(".repo-stars")
  if (!link || !badge) return
  const name = link.pathname.split("/").at(-1)!
  const key = "stars:" + name
  const interval = 300_000
  let due = 0, timer = 0, pending = false
  const show = (count: number) => {
    badge.textContent = String(count)
    link.ariaLabel = `Star on GitHub, ${count} ${count === 1 ? "star" : "stars"}`
  }
  try {
    const cached = JSON.parse(sessionStorage.getItem(key) ?? "null")
    if (Number.isSafeInteger(cached?.count) && cached.count >= 0 && cached.until > Date.now()) {
      show(cached.count)
      due = cached.until
    }
  } catch {}
  const refresh = async () => {
    clearTimeout(timer)
    if (document.hidden || pending) return
    if (Date.now() < due) {
      timer = window.setTimeout(refresh, due - Date.now())
      return
    }
    pending = true
    due = Date.now() + interval
    const count = await fetchStars(name).catch(() => undefined)
    pending = false
    timer = window.setTimeout(refresh, Math.max(0, due - Date.now()))
    if (count === undefined) return
    show(count)
    try { sessionStorage.setItem(key, JSON.stringify({ count, until: due })) } catch {}
  }
  link.addEventListener("click", () => { due = 0 })
  document.addEventListener("visibilitychange", refresh)
  window.addEventListener("focus", refresh)
  void refresh()
}
