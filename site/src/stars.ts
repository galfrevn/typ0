export async function fetchStars(name: string) {
  const res = await fetch(`https://api.github.com/repos/galfrevn/${name}`, { signal: AbortSignal.timeout(3000) })
  if (!res.ok) return
  const count = (await res.json()).stargazers_count
  if (Number.isSafeInteger(count) && count >= 0) return count as number
}
