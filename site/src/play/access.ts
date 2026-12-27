type Access = { provider: "openrouter" | "vercel"; key: string; model: string }
let session: Access | undefined
const defaults = {
  vercel: "deepseek/deepseek-v4.1-flash-1214-ultrafast",
  openrouter: "openai/gpt-4.1-mini",
}
export function currentModel() {
  return session?.model ?? defaults.vercel
}

const el = <T extends HTMLElement = HTMLButtonElement>(id: string) => document.getElementById(id) as T
export function getAccess(): Access {
  if (!session) throw Error("Sign in to send your request to the agent.")
  return session
}

export function openAccess() {
  const dialog = el<HTMLDialogElement>("access")
  if (!dialog.open) {
    dialog.showModal()
    if (session) dialog.dispatchEvent(new Event("models"))
  }
}

const base64url = (data: Uint8Array) =>
  btoa(String.fromCharCode(...data))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replaceAll("=", "")
const random = () => base64url(crypto.getRandomValues(new Uint8Array(32)))

export function setupAccess() {
  const dialog = el<HTMLDialogElement>("access")
  const connect = el("connect"),
    oauth = el("oauth"),
    status = el("access-status")
  const model = el<HTMLInputElement>("ai-model"),
    secret = el<HTMLInputElement>("ai-key"),
    code = el<HTMLInputElement>("ai-code")
  const reopen = el<HTMLAnchorElement>("reopen")
  let attempt: { verifier: string; state: string; popup: Window | null } | undefined
  let request: AbortController | undefined
  let timeout = 0
  let keyProvider: Access["provider"] | undefined

  function clearAttempt() {
    clearTimeout(timeout)
    attempt = undefined
    reopen.removeAttribute("href")
    secret.value = code.value = ""
    request?.abort()
    request = undefined
  }
  function sync(message = "") {
    const provider = session?.provider === "openrouter" ? "OpenRouter" : "Vercel"
    connect.textContent = session ? provider + " ▾" : "Sign in"
    connect.title = session ? session.model : "Connect your AI provider"
    el("access-title").textContent = session
      ? "/model · " + provider
      : keyProvider === "vercel"
        ? "/login · Vercel AI Gateway"
        : attempt || keyProvider
          ? "/login · OpenRouter"
          : "/login · Choose a provider"
    el("access-options").hidden = !!session || !!attempt
    el("access-account").hidden = !session
    el<HTMLAnchorElement>("manage-key").href =
      session?.provider === "openrouter" ? "https://openrouter.ai/keys" : "https://vercel.com/ai-gateway"
    el("access-pending").hidden = !attempt
    oauth.disabled = !isSecureContext || !!request
    el("check-key").disabled = el("exchange").disabled = secret.disabled = code.disabled = !isSecureContext || !!request
    model.disabled = !!attempt || !!request
    status.textContent = !isSecureContext ? "Open the game over HTTPS or on localhost to sign in." : message
  }
  function finish(next?: Access) {
    if (!next) catalog = []
    session = next
    clearAttempt()
    sync()
    dialog.close()
    if (!next) window.dispatchEvent(new Event("accesslogout"))
    window.dispatchEvent(new Event("accesschange"))
  }
  const models = el("models")
  let catalog: string[] = []
  let selected = 0
  function choose(id: string) {
    if (!session) return
    if (session.model === id) dialog.close()
    else finish({ ...session, model: id })
  }
  function highlight(index: number) {
    const rows = models.querySelectorAll("button")
    if (!rows.length) return
    selected = (index + rows.length) % rows.length
    rows.forEach((row, i) => row.classList.toggle("selected", i === selected))
    rows[selected].scrollIntoView({ block: "nearest" })
  }
  function list() {
    if (!session) return
    const filter = model.value.trim()
    const ids = [...new Set([session.model, ...catalog])].filter((id) =>
      id.toLowerCase().includes(filter.toLowerCase()),
    )
    const match = ids.indexOf(filter)
    const custom = /^[\w.-]+\/[\w.:~-]+$/.test(filter) && match < 0
    if (custom) ids.push(filter)
    models.replaceChildren()
    for (const id of ids) {
      const b = document.createElement("button")
      b.textContent = (id === session.model ? "✓ " : custom && id === filter ? "Use ID · " : "") + id
      b.setAttribute("aria-current", String(id === session.model))
      b.onclick = () => choose(id)
      models.append(b)
    }
    if (!ids.length) models.textContent = "No match. Enter a full provider/model ID."
    highlight(Math.max(0, match))
  }
  dialog.addEventListener("models", async () => {
    if (!session) return
    model.value = ""
    model.focus()
    list()
    if (catalog.length) return
    const controller = (request = new AbortController())
    const base = session.provider === "openrouter" ? "https://openrouter.ai/api/v1" : "https://ai-gateway.vercel.sh/v1"
    try {
      const response = await fetch(base + "/models", {
        headers: { Authorization: "Bearer " + session.key },
        credentials: "omit",
        redirect: "error",
        referrerPolicy: "no-referrer",
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]),
      })
      if (!response.ok) throw Error()
      const { data } = await response.json()
      if (controller !== request) return
      if (Array.isArray(data)) {
        catalog = data
          .filter(
            (m) =>
              typeof m?.id === "string" &&
              m.id.length <= 140 &&
              (!Array.isArray(m.supported_parameters) || m.supported_parameters.includes("tools")) &&
              m.capabilities?.function_calling !== false &&
              (!m.type || m.type === "language"),
          )
          .map((m) => m.id)
          .sort()
      }
      if (!catalog.length) throw Error()
      list()
    } catch {
      if (controller === request) status.textContent = "Catalog unavailable. Enter a model ID to switch."
    } finally {
      if (controller === request) request = undefined
    }
  })
  model.oninput = list
  model.onkeydown = (e) => {
    if (e.isComposing) return
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault()
      highlight(selected + (e.key === "ArrowDown" ? 1 : -1))
    } else if (e.key === "Enter") {
      e.preventDefault()
      models.querySelectorAll("button")[selected]?.click()
    }
  }
  function cancel(message = "") {
    clearAttempt()
    sync(message)
  }

  // Keep the verifier in the agent frame, even when the popup loses its opener.
  oauth.onclick = async () => {
    let popup: Window | null = null
    try {
      popup = window.open("about:blank", "_blank", "popup,width=540,height=760")
    } catch {
      // A sandboxed player can block popups. The link and manual exchange still work.
    }
    const current = (attempt = {
      verifier: random(),
      state: random(),
      popup,
    })
    sync()
    try {
      const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(current.verifier))
      if (attempt !== current) return
      const params = new URLSearchParams({
        callback_url: location.origin + "/play/auth/",
        state: current.state,
        code_challenge: base64url(new Uint8Array(hash)),
        code_challenge_method: "S256",
        key_label: document.title,
        limit: "1",
        expiration: "1-hour",
      })
      reopen.href = "https://openrouter.ai/auth?" + params
      try {
        current.popup?.location.replace(reopen.href)
      } catch {
        current.popup = null
      }
      if (!current.popup) sync("Your browser blocked the pop-up. Open the OpenRouter link in a new tab.")
      timeout = window.setTimeout(() => cancel("The sign-in link expired. Sign in again."), 600000)
    } catch {
      if (attempt === current) {
        current.popup?.close()
        cancel("Couldn’t start sign-in. Allow pop-ups and try again.")
      }
    }
  }

  async function verify(provider: Access["provider"], value: string, verifier?: string) {
    if (request || !isSecureContext) return
    const current = (request = new AbortController())
    sync("Verifying…")
    const signal = AbortSignal.any([current.signal, AbortSignal.timeout(20000)])
    const options = { credentials: "omit", redirect: "error", referrerPolicy: "no-referrer", signal } as const
    try {
      const response = verifier
        ? await fetch("https://openrouter.ai/api/v1/auth/keys", {
            ...options,
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ code: value, code_verifier: verifier, code_challenge_method: "S256" }),
          })
        : await fetch(
            provider === "openrouter" ? "https://openrouter.ai/api/v1/key" : "https://ai-gateway.vercel.sh/v1/credits",
            {
              ...options,
              headers: { Authorization: "Bearer " + value },
            },
          )
      if (!response.ok) {
        if (current === request)
          cancel(
            response.status === 429
              ? "Too many attempts. Wait a moment and try again."
              : verifier
                ? "Couldn’t verify the code. Sign in again."
                : "Your provider rejected the key. Check that it’s valid and has the right permissions.",
          )
        return
      }
      const data = await response.json()
      if (current !== request) return
      const key = verifier ? data.key : value
      if (
        provider === "openrouter" &&
        (typeof key !== "string" || !key.startsWith("sk-or-") || (!verifier && !data.data))
      ) {
        cancel("OpenRouter didn’t return a valid key.")
      } else if (provider === "vercel" && !(Number(data.balance) > 0)) {
        cancel("Vercel AI Gateway shows no available credit.")
      } else finish({ provider, key, model: defaults[provider] })
    } catch {
      if (current === request) cancel("Couldn’t verify your account. Check your connection and try again.")
    }
  }
  function exchange(value: string) {
    if (!attempt || request) return
    if (!value || value.length > 2048 || /\s/.test(value) || /^(sk-|vck_)/.test(value)) {
      sync("Enter the authorization code from OpenRouter.")
      return
    }
    clearTimeout(timeout)
    void verify("openrouter", value, attempt.verifier)
  }
  window.addEventListener("message", (event) => {
    if (!attempt?.popup || event.origin !== location.origin || event.source !== attempt.popup) return
    const data = event.data
    if (data?.type !== "sonar-auth" || data.state !== attempt.state || typeof data.code !== "string") return
    attempt.popup.postMessage({ type: "sonar-received", state: attempt.state }, location.origin)
    exchange(data.code)
  })
  const providers = el("providers")
  const choices = [...providers.querySelectorAll("button")]
  function keyForm(provider?: Access["provider"]) {
    keyProvider = provider
    secret.value = ""
    providers.hidden = el("login-hint").hidden = !!provider
    el("with-key").hidden = !provider
    sync()
    if (provider) {
      secret.placeholder = provider === "vercel" ? "vck_…" : "sk-or-…"
      secret.focus()
    } else if (dialog.open && !session) choices[0].focus()
  }
  el("vercel-key").onclick = () => keyForm("vercel")
  el("router-key").onclick = () => keyForm("openrouter")
  el("back-login").onclick = () => {
    clearAttempt()
    keyForm()
  }
  providers.onkeydown = (event) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return
    event.preventDefault()
    const index = choices.indexOf(document.activeElement as HTMLButtonElement)
    const step = event.key === "ArrowDown" ? 1 : -1
    choices[(index + step + choices.length) % choices.length].focus()
  }
  dialog.addEventListener("cancel", (e) => {
    if (!keyProvider) return
    e.preventDefault()
    el("back-login").click()
  })
  connect.onclick = openAccess
  el("exchange").onclick = () => exchange(code.value.trim())
  el("check-key").onclick = () => {
    const key = secret.value.trim()
    if (!keyProvider) return
    if (keyProvider === "vercel" ? !/^vck_[\w.-]{10,}$/.test(key) : !/^sk-or-[\w.-]{10,}$/.test(key)) {
      sync(keyProvider === "vercel" ? "Enter a Vercel AI Gateway key." : "Enter an OpenRouter key.")
      return
    }
    secret.value = ""
    void verify(keyProvider, key)
  }

  el("logout").onclick = () => finish()
  el("close-access").onclick = () => dialog.close()
  el("cancel-access").onclick = () => cancel()
  dialog.onclick = (e) => {
    if (e.target !== dialog) return
    const r = dialog.getBoundingClientRect()
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dialog.close()
  }
  dialog.addEventListener("close", () => {
    clearAttempt()
    keyForm()
    for (const detail of dialog.querySelectorAll("details")) detail.open = false
    models.replaceChildren()
    model.value = ""
  })
  dialog.addEventListener("keydown", (event) => {
    event.stopPropagation()
    if (event.key === "Enter" && (event.target === code || event.target === secret)) {
      event.preventDefault()
      el(event.target === code ? "exchange" : "check-key").click()
    }
  })
  window.addEventListener("pagehide", () => {
    if (session) finish()
    else cancel()
  })
  sync()
}
