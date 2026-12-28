export type Project = Record<string, string>
const encoder = new TextEncoder()

export function checkFile(name: string, data: string) {
  if (
    typeof name !== "string" ||
    name.length > 4000 ||
    !/^(?:index\.html|game\.css|(?:[\w-]+\/)*[\w.-]+\.js)$/.test(name)
  )
    throw Error("File outside the game project.")
  if (typeof data !== "string") throw Error("Invalid file contents · " + name)
  if (encoder.encode(data).length > 262144) throw Error("File exceeds 256 KiB · " + name)
}
