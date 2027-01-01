# v1 Development Interoperability

Scope local evidence only. No external account, provider execution, published package, or end to end work execution claim.

## Roles

Existing native wrappers only launch one CLI ask request. TeamAPI provides role checks and a real local backend. The host handles authentication. TeamAPI methods `request`, `pending`, `acknowledge`, `admin_revoke`, `admin_purge`, and `admin_delete` are documented in `team.md`.

Additional control clients are transport adapters. The Python client is stateless. The TypeScript Node client is stateful per job cursor. The C control SDK in `tools/sdk/agent.h` is strict C99 POSIX and compiled with `-Wall -Wextra -Werror`. The C client delegates reply validation to the host transport callback. Callers supply transport through injection. Clients do not authenticate or retry. Clients do not execute work.

Python API import `tools.sdk.control.ControlClient` requires checkout. `control.py` imports `json` and `protocol` from `..factory`. `ControlClient` exposes `create`, `cancel`, `pause`, `resume`, `retry`, `answer`, `approve_publication`, `revoke`, `get`, and `follow`. `FollowPage` is immutable. Follow page limit is 512 events.

TypeScript API import `./control.ts`. `events.ts` requires Node 24 with `--experimental-transform-types`. `control.ts` imports `Cursor` and `ProtocolError`, plus type `FactoryEvent`, from `events.ts`. `ControlClient` exposes async `create`, `cancel`, and `follow`. Limits are 65536 byte control line, 128 event page, and 8192 character text. IDs, allowlists, and actions are validated locally.

## Local MCP stdio subset

`tools.sdk.mcp` provides an optional reduced MCP v2025-06-18 stdio server for a trusted local `Monitor`. Entrypoints are limited to `serve(monitor)` and `serve_async(monitor)` with a callable `monitor`. Transport is LF-delimited JSON-RPC 2.0 on stdio. Supported requests are `initialize`, `ping`, `tools/list`, and `tools/call`. Supported notifications are `notifications/initialized` and `notifications/cancelled`. Advertising is limited to `{"tools": {}}` and fixed tools `get`, `follow`, `delegate`, `cancel`, and `answer`.

Limits are 32 KiB lines, 1024 command bytes, 4 in-flight requests, one session, one serialized monitor worker, and 3500 text characters. `get` reads one project-scoped authorized queue page snapshot. No identity or authority comes from MCP input. `initialize` is not cancellable. `notifications/cancelled` stops only the wait for an in-flight stdio response. It does not cancel durable job work. Use the `cancel` tool for durable job cancellation. A synchronous `monitor` call is not interrupted by request cancellation and keeps the single worker occupied until done.

Unsupported are prompts, resources, sampling, roots, logging, progress, batching, server-initiated requests, and capabilities beyond tools. No network or shell is provided. Integration is local stdio only. No live editor and no certified MCP clients are claimed.

## Local Evidence

Executed with Python 3.9 and 3.15, plus Node 24.14.1 with `--experimental-transform-types`. Cases covered local `TeamAPI` invocation, create, cancel, receipt deduplication, malformed replies, authorization denial, and journal cursor follow, using a disposable authenticated project backend and test coordinator producing `job.accepted` and `job.closed`. Rejected cases covered invalid IDs, invalid version, tiny buffer, revision overflow, and non-ASCII input. A real three frame stream covered create, replay, and cancel through Python 3.9 and 3.15 `TeamAPI`, checked journal, and distinct final receipt. No results beyond these local cases are asserted.

The disposable `mcpcheck.py` executed two checks on Python 3.9 and 3.15. Both succeeded with temporary `TeamBackend`, a test coordinator, and synthetic identities. Cases included MCP initialization gating, `ping`, `tools/list`, parse errors, duplicate JSON keys, invalid tool arguments, delegate, follow, cancel, receipt deduplication, `get` pagination, cancelled slow `get`, worker completion, and clean exit. No live editor or certified clients were used.

## Certification

Use the conformance registry. Each exact platform version requires independently certified live evidence before advertising support. Registry review and replay do not replace platform evidence. MCP stdio support remains pending external certification and certified client evidence.

## Matrix

| Adapter | Status |
|---|---|
| I01 | Pending |
| I02 | Pending |
| I03 | Pending |
| I05 | Pending |
| I06 | Pending |
| I07 | Pending |
| I08 | Pending |
| I09 | Local interoperability verified, independent certification pending |
| I10 | Local interoperability verified, independent certification pending |
| I11 | Local interoperability verified, independent certification pending |
| I13 | Pending |
| I14 | Pending |
| I12 MCP v2025-06-18 stdio subset | Local interoperability verified with synthetic identities, external certification pending. No live editor or certified clients. |
| R03 | Pending |
| R04 | Pending |
| R07 | Pending |
| R08 | Pending |
| R09 | Pending |
| R10 | Pending |

Pending entries have no live evidence. Remote identifier mapping is not assumed without supplied data.
