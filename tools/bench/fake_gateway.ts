// Scripted fake AI Gateway for tools/bench/run.py.
// usage: bun tools/bench/fake_gateway.ts <port>
import { readFileSync } from "node:fs";
type Dialect = "typ0" | "fx" | "pikachu";
type ToolCall = { name: string; args: Record<string, unknown> };
type RunState = {
  id: string;
  kind: string;
  params: Record<string, any>;
  arrivals: number[];
  deltaTimes: number[];
  firstRequestBytes: number | null;
  requests: { bytes: number; at: number }[];
  done: boolean;
  toolSentAt: number | null;
  toolGapMs: number | null;
  rcLoads: number | null;
  grepFound: boolean | null;
  grepNote: string | null;
};
const runs = new Map<string, RunState>();
const knownModels = new Set<string>(["bench-model"]);
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function newState(id: string, kind: string, params: Record<string, any>): RunState {
  return {
    id, kind, params, arrivals: [], deltaTimes: [], firstRequestBytes: null,
    requests: [], done: false, toolSentAt: null, toolGapMs: null, rcLoads: null, grepFound: null, grepNote: null,
  };
}

function detectDialect(body: any): Dialect {
  if (body && Array.isArray(body.prompt) && !Array.isArray(body.messages)) return "fx";
  const names: string[] = (body?.tools ?? []).map((t: any) => t?.function?.name ?? t?.name ?? "");
  if (names.includes("search") || names.includes("apply_patch")) return "pikachu";
  if (names.includes("grep_files") || names.includes("glob_files") || names.includes("shell")) return "fx";
  return "typ0";
}

function splitPieces(text: string): string[] {
  return text.match(/[^ ]+ ?/g) ?? [text];
}

function openaiChunk(model: string, delta: object, finish: string | null = null, usage = false): string {
  const obj: any = {
    id: "bench_1", object: "chat.completion.chunk", model,
    choices: [{ index: 0, delta, finish_reason: finish }],
  };
  if (usage) {
    obj.choices = [];
    obj.usage = {
      prompt_tokens: 1000, completion_tokens: 20, total_tokens: 1020,
      prompt_tokens_details: { cached_tokens: 100 },
    };
  }
  return `data: ${JSON.stringify(obj)}\n\n`;
}

function openaiStream(model: string, opts: {
  text?: string; tool?: ToolCall; finish?: string; paced?: boolean; state?: RunState;
}): Response {
  async function* gen() {
    const pieces = opts.paced && opts.text ? splitPieces(opts.text) : (opts.text ? [opts.text] : []);
    if (opts.tool) {
      yield openaiChunk(model, {
        role: "assistant",
        tool_calls: [{
          index: 0, id: `call_${Date.now()}_${opts.state?.arrivals.length ?? 0}`, type: "function",
          function: { name: opts.tool.name, arguments: JSON.stringify(opts.tool.args) },
        }],
      });
    } else if (pieces.length) {
      yield openaiChunk(model, { role: "assistant", content: pieces[0] });
      if (opts.paced) opts.state?.deltaTimes.push(Date.now());
      for (let i = 1; i < pieces.length; i++) {
        await sleep(30);
        opts.state?.deltaTimes.push(Date.now());
        yield openaiChunk(model, { content: pieces[i] });
      }
      if (!opts.paced && opts.state) opts.state.deltaTimes.push(Date.now());
    } else {
      yield openaiChunk(model, { role: "assistant", content: "" });
    }
    const finish = opts.finish ?? (opts.tool ? "tool_calls" : "stop");
    yield openaiChunk(model, {}, finish);
    yield openaiChunk(model, {}, null, true);
    yield "data: [DONE]\n\n";
  }
  return sseFrom(gen());
}

function fxEvent(o: object): string {
  return `data: ${JSON.stringify(o)}\n\n`;
}

function fxStream(opts: {
  text?: string; tool?: ToolCall; finish?: string; paced?: boolean; state?: RunState;
}): Response {
  async function* gen() {
    const usage = { inputTokens: { total: 1000, cacheRead: 100 }, outputTokens: { total: 20 } };
    if (opts.tool) {
      yield fxEvent({
        type: "tool-call", toolCallId: `call_${Date.now()}_${opts.state?.arrivals.length ?? 0}`,
        toolName: opts.tool.name, input: opts.tool.args,
      });
    } else if (opts.text) {
      const pieces = opts.paced ? splitPieces(opts.text) : [opts.text];
      for (let i = 0; i < pieces.length; i++) {
        if (i > 0) await sleep(30);
        opts.state?.deltaTimes.push(Date.now());
        yield fxEvent({ type: "text-delta", id: "answer_1", delta: pieces[i] });
      }
    }
    const reason = opts.finish ?? (opts.tool ? "tool-calls" : "stop");
    yield fxEvent({ type: "finish", finishReason: { unified: reason, raw: reason }, usage });
    yield "data: [DONE]\n\n";
  }
  return sseFrom(gen());
}

function sseFrom(gen: AsyncGenerator<string>): Response {
  return new Response(new ReadableStream({
    async start(controller) {
      const enc = new TextEncoder();
      try {
        for await (const chunk of gen) controller.enqueue(enc.encode(chunk));
        controller.close();
      } catch {
        try { controller.close(); } catch { /* closed */ }
      }
    },
  }), { headers: { "content-type": "text/event-stream", "cache-control": "no-cache" } });
}

function toolFor(kind: "shell" | "read" | "grep", dialect: Dialect, arg: string): ToolCall {
  if (kind === "shell") {
    if (dialect === "fx") return { name: "shell", args: { action: "run", command: arg, yield_time_ms: 30000 } };
    return { name: "bash", args: { command: arg } };
  }
  if (kind === "read") {
    return { name: dialect === "typ0" ? "read" : "read_file", args: { path: arg } };
  }
  if (dialect === "fx") return { name: "grep_files", args: { pattern: arg } };
  if (dialect === "pikachu") return { name: "search", args: { query: arg, mode: "text" } };
  return { name: "grep", args: { pattern: arg } };
}

const STREAM_REPLY =
  "Streaming **bold words** and `inline code` with a [link](https://example.com) here.\n\n" +
  "## Heading\n\n- item one\n- item two\n\n```zig\nconst x = 1;\n```\n\n" +
  "| a | b |\n|---|---|\n| 1 | 2 |\n\nTitle line\n===\n\nEnd *italic* text.\n";

function finalResponse(dialect: Dialect, body: any, text: string, state?: RunState, paced = false): Response {
  if (dialect === "fx") return fxStream({ text, finish: "stop", paced, state });
  return openaiStream(body.model ?? "bench-model", { text, finish: "stop", paced, state });
}

function toolResponse(dialect: Dialect, body: any, tool: ToolCall, state?: RunState): Response {
  if (dialect === "fx") return fxStream({ tool, finish: "tool-calls", state });
  return openaiStream(body.model ?? "bench-model", { tool, finish: "tool_calls", state });
}

const port = Number(process.argv[2] ?? 0);
if (!Number.isInteger(port) || port < 1 || port > 65535) {
  console.error("usage: bun tools/bench/fake_gateway.ts <port>");
  process.exit(2);
}

Bun.serve({
  port, hostname: "127.0.0.1", idleTimeout: 120,
  async fetch(req) {
    const url = new URL(req.url);
    if (req.method === "GET") {
      if (url.pathname === "/__bench/health") return Response.json({ ok: true });
      if (url.pathname === "/__bench/state") {
        const id = url.searchParams.get("id") ?? "";
        const state = runs.get(id);
        if (!state) return Response.json({ error: "unknown run" }, { status: 404 });
        return Response.json(state);
      }
      if (url.pathname.endsWith("/credits")) return Response.json({ balance: "10.00", total_used: "0" });
      return Response.json({
        object: "list",
        data: [...knownModels].map((id) => ({
          id, object: "model", name: id, owned_by: id.split("/")[0], type: "language",
          context_window: 200000, max_tokens: 32000, tags: ["tool-use"],
          pricing: { input: "0.000001", output: "0.000002" },
        })),
      });
    }
    const rawBuf = await req.arrayBuffer();
    const rawText = new TextDecoder().decode(rawBuf);
    if (req.method !== "POST") return Response.json({ error: "method" }, { status: 405 });
    if (url.pathname === "/__bench/register") {
      let body: any;
      try { body = JSON.parse(rawText || "{}"); } catch { return Response.json({ error: "json" }, { status: 400 }); }
      const id = String(body.id ?? "");
      if (!id) return Response.json({ error: "id" }, { status: 400 });
      runs.set(id, newState(id, String(body.kind ?? "final"), body.params ?? {}));
      if (typeof body.model === "string" && body.model) knownModels.add(body.model);
      return Response.json({ ok: true });
    }
    let body: any;
    try { body = JSON.parse(rawText || "{}"); } catch { body = {}; }
    if (typeof body.model === "string" && body.model) knownModels.add(body.model);
    const dialect = detectDialect(body);
    if (rawText.includes("Generate a short title for a conversation")) {
      return sseFrom((async function* () {
        if (dialect === "fx") {
          yield fxEvent({ type: "text-delta", id: "title", delta: "Bench title" });
          yield fxEvent({ type: "finish", finishReason: { unified: "stop", raw: "stop" }, usage: { inputTokens: { total: 10 }, outputTokens: { total: 3 } } });
          yield "data: [DONE]\n\n";
        } else {
          yield openaiChunk(body.model ?? "bench-model", { role: "assistant", content: "Bench title" });
          yield openaiChunk(body.model ?? "bench-model", {}, "stop");
          yield "data: [DONE]\n\n";
        }
      })());
    }
    const match = rawText.match(/BENCHRUN:([A-Za-z0-9_]+)/);
    const state = match ? runs.get(match[1]) : undefined;
    if (!state) {
      return finalResponse(dialect, body, "BENCH_OK");
    }
    const now = Date.now();
    state.arrivals.push(now);
    state.requests.push({ bytes: rawBuf.byteLength, at: now });
    if (state.firstRequestBytes === null) state.firstRequestBytes = rawBuf.byteLength;
    const step = state.arrivals.length - 1;
    if (state.kind === "grep" && step === 1) {
      if (state.toolSentAt !== null) state.toolGapMs = now - state.toolSentAt;
      state.grepFound = rawText.includes("needle.py");
      if (!state.grepFound) {
        const failed = rawText.match(/\[failed\](?:\\n|\n)?([^"\\]{1,200})/);
        state.grepNote = failed ? failed[1].trim() : "result did not include needle.py";
      }
    }
    let response: Response;
    if (state.kind === "capture") {
      response = finalResponse(dialect, body, "BENCH_CAPTURE_OK");
      state.done = true;
    } else if (state.kind === "final") {
      response = finalResponse(dialect, body, "BENCH_OK");
      state.done = true;
    } else if (state.kind === "shell") {
      const calls = Number(state.params.calls ?? 1);
      if (step === calls) {
        try {
          const log = readFileSync(`${state.params.home}/rc-loads.log`, "utf8");
          state.rcLoads = log.split("\n").filter((line) => line.length > 0).length;
        } catch {
          state.rcLoads = 0;
        }
      }
      if (step < calls) {
        response = toolResponse(dialect, body, toolFor("shell", dialect, String(state.params.command ?? "ls")), state);
      } else if (step === calls) {
        response = toolResponse(dialect, body, toolFor("shell", dialect, "printenv PATH"), state);
      } else {
        response = finalResponse(dialect, body, "SHELL_OVERHEAD_COMPLETE");
        state.done = true;
      }
    } else if (state.kind === "long") {
      const steps = Number(state.params.steps ?? 1);
      if (step < steps) {
        const workspace = String(state.params.workspace ?? ".");
        const bytes = Number(state.params.bytes ?? 1024);
        await Bun.write(`${workspace}/evidence.txt`, `${step + 1} ${"x".repeat(bytes)}\n`);
        response = toolResponse(dialect, body, toolFor("read", dialect, "evidence.txt"), state);
      } else {
        response = finalResponse(dialect, body, "LONG_TURN_COMPLETE");
        state.done = true;
      }
    } else if (state.kind === "grep") {
      if (step === 0) {
        state.toolSentAt = Date.now();
        response = toolResponse(dialect, body, toolFor("grep", dialect, String(state.params.needle ?? "UNIQUE_NEEDLE_7f3a")), state);
      } else {
        response = finalResponse(dialect, body, "GREP_BENCH_COMPLETE");
        state.done = true;
      }
    } else if (state.kind === "stream") {
      if (step === 0) {
        response = finalResponse(dialect, body, STREAM_REPLY, state, true);
      } else {
        response = finalResponse(dialect, body, "STREAM_EXTRA");
      }
      state.done = step === 0;
    } else {
      response = finalResponse(dialect, body, "BENCH_OK");
      state.done = true;
    }
    return response;
  },
});
console.error(`fake gateway on http://127.0.0.1:${port}`);
