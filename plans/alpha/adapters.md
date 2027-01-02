# v1 Development Interoperability

The matrix distinguishes local checks from live trials on isolated targets. Each result applies only to the stated surface. No package publication or production activation.

## Roles

Existing native wrappers only launch one CLI ask request. TeamAPI provides role checks and a real local backend. The host handles authentication. TeamAPI methods `request`, `pending`, `acknowledge`, `admin_revoke`, `admin_purge`, and `admin_delete` are documented in `team.md`.

Additional control clients are transport adapters. The Python client is stateless. The TypeScript Node client is stateful per job cursor. The C control SDK in `tools/sdk/agent.h` is strict C99 POSIX and compiled with `-Wall -Wextra -Werror`. The C client delegates reply validation to the host transport callback. Callers supply transport through injection. Clients do not authenticate or retry. Clients do not execute work.

Python API import `tools.sdk.control.ControlClient` requires checkout. `control.py` imports `json` and `protocol` from `..factory`. `ControlClient` exposes `create`, `cancel`, `pause`, `resume`, `retry`, `answer`, `approve_publication`, `revoke`, `get`, and `follow`. `FollowPage` is immutable. Follow page limit is 512 events.

TypeScript API import `./control.ts`. `events.ts` uses explicit property declarations compatible with default Node 24.14.1 without a transform flag. `control.ts` imports `Cursor` and `ProtocolError`, plus type `FactoryEvent`, from `events.ts`. `ControlClient` exposes async `create`, `cancel`, and `follow`. Limits are 65536 byte control line, 128 event page, and 8192 character text. IDs, allowlists, and actions are validated locally.

## Local MCP stdio subset

`tools.sdk.mcp` provides an optional reduced MCP v2025-06-18 stdio server for a trusted local `Monitor`. Entrypoints are limited to `serve(monitor)` and `serve_async(monitor)` with a callable `monitor`. Transport is LF-delimited JSON-RPC 2.0 on stdio. Supported requests are `initialize`, `ping`, `tools/list`, and `tools/call`. Supported notifications are `notifications/initialized` and `notifications/cancelled`. Advertising is limited to `{"tools": {}}` and fixed tools `get`, `follow`, `delegate`, `cancel`, and `answer`.

Limits are 32 KiB lines, 1024 command bytes, 4 in-flight requests, one session, one serialized monitor worker, and 3500 text characters. `get` reads one project-scoped authorized queue page snapshot. No identity or authority comes from MCP input. `initialize` is not cancellable. `notifications/cancelled` stops only the wait for an in-flight stdio response. It does not cancel durable job work. Use the `cancel` tool for durable job cancellation. A synchronous `monitor` call is not interrupted by request cancellation and keeps the single worker occupied until done.

The server responds with `protocolVersion` 2025-06-18 to any differing well formed date offer.

Unsupported are prompts, resources, sampling, roots, logging, progress, batching, server-initiated requests, and capabilities beyond tools. No network or shell is provided. Integration is local stdio only. No live editor and no certified MCP clients are claimed.

## Local ACP v1 stdio subset

`tools.sdk.acp` provides a reduced ACP v1 local process server for a trusted local `Monitor`. Entrypoints are `run_stdio(resolver, monitor_for)` and `serve_stdio(resolver, monitor_for)`. Both require a callable `resolver(cwd)` returning a project scope string and a callable `monitor_for(project)` returning a monitor with matching `project`, or a fixed monitor object with `project`. Transport is LF-delimited JSON-RPC 2.0 on stdio. Supported requests are `initialize`, `session/new`, and `session/prompt`. Supported notification is `session/cancel`. Supported agent updates are `session/update` with `agent_message_chunk`. Supported prompt commands are `queue`, `follow`, `delegate`, `answer`, and `cancel`.

`initialize` accepts only `protocolVersion: 1`. `session/new` requires `cwd` and empty `mcpServers`. `session/prompt` requires one text block with a supported command. Limits are 16 KiB lines, 1024 prompt characters, 4096 cwd bytes, 64 sessions by default with a maximum of 1024, 4 concurrent monitor calls across all sessions, 4096 agent text characters, and 128 session ID characters. Request IDs must be unique while pending. `session/cancel` replies cancelled promptly and suppresses `session/update`, but the session stays busy until the monitor call finishes. Running mutations may complete and need explicit job cancellation.

No identity or authority comes from ACP input. Unsupported are server-initiated requests, MCP servers, batching, and transport beyond local stdio. No network or shell is provided. Integration is local stdio only. No live editor and no certified ACP clients are claimed.

## Local issue and board adapters

The issue adapter in `linear.py` uses injected transports and no network, credential storage, clock, or automatic calls. Webhook verification requires raw body bytes, `Linear-Signature` hex HMAC-SHA256, nonempty secret bytes, and `now_ms`. It validates the signed `webhookTimestamp` within 60000 ms and accepts `Issue` `create`, `update`, or `remove`. Trusted callbacks are `refetch(issue_id)`, `mapping(issue_id, issue)`, `job_revision(job_id, expected, issue_id, version, cause)`, `approve_status(scope)`, and `graphql(query, variables)`. Use `bind`, `handle_webhook`, `record_decision`, `send_status`, `create_job`, and `cancel_job` explicitly. SQLite stores bindings and dedupe state only.

Both adapters decode UTF-8 JSON and reject duplicate keys, nonfinite numbers, integer tokens over 309 decimal digits, and more than 64 nested containers. GitHub and Linear signed raw webhook bodies are capped at 1 MiB and parsed only after signature verification. The same parser handles GitHub REST response bytes without a connector size limit, but the host must bound REST response sizes. The parser accepts fractional `sortOrder` and `estimate` metadata as defined in [@linear/sdk 104.3.0](https://www.npmjs.com/package/@linear/sdk/v/104.3.0). Neither field grants authority. `webhookTimestamp` must be an exact integer.

GitHub REST reads require both the issue number and `id` to be exact positive integers matching the signed event. A filtered request to the [pulls endpoint](https://docs.github.com/en/rest/pulls/pulls#list-pull-requests) retrieves at most two filtered records. Any `Link` header or a second record leaves delivery uncertain. Create operations require a complete empty list and explicit approvals. The live REST trial below excludes GitHub App webhook delivery.

`GitHubConnector.handle_issue(headers, raw)` deduplicates by issue identity across every recorded state. `retry_issue(headers, raw)` serves unresolved bound intent or uncertain rows only. The connector checks signature, scope, loop policy, fresh open issue and exact mapped request digest before resubmitting. Changed or unbound legacy requests are rejected and created issues reach a terminal state. For host duties, stop the prior attempt, reauthorize mapping and reuse the durable TeamAPI inbox with idempotency history intact.

The board poller in `board.py` uses injected `fetch(board_url, path, query)`, `verify(board_url, root, reply)`, `clock()`, and `TeamAPI.request`. `board_url` must be pinned HTTPS without userinfo, query, or fragment. `thread` is the pinned root ID. `principals` maps board principal to TeamAPI actor. Exact accepted reply syntax is ASCII `answer JOB REVISION QUESTION CHOICE`, from a mapped principal on a live reply. Use `BoardPoller` and explicit `poll(job, credential)`. `close()` releases the database. Store its database in a private durable directory with mode 0600. No background work, retries, or authority from input are provided.

Opt in to `BoardThreadFetch(board_url, thread, thread_key, channel, fetch)`. Query after the root message id first, then after the last reply. An empty page ends the thread fetch. The 0.89.0 SDK cursor is a watermark. Without `after`, the SDK returns the newest replies only. The page limit is 500. The same client id in two separate stores produced the same message id and UUID. The trusted host pins team and board independently and validates the original expected root, both authors, edit visibility and `noSync` on each decision. The channel grants no authority. Lost receipt replay requires an identical verified unexpired message. Do not downgrade with unresolved intents. Hosted authentication remains unverified.

## Local Evidence

Executed with Python 3.9 and 3.15, plus Node 24.14.1 with `--experimental-transform-types`. Cases covered local `TeamAPI` invocation, create, cancel, receipt deduplication, malformed replies, authorization denial, and journal cursor follow, using a disposable authenticated project backend and test coordinator producing `job.accepted` and `job.closed`. Rejected cases covered invalid IDs, invalid version, tiny buffer, revision overflow, and non-ASCII input. A real three frame stream covered create, replay, and cancel through Python 3.9 and 3.15 `TeamAPI`, checked journal, and distinct final receipt. No results beyond these local cases are asserted.

The disposable `mcpcheck.py` executed two checks on Python 3.9 and 3.15. Both succeeded with temporary `TeamBackend`, a test coordinator, and synthetic identities. Cases included MCP initialization gating, `ping`, `tools/list`, parse errors, duplicate JSON keys, invalid tool arguments, delegate, follow, cancel, receipt deduplication, `get` pagination, cancelled slow `get`, worker completion, and clean exit. No live editor or certified clients were used.

The disposable `acpcheck.py` executed one lifecycle test on Python 3.9 and 3.15. Both passed with temporary `TeamBackend`, a test coordinator, and synthetic identities. Cases included initialization, unauthorized cwd, session creation, queue pagination, delegate, follow, cancel, empty queue, cancelled slow queue, invalid session, and clean exit. No live editor or certified external clients were used.

I12 additional local verification on 2027-01-01 used Node 24.14.1 and the official `@modelcontextprotocol/sdk` 1.32.3 client against the reduced local stdio server. The `mcp.mjs` workflow passed with a private synthetic `TeamAPI` under `/usr/bin/python3` 3.9 after the server was fixed to respond with protocol version 2025-06-18 to a differing well formed date offer. Lifecycle reference https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle. No new runtime dependencies were added. No editor or hosted certification is claimed.

I13 additional local verification on 2027-01-01 used Node 24.14.1 and the `@agentclientprotocol/sdk` 2.16.1 stable v1 client for ACP against the reduced local stdio server. The `acp.mjs` workflow passed with a private synthetic `TeamAPI` under `/usr/bin/python3` 3.9 after the ACP test notification context was corrected. SDK reference https://github.com/agentclientprotocol/typescript-sdk. No new runtime dependencies were added. No editor or hosted certification is claimed.

Five local tests per interpreter passed for each adapter on Python 3.9 and 3.15 with injected transports. I02 covered signed synthetic changes, authorization, duplicate event, edit, consumed status decision, independent workspace, and local `TeamAPI` jobs. I03 covered two boards and tenants, pending response, expiration, rejection of bare choices, conflict, and restart. No external certification is claimed.

The disposable `github-test.py` executed eight local checks under Python 3.9 and 3.15 with a real temporary `TeamAPI` backed by `TeamBackend`, a fake GitHub REST transport, and signed synthetic webhooks. Entry points exercised were `GitHubConnector.handle_issue`, `deliver_pull_request`, `reconcile_delivery`, and `handle_pull_request`. Cases covered issue queuing and deduplication, signature and scope denial, TeamAPI authorization denial, PR approval denial, lost POST response reconciliation across restart with no repost, mismatched head uncertainty, stale branch failure, and merge/revert callback recording.

### Terminal Vim integration

The terminal integration is manual and source-only. A trusted project-root cwd is required. From trusted Vim configuration and editor events, source `tools/sdk/terminal.vim`, set `g:agent_terminal_path` to an absolute canonical trusted immutable single-link executable regular file outside the project, then run the `AgentTerminal` command. `AgentTerminalStop` requests termination. `AgentTerminalRevoke` removes the path and requests termination. Exit the program then use `close` or `bdelete!` to close the buffer. It requires Vim 9.1 with `+terminal`, `+job`, and `+channel`. This is terminal only. Hardlink verification is unavailable. Non-ASCII paths may be refused conservatively. There is no security guarantee against aliases or concurrent substitution. Stop and revoke are requests only. Grant expiry is checked at admission only with no background timer. Retries return without a duplicate live job when executable and canonical cwd match. Other editors remain pending. No external certification is claimed.

Set the optional grant only from trusted Vim configuration and events. Without the grant the manual path applies. The grant must have exactly `version`, `expires_at`, `cwd`, and `executable`. `version` must be 1 and `expires_at` must be a future integer Unix time. The grant is checked at admission only and must match the configured executable and canonical cwd.

```vim
let g:agent_terminal_grant = {
  \ 'version': 1,
  \ 'expires_at': localtime() + 60,
  \ 'cwd': resolve(simplify(fnamemodify(getcwd(), ':p'))),
  \ 'executable': resolve(simplify(fnamemodify(g:agent_terminal_path, ':p')))
  \ }
```

Local development proof at component `bb83369b` and core `4ce3fdee` covers six live PTY suites on Vim 9.1.1752 Darwin25.3.0 arm64 with empty `HOME`, profile PA0, base binary sha256 `919b782e`, and `tools/sdk/terminal.vim` sha256 `e25475d6`. Evidence issued 1798790575 and expires 1798819375, an eight-hour window. The 23 refusals include 12 admission variants. Acceptance is local-only. See [evidence](vim-evidence.json) and [review](vim-review.json).

## Certification

Use the conformance registry. Each exact platform version requires independently certified live evidence before advertising support. Registry review and replay do not replace platform evidence. MCP stdio support remains pending external certification and certified client evidence.

## Matrix

| Adapter | Status |
|---|---|
| I01 | Private GitHub REST fixture on Darwin arm64 with gh 2.106.0. One PR recovered after a lost 201 response. Locally signed events only. No GitHub App delivery claim. [Evidence](github-rest-evidence.json) and [independent review](github-rest-review.json). |
| I02 | Local interoperability verified with synthetic identities, external certification pending. No live provider execution. |
| I03 | Local development checkpoint b770dfa with real @vercel/board 0.89.0 on Node 24.14.1 and Python 3.9.6 Darwin arm64. 31 unit checks plus four executions covered actual board normal and cancellation paths with synthetic local admin and coordinator plus two execution controls. Local in-process authenticated fetch replies and separate in-memory stores. Exact root and last ID pagination. Version negatives are local event envelope and package pin only. No GitHub or hosted HTTPS. Eight-hour expiry. See [evidence](board-evidence.json) and [review](board-review.json). External certification pending. |
| I05 | Local development conformance approved at revision `37aec3ec5384bf92d64a15416a76af4c8f9188c1` with Node 24.14.1 and `@ai-sdk/harness` 2.0.17. External certification pending. Hosted and editor releases pending. See [evidence](harness-evidence.json) and [review](harness-review.json). |
| I06 | Narrow local development approval at 3ba5e3e only for the two-file JSON subset. [evidence](factory-spec-evidence.json), [review](factory-spec-review.json) |
| I07 | Local in-memory development checkpoint at f96614b with @vercel/factory 0.0.59. External queue ownership, real Python worker, invocation, refusal, cancellation and results. Eight-hour window. See [evidence](agent-factory-evidence.json) and [review](agent-factory-review.json). No hosted or durable certification. |
| I08 | SQLite mirror of two synthetic issue identities 8 local checks, no hosted write. External certification pending. |
| I09 | Python 3.9.6 and 3.15.2 local stdio clients against real Service verified. See local control evidence. External certification pending. |
| I10 | Node 24.14.1 local stdio client against real Service verified. See local control evidence. External certification pending. |
| I11 | Apple clang 21.0.0 C11 POSIX callback mutations only against real Service verified. Host reads history. See local control evidence. External certification pending. |
| I12 MCP v2025-06-18 stdio subset | Local development conformance approved at revision 25e2079 with Node 24.14.1 official MCP SDK 1.32.3. Hosted and editor releases pending. See [evidence](rpc-evidence.json) and [review](rpc-review.json). |
| I13 ACP v1 stdio subset | Local development conformance approved at revision 25e2079 with Node 24.14.1 ACP SDK 2.16.1 stable v1. Hosted and editor releases pending. See [evidence](rpc-evidence.json) and [review](rpc-review.json). |
| I14 | Local development conformance approved for Vim terminal integration only. Eight-hour evidence window. See [evidence](vim-evidence.json) and [review](vim-review.json). Other editors pending. External certification pending. |
| R03 | Local standalone technical conformance only for single-process SHA-256 at revision `8c98809` with Docker 28.3.3 on Darwin arm64 and pinned cached Alpine 3.22 only. No release, installed profile, generic descendants, or external target. External certification pending. See [evidence](docker-evidence.json) and [review](docker-review.json). |
| R04 | Live fixed digest using @vercel/sandbox 5.4.1 and Node 24.14.1 with 30 seconds for cleanup. The previous 12-second trial returned uncertain. No general runner or deployment approval. [Evidence](vercel-sandbox-evidence.json) and [independent review](vercel-sandbox-review.json). |
| R07 | ssh-digest manual-local-only synthetic-offline-v1 conformance, exact snapshot-digest-v1 command on synthetic bytes via one-use 127.0.0.1 relay to OpenSSH 10.0p2 endpoint for Python 3.9 and 3.15, no host remote login, no general remote support. [evidence](ssh-evidence.json) [review](ssh-review.json) |
| R08 | Local manual verification only for `vm-digest` at component `da6b4bac6734f41a50801a9ce25ab7c410396755` and core `4ce3fdeeba74d046f669ed2a2c077f839117f0af` on Darwin25.3.0 arm64 using synthetic `snapshot-digest-v1` data. Certification applies only to this exact local evidence under manual review. No installed PT0, release, cloud, hardware attestation or general VM certification is claimed. See [evidence](vm-evidence.json) and [review](vm-review.json). External certification pending. |
| R09 | Offline K3s v1.33.12+k3s1 with kubectl v1.32.2. Manual local synthetic digest only at ca54f31 using a disposable guest. [evidence](kubernetes-evidence.json) [review](kubernetes-review.json). External certification pending. |
| R10 | R10 tested 30 cases per Python 3.9 and 3.15, including original 12 and 18 additional cases. Separate optional Worker reference at d60d925 has 20 injected Node lifecycle checks including cancellation during teardown and bounded retry. No hosted exercise. External certification pending. |

Pending entries have no live evidence. Remote identifier mapping is not assumed without supplied data.

## Optional interop adapters

`harness.ts` exports `createControlHarness` for opt-in host control. Hosts must supply live authorization, dispatch, validation, and process wiring. It accepts one bounded printable ASCII prompt command and refuses multiple pending prompts. Admission outcome is unknown when uncertain and is never automatically replayed. Typechecked with TS5.9.3 `--strict --skipLibCheck` against npm `@ai-sdk/harness` 2.0.17 declarations. Local development conformance approved at revision `37aec3ec5384bf92d64a15416a76af4c8f9188c1` and core `3dbeff0e32ea4501d015ad0558244b41d4cb17ff` with Node 24.14.1. Registry replay and independent security review verified approval. Six unbound preaborts reached dispatcher despite `generate` rejecting. Zero of six bound preaborts reached dispatcher. Bind the signal to both adapter and `generate`. External certification pending. See [evidence](harness-evidence.json) and [review](harness-review.json). See [migration guidance for the harness declaration](https://ai-sdk.dev/docs/ai-sdk-harnesses/migrating-from-v1-to-v2).

`factory_spec.py` exports `validate_local_tree(files)`, which returns an `Attestation` without disk reads. It accepts exactly two raw-file entries, `factory.yaml` and `workers/<worker>/worker.md`. Root JSON is one line with optional final LF, no escapes, no duplicate keys, exact keys, `schemaVersion` 0.2.0, one repository, and ASCII slugs. Root and worker limits are 4096 and 65536 bytes. Worker frontmatter MUST be exactly compact `{"workerRole":"foreman"}` flanked by LF lines `---` with nonblank printable ASCII body. The body is never executed. Digest covers exact paths and raw bytes in sorted order with domain separation and length prefixes. HostHandoff revalidates every command. The host must verify archive provenance, the exact selection, signature and expiry. Reject links and duplicate paths before building the snapshot. No full YAML or filesystem support. See [specification](https://github.com/warpdotdev/open-factory-spec/blob/131a6e04ef01c287967a0470a55a9cf48b05b907/SPEC.md).

`external_worker.py` is a generic process fallback. Hosts must supply `authorize`, `claim`, `cancel`, `resolve`, `verify`, and `publish_if_live` with race-safe behavior and no identity replay. Raw result bytes stay in process. See [agent factory guide](https://github.com/vercel/board/blob/main/packages/board/docs/03-guides/05-agent-factory.md).

Generic external worker fallback integration validates the same v1 record schema for direct `run(record, host)` calls and for a single LF JSON frame through `main`. The host `authorize(identity)` check must be a repeatable live check. Execution rechecks authorization before reading source, editing, passing raw data to the verifier and publishing. A late denial returns `failed` with best-effort cancellation. The host owns atomic `publish_if_live`, serializes revocation and must avoid duplicate effects on ambiguous results. This integration does not imply native worker certification.

### Local Agent Factory worker

Local development targets `@vercel/factory` [0.0.59](https://www.npmjs.com/package/%40vercel/factory/v/0.0.59) with Node 24.14.1, Zod 4.4.3, and the in-memory driver. The optional ESM `tools/sdk/factory.mjs` has no imports. Use `@vercel/factory/workflows`, `dispatchTask` from `@vercel/factory/execution`, and `createStores` from `@vercel/factory/storage` with registered strict schemas.

`factoryWorker({stores,dispatchTask,owner,project,authorize,exchange})` returns a frozen object with async `run(taskId,attempt)` and `cancel(taskId,attempt)`. The `owner` value is a trusted opaque queue instance ID. `project` is one repo ID. `authorize` gates dispatch and exchange and separately permits cancellation. Dispatch owns admission. Launch derives the handle without IO. Exchange occurs only after handle persistence and canonical running reread.

Worker protocol v1 sends `{v:1,external_owner,project,job:task.id,revision:attempt,correlation:"factory-task:<taskId>:<attempt>",action:"execute",reference}`. Cancel replaces `action` and omits `reference`. The trusted caller supplies bounded `exchange`. The canonical response is at most 512 bytes of ASCII compact JSON with one final LF. Its key order is `v,status,digest`. Include `digest` only when `status:"ok"`.

Workflow `bounded-edit` version 1 has exact input `{reference}` and output `{digest}`. Route `external-worker` version 1 records execution provider and correlation. Direct execution of `external_worker.py` is denied. A trusted bootstrap imports `main(host)`.

Recheck authority after success and before completion. Authorization is not atomic with SDK dispatch or completion. Use the authoritative host publication fence, verifier, idempotent receipts, atomic revocation and claim, scope and task checks, and expiration. Effects stay in private staging until canonical completion. Replay cancellation only for a matching canonical cancelled task. Ambiguous execute may remain running. Reread canonical state before recovery. Do not blindly retry. The host remains responsible for verifying the result and atomic claim and for checking live permissions at final publication. The host retains queue ownership.

## I09 to I11 local control evidence

Local development only at commit c9b0a82 on Darwin 25.3.0 arm64. Actual local stdio clients exercised a real Service on Python 3.9.6 and 3.15.2, Node 24.14.1, and Apple clang 21.0.0 C11. Independent DeepSeek role reviews of specific proof IDs used OpenRouter approved local development only. Human or external certification remains pending. No hosted claim or authority to release. See [review](sdk-review.json) and [checks](sdk-evidence.json). Evidence timestamps, where present, are Unix seconds.

Reproduction uses a temporary private service root with random credentials, an isolated operator project, and a coordinator as queue owner. First create, kill the client after processing but before receipt, reopen the service, then retry twice with the same idempotency key to yield one receipt. Cancel rev1. Actual follow runs only for Python and Node. C performs POSIX callback mutations only and the host reads history.

Cases cover wrong tenant and project, reader denial, revoked token, and 50ms real expiry enforced only in host transport. Malformed input and unsupported version are checked at boundary and per client. Registry replay is checked with different version and expiry. No automatic inheritance.

## I12 to I13 local control evidence

Local development only at revision `25e2079002fc8d6f385bd71e01e9e0cf5c9089af` and core `1df50d46636f4f0cc4113fadcf761c4cdcbb3940` on Darwin 25.3.0 arm64. Evidence issued 1798773708 and expires 1798802508. Timestamps are Unix seconds. Node 24.14.1 exercised the reduced local stdio servers with official `@modelcontextprotocol/sdk` 1.32.3 for I12 and `@agentclientprotocol/sdk` 2.16.1 stable v1 for I13 against a real Service coordinator with private synthetic jobs. Independent DeepSeek role reviews for I12 security and I13 custody used OpenRouter for local development only. See [evidence](rpc-evidence.json) and [review](rpc-review.json).

Linked evidence and review bind revision and core, issuance, OS, and listed file digests. I12 covers invoke, denial, retry deduplication, job cancellation, revocation, host TTL expiry, recovery, and isolation. I13 covers invoke, restart receipt replay, follow, job cancellation, denial, revocation, expiry, and wrong-project isolation. Official client coverage does not exercise every I12 tool or notification cancellation. Local development only. Hosted and editor release validation remain pending. No network, shell, or production claim is made.

### Local control bridge cancellation

Local fixtures use `@ai-sdk/harness` 2.0.17. Create one fresh control adapter and HarnessAgent per independently cancelled request. No network or persistence. Use local fixtures only. Hosted support is not provided.

```ts
const signal = requestSignal
const harness = createControlHarness({
  queueOwner: owner, project, dispatcher, signal
})
const agent = new HarnessAgent({
  harness, getSandboxSession: async () => { throw new Error("sandbox forbidden") }
})
const session = await agent.createSession({ sandboxId })
const result = await agent.generate({ session, prompt, abortSignal: signal })
```

Caller supplies prompt, requestSignal, sandboxId, owner, project and an authorized dispatcher bound to that owner and project. Dispatcher must handle commands after admission and treat an uncertain response as possibly applied, without automatic retry.

### Current merge state

The host must provide an authentic immutable ledger and a trusted independent read-only verifier that checks lineage and freshness. `reconcile_merge(key, verify)` reads only. `verify` receives `iid`, `{"id": rid, "owner": owner, "name": name}`, `dict(result)`. It must return exactly `project_id`, `job_id`, `pr_number`, `merge_commit_sha`, `head_sha`, `reverted`. Identity must match. Reverted with `head_sha == merge_sha` is rejected. Success returns `key`, `state` as `verified`, and those fields. The verdict is ephemeral and never persisted. Missing rows, invalid or mismatched evidence, and verifier errors return `state` as `indeterminate`. Actual synthetic Git covers local squash, revert, and revert of revert at tip by tree equality. Later commits are not handled. No hosted calls occur.

## Issue delivery recovery

Before reconcile_edit or reconcile, stop workers and confirm quiescence.

`observe(job_id,expected_revision,issue_id,target_version,change_id)` returns a strictly newer int or `False`. `reconcile_update(intent)` returns a dict with `applied` bool and `revision` required when applied is true.

Negative outcomes differ. For the issue adapter, `observe` returning `False` is authoritative no effect. It releases the incomplete seen reservation, keeps decision zero, leaves issue version and job revision intact, and permits retry. For the mirror, a negative reconcile result is terminal and recorded under the same intent key as failed.

Unknown callback results fail closed and remain uncertain. They do not permit canonical progress or automatic retry.

Legacy upgrades are additive. Existing incomplete reservations remain closed until explicit recovery. Unpinned legacy records receive defaults and do not gain authority or automatic replay. New columns and tables are added in place. Migration rewrites no existing binding or link.

Upgrade only with one writer version. Quiesce and stop old writers, migrate the local database, start one new writer, then allow traffic. Never run mixed versions against one database. Keep unresolved reservations and uncertain intents closed until resolved. These modules make no hosted service or provider durability claims.
