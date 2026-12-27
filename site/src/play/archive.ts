import { checkFile, type Project } from "./files.js"

export const maxVersions = 20
export const maxArchive = 2 * 1024 * 1024
export const linkId = /^[a-zA-Z0-9_-]{16}$/

// Each step replaces whole files so published games survive future changes to the base game.
export function pack(versions: Project[]) {
  return versions.map((files, i) =>
    Object.fromEntries(Object.entries(files).filter(([name, source]) => !i || versions[i - 1][name] !== source)),
  )
}

export function unpack(steps: unknown) {
  if (!Array.isArray(steps) || !steps.length || steps.length > maxVersions) throw Error()
  const versions: Project[] = []
  let files: Project = {}
  for (const step of steps) {
    if (!step || typeof step !== "object" || Array.isArray(step)) throw Error()
    const entries = Object.entries(step)
    if (!entries.length || entries.length > 128) throw Error()
    files = { ...files }
    for (const [name, source] of entries) {
      if (typeof source !== "string") throw Error()
      checkFile(name, source)
      files[name] = source
    }
    if (
      !files["game.js"] ||
      typeof files["index.html"] !== "string" ||
      typeof files["game.css"] !== "string" ||
      Object.keys(files).length > 128
    )
      throw Error()
    versions.push(files)
  }
  return versions
}
