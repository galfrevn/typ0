function terminalColor(style: string, role: string) {
  const code = style.match(new RegExp("const " + role + ": [^\\n]*38;5;(\\d+)m"))?.[1]
  if (!code || +code < 16 || +code > 255) throw Error("Check terminal color " + role)
  const n = +code - 16
  const gray = 8 + (n - 216) * 10
  return n >= 216 ? [gray, gray, gray] : [36, 6, 1].map(divisor => {
    const level = Math.floor(n / divisor) % 6
    return level ? 55 + level * 40 : 0
  })
}

function cartDiff() {
  const source = `<b>type</b> <em>Item</em> = {
  sku: <em>string</em>
  price: <em>number</em>
  quantity: <em>number</em>
}

<b>const</b> FREE_SHIPPING = <u>5_000</u>
<b>const</b> SHIPPING_FEE = <u>499</u>

<b>export function</b> <i>checkout</i>(cart: <em>Item</em>[]) {
  <b>const</b> subtotal = cart.<i>reduce</i>(
    (sum, item) =&gt; sum + item.price * item.quantity,
    <u>0</u>
  )

  <small>// Prices are in cents. Ship free at $50.</small>
-  <b>const</b> free = subtotal &gt; FREE_SHIPPING
+  <b>const</b> free = subtotal &gt;= FREE_SHIPPING
  <b>const</b> shipping = free ? <u>0</u> : SHIPPING_FEE

  <b>return</b> {
    currency: <q>USD</q>,
    subtotal,
    shipping,
    total: subtotal + shipping,
  }
}`
  let number = 1
  return source.split("\n").map(line => {
    const tag = line.startsWith("-") ? "del" : line.startsWith("+") ? "ins" : "span"
    const n = tag === "del" ? number : number++
    return `<${tag} data-n="${n}">${tag === "span" ? line : line.slice(1)}</${tag}>`
  }).join("")
}

export function themePreview(names: string[], palette: string, style: string) {
  const data = palette.match(/const PALETTES: [^=]+ = (\[[\s\S]*?\n\])/)?.[1]
  if (!data) throw Error("Cannot read theme palettes")
  const bytes: number[] = JSON.parse(data.replace(/,\s*\]$/, "]"))
  if (bytes.length !== (names.length - 1) * 42) throw Error("Unexpected palette size")
  const roles = { BRIGHT: 1, SOFT: 4, KEYWORD: 5, STRING: 6, NUMBER: 7, FUNCTION: 8, TYPE: 9, GREEN: 11, RED: 12 }
  const styles = names.map((_, i) => {
    const offset = (i - 1) * 42
    const rgb = (role: number) => bytes.slice(offset + 3 * role, offset + 3 * role + 3)
    const properties = ["--ground:rgb(" + (i ? rgb(0) : [12, 12, 12]) + ")"]
    for (const [role, index] of Object.entries(roles)) {
      const color = i ? rgb(index) : terminalColor(style, role)
      properties.push("--" + role.toLowerCase() + ":rgb(" + color + ")")
    }
    return properties.join(";")
  })
  const options = names.map((name, i) => `<option value="${styles[i]}">${Bun.escapeHTML(name)}</option>`)
  return `<fieldset class="example palettes" disabled aria-label="Theme preview">
    <div class="switcher">
      <label>Theme <select>${options.join("")}</select></label>
      <button type="button" aria-label="Previous theme">←</button>
      <button type="button" aria-label="Next theme">→</button>
    </div>
    <div class="theme-sample" style="${styles[0]}">
      <div class="filename"><strong>src/cart.ts</strong><span aria-hidden="true"></span></div>
      <div class="source" tabindex="0" role="region" aria-label="TypeScript diff preview"><code>${cartDiff()}</code></div>
    </div>
  </fieldset>`
}

export function builder(prefix: string, prompt: string, fields: [string, [string, string][]][]) {
  const controls = fields.map(([name, choices]) => {
    const options = choices.map(([label, flag]) => `<option value="${flag}">${label}</option>`)
    return `<label>${name}<select>${options.join("")}</select></label>`
  })
  const line = [prefix, ...fields.map(([, choices]) => choices[0][1]), '"' + prompt + '"'].filter(Boolean).join(" ")
  return `<fieldset class="example builder" disabled aria-label="Command options" data-prefix="${prefix}" data-prompt="${prompt}">
    ${controls.join("\n")}
  </fieldset><pre class="shell"><code><span class="line">${Bun.escapeHTML(line)}</span></code></pre>`
}
