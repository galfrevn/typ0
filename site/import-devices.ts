// bun import-devices.ts /path/to/lineage_wiki /path/to/armbian-build
import { readdirSync, readFileSync } from "node:fs"
import { execFileSync } from "node:child_process"

const [, , lineage, armbian] = Bun.argv
if (!lineage || !armbian) throw Error("Expected local LineageOS wiki and Armbian build checkouts")
const revision = (cwd: string) => execFileSync("git", ["rev-parse", "HEAD"], { cwd, encoding: "utf8" }).trim()
const devices = new Map<string, string[]>()
function add(name: string, type: string, file: string) {
  if (!type || !name.trim() || /[<>$]/.test(name) || !/^[\w.-]+$/.test(file)) throw Error("Check " + file)
  const key = name.toLowerCase()
  if (!devices.has(key)) devices.set(key, [name, type, file])
}

const types: Record<string,string> = { phone: "Phone", "phone (slider)": "Phone", foldable: "Foldable", tablet: "Tablet",
  "Handheld game console": "Handheld", "Set top box": "TV", TV: "TV", Devkit: "Board" }
const wiki = lineage + "/_data/devices/"
for (const file of readdirSync(wiki).sort()) {
  if (!file.endsWith(".yml")) continue
  const raw = readFileSync(wiki + file, "utf8")
  const field = (key: string) => raw.match(new RegExp("^" + key + ": (.+)$", "m"))?.[1].trim().replace(/^['"]|['"]$/g, "") ?? ""
  if (field("architecture") !== "arm64" || !/\b(?:1[6-9]|2\d)\b/.test(field("versions"))) continue
  const vendor = field("vendor"), product = field("name").replace(/ \[(Android TV|Tablet)\]$/, "")
  if (!vendor || !product) throw Error(file)
  const name = product.startsWith(vendor + " ") || product.startsWith("The " + vendor) ? product : vendor + " " + product
  add(name, product.startsWith("Jetson") ? "Board" : types[field("type")], file)
}

// Only include board families that select the 64-bit ARM build.
const boards = armbian + "/config/boards/"
for (const file of readdirSync(boards).sort()) {
  if (!/\.(conf|csc|tvb)$/.test(file)) continue
  const raw = readFileSync(boards + file, "utf8")
  const family = raw.match(/^BOARDFAMILY="([\w-]+)"/m)?.[1]
  const name = raw.match(/^BOARD_NAME="([^"]+)"/m)?.[1].trim()
  if (!family || !name || !/^(rk35xx|rockchip-rk3588|rockchip64|meson-(axg|g12a|g12b|gxbb|gxl|s4t7|sm1)|sun50iw[1269]|imx8m|imx8ulp|imx93|mvebu64|s5p6818|qrb2210)$/.test(family)) continue
  if (/^ARCH="?armhf/m.test(raw) || /^(aml-s9xx-box|RK3318 Box)$/i.test(name)) continue
  const type = file.endsWith(".tvb") || /tvbox|tv stick/i.test(name) ? "TV" : /book/i.test(name) ? "Laptop" :
    /nas|helios64/i.test(name) ? "NAS" : /gameforce/i.test(name) ? "Handheld" : /nanopi[ -]?r\d|router/i.test(name) ? "Router" : "Board"
  add(file.startsWith("bobcat-") ? "Bobcat " + name : name, type, file)
}
const sorted = [...devices.values()].sort(([a],[b]) => a.localeCompare(b,"en"))
const revisions = { lineage: revision(lineage), armbian: revision(armbian) }
const header = "// Model names and hardware references only. Regenerate with site/import-devices.ts.\n"
await Bun.write(import.meta.dir + "/public/devices.js", header + "const revisions = " + JSON.stringify(revisions) +
  "\nconst candidates = [\n" + sorted.map(row => "  " + JSON.stringify(row)).join(",\n") + "\n]\n")
console.log(sorted.length + " distinct device candidates")
