import { spawn } from "node:child_process"
import { isAbsolute } from "node:path"
import { createInterface } from "node:readline"

// Send the prompt as data on stdin. Only trusted CLI options belong in flags.
export async function ask(prompt, { binary = process.env.AGENT_BIN, cwd, flags = [], onEvent } = {}) {
  if (!binary || !isAbsolute(binary)) throw new Error("Set AGENT_BIN or binary to an absolute executable path")
  if (typeof prompt !== "string" || !prompt.trim() || prompt.includes("\0")) {
    throw new TypeError("Expected a nonempty text prompt")
  }
  const mode = onEvent ? "--json-stream" : "--json"
  const child = spawn(binary, ["ask", mode, ...flags, "-"], { cwd, stdio: ["pipe", "pipe", "inherit"] })
  let error, result
  const done = new Promise(resolve => child.once("close", resolve))
  child.once("error", e => { error = e })
  child.stdin.on("error", e => { if (e.code !== "EPIPE") error = e })
  try {
    const lines = createInterface({ input: child.stdout, crlfDelay: Infinity })
    child.stdin.end(prompt, "utf8")
    for await (const line of lines) {
      const event = JSON.parse(line)
      if (result || !event || typeof event !== "object" || Array.isArray(event)) {
        throw new Error("Unexpected agent event")
      }
      if (event.type === "result") result = event
      else if (onEvent) await onEvent(event)
    }
    const code = await done
    if (error) throw error
    if (!result || result.exit_code !== code) {
      throw new Error(`Agent exited with status ${code} without a matching result`)
    }
    return result
  } finally {
    if (child.exitCode === null && child.signalCode === null && child.pid) child.kill("SIGKILL")
    await done
  }
}
