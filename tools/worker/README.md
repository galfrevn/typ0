# Remote repairs on Cloudflare

This optional [MCP HTTP](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports) endpoint runs one repair at a time on a fixed project snapshot. A Durable Object queues a job and runs the Linux CLI in a fresh [Container](https://developers.cloudflare.com/containers/guides/execute-commands/). The only output for a successful repair is a patch and its job metadata. Review the patch and rerun the check locally before applying it.

## Use Workers AI from a local checkout

If you only need hosted inference, you can keep the CLI, shell and verification on your computer. Merge this provider into your personal `config.json`. Replace `<account-id>` and set `CLOUDFLARE_AI_TOKEN` in your environment. The CLI resolves the variable when it loads the provider.

```json
{
  "providers": {
    "workers": {
      "base_url": "https://api.cloudflare.com/client/v4/accounts/<account-id>/ai/v1",
      "api_key": "$CLOUDFLARE_AI_TOKEN"
    }
  }
}
```

Pass `--model workers/<model-id>` with the complete ID, including its `@cf/` prefix. Choose a model that supports streaming and tool calls on the [Chat Completions API](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/). This sends the prompt and tool results to Workers AI and can incur inference charges. The rest of this guide covers running the whole repair remotely.

## Prepare a deployment

Use an account with Containers enabled, a current Wrangler CLI and Docker. This uses paid compute and Workers AI. Use a separate deployment and token per trusted project. Anyone with the token can submit tasks, spend inference credits and read the current result. The model sees the source it reads. Only send code you can share with the configured model.

From the repository root, set `PROJECT` to the target Git checkout and `AGENT_BIN` to a Linux amd64 release binary built with `race --prove` support. Create a staging directory outside both repositories. Inspect the Git archive for tracked secrets before building or uploading anything.

```sh
set -eu
stage=$(mktemp -d)
cp tools/worker/Dockerfile tools/worker/worker.js tools/worker/wrangler.toml "$stage/"
cp "$AGENT_BIN" "$stage/agent"
git -C "$PROJECT" rev-parse HEAD > "$stage/revision"
git -C "$PROJECT" archive --format=tar "$(cat "$stage/revision")" > "$stage/project.tar"
cd "$stage"
tar tf project.tar
```

The example Dockerfile supports shell checks. For a different toolchain, adapt the image and include offline dependencies. The archive excludes untracked files, Git history and submodule contents. The container has no public Internet access. [Outbound interception](https://developers.cloudflare.com/containers/configuration/outbound-traffic/) routes the local HTTP address in the image to a Worker entrypoint that authenticates requests to the fixed [Workers AI Chat Completions endpoint](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/). Code inside the container can consume this limited inference allowance. The container receives neither secret.

Treat the entire container as one trust boundary, including the check and agent. The CLI requests its offline shell sandbox, but the [Durable Object scheduling policy](https://developers.cloudflare.com/containers/api/durable-object-container/) gives processes root capabilities even with a dedicated Linux user. A passing result needs independent verification. If the kernel cannot enforce the offline sandbox, verification stops. Check support inside the target container before sending paid jobs. Replay the returned patch locally on the recorded revision with the same check.

In the staged `wrangler.toml`, choose a unique Worker name. Set `ACCOUNT` to the account ID, `MODEL` to a Workers AI model ID starting with `@cf/` that supports streamed tool calls, and `CHECK` to a trusted command such as `sh check.sh`. The check must return 1 twice on the original and 0 twice on the candidate. Give infrastructure failures a different exit code. The command is set by the operator. Clients only supply a revision and task.

Run these from the staging directory when ready to publish. The Worker refuses requests until configured. Use a fresh random `MCP_TOKEN` of at least 32 characters. For `AI_TOKEN`, supply an API token limited to Workers AI inference on that account.

```sh
wrangler deploy
wrangler secret put AI_TOKEN
wrangler secret put MCP_TOKEN
```

Rebuild the snapshot and redeploy for each new project revision.

## Connect the CLI

Merge this entry into the `mcpServers` object in your personal `mcp.json`, in the same directory as `config.json`. Set `REPAIR_TOKEN` in your shell to the value of `MCP_TOKEN`. Keep it out of the project.

```json
{
  "mcpServers": {
    "repairs": {
      "url": "https://<worker-host>/mcp",
      "headers": { "Authorization": "Bearer ${REPAIR_TOKEN}" }
    }
  }
}
```

Use `start` with `{"revision":"<40 lowercase hex characters>","task":"Fix the parser regression"}`. The revision must match the commit in the deployed image. Use `status`, `cancel` or `result` with `{"id":"<returned job ID>"}`. For CI, the same MCP call works over HTTPS.

```sh
curl -fsS "$REPAIR_URL/mcp" \
  -H "Authorization: Bearer $REPAIR_TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -H 'MCP-Protocol-Version: 2026-07-28' \
  --data '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"start","arguments":{"revision":"'"$(cat revision)"'","task":"Fix the failing check"}}}'
```

The response's `result.content[0].text` is JSON. Check `isError` for tool errors and `status` for job progress. The endpoint accepts server and CLI requests without an Origin header. It rejects browser requests carrying Origin.

- `queued` and `running` return immediately. Only one job can run. An identical request for a queued, running or successful job returns its ID.
- `done` makes the UTF-8 diff available via `result`. Save it before starting another job. The Worker retains only the latest job, including task and patch. A new job replaces it. Access expires 24 hours after submission, even if the cleanup alarm runs late. Cloudflare's [storage recovery policy](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/) also applies.
- `cancelled` records cancellation. While finishing, cancellation can be acknowledged before shutdown and prevents publication. The runner refuses new reservations while finishing. Existing charges remain possible.
- Publish a successful result only after destroy succeeds or the box is already stopped. A failed teardown discards the patch. Up to six retries apply to cleanup only with no agent re-execution. Operators must independently verify teardown and billing and intervene when retries exhaust.
- `failed` includes a CLI exit code when available. Check for a revision mismatch, missing test dependencies, non-reproducible failures, oversized output or model incompatibility. The Worker discards stderr.
- Each job gets one agent, five minutes of CLI time, a six-minute container lifetime and up to 20 inference requests of 512 KiB each with 4,096 output tokens per request. The CLI's one-dollar limit relies on reported usage and cannot guarantee a billing cap. Set account spending limits separately. Patches over 64 KiB fail instead of being truncated.
