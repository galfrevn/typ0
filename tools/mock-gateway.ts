// Fake AI Gateway for local development. `bun tools/mock-gateway.ts [port]`
// Speaks /v1/chat/completions and the AI SDK v3 language-model route (fx), plus /v1/models.
const port = Number(process.argv[2] ?? 8787);
const delay = Number(process.env.MOCK_DELAY_MS ?? 12);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
type Call = { name: string; args: object; fxName: string; fxArgs: object };
type Step = { text: string; calls: Call[] };
const DEMO = "tmp-demo.txt";
const STEPS: Step[] = [
  {
    text: "I'll look at the project first, then make the change.",
    calls: [
      { name: "bash", args: { command: "ls -la && echo done" }, fxName: "shell", fxArgs: { request: { action: "run", command: "ls -la && echo done", yield_time_ms: 30000 } } },
      { name: "write", args: { path: DEMO, content: "alpha\nbeta\ngamma\n" }, fxName: "write_file", fxArgs: { path: DEMO, content: "alpha\nbeta\ngamma\n" } },
    ],
  },
  {
    text: "Now the edit.",
    calls: [
      { name: "edit", args: { path: DEMO, old_text: "beta", new_text: "BETA two" }, fxName: "edit_file", fxArgs: { path: DEMO, old_string: "beta", new_string: "BETA two" } },
      { name: "read", args: { path: DEMO }, fxName: "read_file", fxArgs: { path: DEMO } },
      { name: "bash", args: { command: "false" }, fxName: "shell", fxArgs: { request: { action: "run", command: "false", yield_time_ms: 30000 } } },
    ],
  },
  {
    text:
      "## Done\n\nI changed **one line** in `" + DEMO + "` and checked it. See [the docs](https://example.com).\n\n" +
      "1. Listed the folder\n2. Edited the file\n   - nested *item*\n\n> A quoted note that is long enough to wrap when the terminal is narrow, so wrapping can be checked too.\n\n" +
      "```rust\nfn main() {\n    println!(\"hello\"); // comment\n}\n```\n\n| File | Change |\n| --- | ---: |\n| tmp-demo.txt | +1 -1 |\n| other.txt | none |\n\nAnything else?",
    calls: [],
  },
];
const sse = (gen: () => AsyncGenerator<string>) =>
  new Response(
    new ReadableStream({
      async start(c) {
        const enc = new TextEncoder();
        try { for await (const s of gen()) c.enqueue(enc.encode(s)); c.close(); } catch { /* client left */ }
      },
    }),
    { headers: { "content-type": "text/event-stream" } },
  );
const chunks = (s: string) => s.match(/[\s\S]{1,7}/g) ?? [];
function stepFor(messages: any[]): Step {
  let last = messages.length - 1;
  while (last >= 0 && messages[last].role !== "user") last--;
  const done = messages.slice(last + 1).filter((m) => m.role === "assistant").length;
  return STEPS[Math.min(done, STEPS.length - 1)];
}
Bun.serve({
  port, hostname: "127.0.0.1", idleTimeout: 120,
  async fetch(req) {
    const url = new URL(req.url);
    if (process.env.MOCK_LOG) console.error(req.method, url.pathname);
    if (req.method === "GET") {
      if (url.pathname.endsWith("/credits")) return Response.json({ balance: "10.00", total_used: "0" });
      return Response.json({ object: "list", data: ["anthropic/claude-sonnet-5.6", "openai/gpt-6.2-sol", "deepseek/deepseek-v4.1-flash"].map((id) => ({ id, object: "model", name: id.split("/")[1], owned_by: id.split("/")[0], context_window: 200000, max_tokens: 64000, type: "language", tags: ["tool-use", "reasoning"], pricing: { input: "0.000003", output: "0.000015" } })) });
    }
    const raw = await req.text();
    if (process.env.MOCK_LOG) await Bun.write(`${process.env.MOCK_LOG}/${Date.now()}.json`, raw);
    const body = JSON.parse(raw || "{}");
    if (url.pathname.endsWith("/chat/completions")) {
      const step = stepFor(body.messages ?? []);
      return sse(async function* () {
        const ev = (delta: object, finish: string | null = null) => `data: ${JSON.stringify({ id: "gen_1", object: "chat.completion.chunk", model: body.model, choices: [{ index: 0, delta, finish_reason: finish }] })}\n\n`;
        await sleep(250);
        for (const t of chunks("Checking the folder before I edit.")) { yield ev({ reasoning: t }); await sleep(delay); }
        for (const t of chunks(step.text)) { yield ev({ content: t }); await sleep(delay); }
        for (const [index, call] of step.calls.entries()) {
          yield ev({ tool_calls: [{ index, id: `call_${Date.now()}_${index}`, type: "function", function: { name: call.name, arguments: "" } }] });
          for (const t of chunks(JSON.stringify(call.args))) yield ev({ tool_calls: [{ index, function: { arguments: t } }] });
        }
        yield ev({}, step.calls.length ? "tool_calls" : "stop");
        yield `data: ${JSON.stringify({ id: "gen_1", choices: [], usage: { prompt_tokens: 1200, completion_tokens: 80, total_tokens: 1280, cost: 0.0021, prompt_tokens_details: { cached_tokens: 900 } } })}\n\n`;
        yield "data: [DONE]\n\n";
      });
    }
    const messages = body.prompt ?? body.messages ?? [];
    const names = (body.tools ?? []).map((t: any) => t.name);
    const review = names.includes("permission_decision");
    const step = stepFor(messages);
    return sse(async function* () {
      const ev = (o: object) => `data: ${JSON.stringify(o)}\n\n`;
      const usage = { inputTokens: { total: 1200, cacheRead: 900 }, outputTokens: { total: 80 } };
      if (review) {
        yield ev({ type: "tool-call", toolCallId: "p1", toolName: "permission_decision", input: JSON.stringify({ risk: "low", decision: "clear", rationale: "fixture" }) });
        yield ev({ type: "finish", finishReason: { unified: "tool-calls", raw: "tool-calls" }, usage });
        return;
      }
      if (!names.length) { yield ev({ type: "text-delta", id: "a", delta: "Demo change" }); yield ev({ type: "finish", finishReason: { unified: "stop", raw: "stop" }, usage }); return; }
      await sleep(250);
      for (const t of chunks(step.text)) { yield ev({ type: "text-delta", id: "a", delta: t }); await sleep(delay); }
      for (const [i, c] of step.calls.entries()) yield ev({ type: "tool-call", toolCallId: `c${Date.now()}_${i}`, toolName: c.fxName, input: c.fxArgs });
      yield ev({ type: "finish", finishReason: step.calls.length ? { unified: "tool-calls", raw: "tool-calls" } : { unified: "stop", raw: "stop" }, usage });
    });
  },
});
console.error(`mock gateway on http://127.0.0.1:${port}`);
