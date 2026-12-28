#!/usr/bin/env node
import { readFileSync, statSync } from "node:fs"
import { basename } from "node:path"
import { stdin, stdout } from "node:process"
import { create, supported } from "./agent.mjs"

async function main(args) {
  if (args[0] === "--help") {
    console.log("Usage: node --experimental-wasm-jspi cli.mjs [--gateway] [file ...]\nFiles run in memory. Nothing is written back. --gateway allows model requests.")
    return 0
  }
  if (!supported()) throw Error("Enable WebAssembly JSPI (on Node 24 use --experimental-wasm-jspi)")
  if (!stdin.isTTY || !stdout.isTTY) throw Error("An interactive terminal is required")
  const gateway = args[0] === "--gateway"
  if (gateway) args.shift()
  if (args.length > 400) throw Error("Select at most 400 text files")
  const files = new Map()
  const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true })
  for (const path of args) {
    const name = basename(path)
    if (files.has(name)) throw Error("Duplicate file name: " + name)
    const stat = statSync(path)
    if (!stat.isFile() || stat.size > 262144) throw Error("Expected a text file up to 256 KiB: " + path)
    files.set(name, decoder.decode(readFileSync(path)))
  }
  const agent = create({
    terminal: {
      get cols() { return stdout.columns },
      get rows() { return stdout.rows },
      write(data) { stdout.write(data) },
    },
    files,
    transport: gateway ? fetch : undefined,
    apiKey: gateway ? process.env.AI_GATEWAY_API_KEY : undefined,
  })
  const module = await WebAssembly.compile(readFileSync(new URL("./agent.wasm", import.meta.url)))
  console.error("Temporary workspace. Files stay in memory. Network " + (gateway ? "enabled for the gateway." : "disabled."))
  const raw = stdin.isRaw
  stdin.setRawMode(true).setEncoding("utf8").on("data", agent.type)
  stdout.on("resize", agent.resize)
  try {
    const { code } = await agent.start(module)
    return code
  } finally {
    stdout.off("resize", agent.resize)
    stdin.off("data", agent.type).pause().setRawMode(raw)
  }
}

try { process.exitCode = await main(process.argv.slice(2)) }
catch (e) { console.error(e.message); process.exitCode = 1 }
