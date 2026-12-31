# Supervised headless requests

F02 translates a single [native ask stream](../../tools/sdk/README.md) into a process observation. The ordinary SDK and executable are unchanged. Import `ask` from `tools.factory.process` on Python 3.9 or newer.

```python
outcome = await ask(launch, binary, objective, steps=3, seconds=30,
                    schema=schema_path, check_value=matches_catalog,
                    on_progress=progress)
```

The trusted coordinator supplies the absolute executable and optional schema paths. It pairs a schema with a synchronous, bounded predicate over the parsed JSON value. Return exactly `True` only for the permitted shape, field names, types and values. JSON decimals arrive as `Decimal`. A typed result can still contain an invented answer. Check intent against independently authorized inputs before acting. An ambiguous result ends the read-only attempt and goes through the decision protocol.

## Process boundary

`launch(argv)` must be an async context manager. It supplies an isolated, supervised child with an asyncio stdin writer, stdout reader limited to 65,536 bytes and awaitable `wait()`. Discard stderr or drain it privately with a hard bound. Pass arguments directly, never through a shell. Use an ephemeral profile, explicit environment, trusted schema, minimal working tree, no direct provider access and no inherited credentials. Require independently enforced resource and access controls before launch. The context must retire the entire attempt on every exit, including malformed output, task cancellation and exceptions. Quarantine if destruction cannot be verified. Launcher and cleanup errors propagate. There is no unrestricted fallback.

The adapter writes up to 65,536 UTF-8 prompt bytes and closes stdin. It fixes `--json-stream --no-save --mode ask`, positive step and time limits, optional `--schema` and the final `-`. A host timeout also bounds the exchange. The launcher separately bounds setup and cleanup. CLI flags alone cannot enforce read-only execution, network isolation or an inference budget.

Each native frame has a 65,536-byte limit with 4 MiB total stdout. The adapter shares the [v1](protocol.md) depth, punctuation and duplicate-key guards. Native records have decimal costs and their own unversioned vocabulary, so the v1 envelope decoder would reject them. Allow additive fields and ignore unknown progress kinds between start and result. The synchronous `progress(kind, ok)` callback receives only `start`, `text`, `tool_start` or `tool_end` and a boolean only for tool completion. Never use text, labels or error strings to approve an action.

## Outcomes

Require exactly one matching start and terminal result, clean EOF and a consistent process exit. Persist only approved, sanitized projections in coordinator events. The raw typed value stays local pending validation.

| Status | Meaning |
| --- | --- |
| `typed`, `completed` | The process succeeded. Only `typed` exposes the checked `value`. Independent verification still decides product success. |
| `denied`, `detached` | The structured decline count was positive or the CLI indicated surviving work. Withhold the value even on exit zero. Review scope or isolation. |
| `invalid_schema` | Native exit 6, missing value or failed independent shape check. |
| `signal`, `cancelled` | A negative process return code identifies a signal. Native exit 130 reports interruption. Python task cancellation propagates through context teardown. |
| `no_result`, `truncated`, `invalid_stream`, `incompatible` | Early exit, incomplete frame, malformed sequence or inconsistent result. No product conclusion. |
| `usage`, `step_limit`, `cost_limit`, `timeout`, `output_limit`, `indeterminate` | Input, resource or unclassified failure. A generic native failure carries no reliable permission reason. |

`returncode` is absent on early adapter stops. For `reported`, `estimated` or `partial`, compare decimal dollars with integer `usage.cost` before exposing `cost_microusd`. Missing prices remain `unknown` with no amount, including a native zero placeholder. A partial amount covers only known charges. Keep the mediator's reservations until reconciliation. Each schema repair, retry and discarded call needs its own prior authorization.

## Development observation

On macOS arm64 with the packed 337,960-byte baseline and Python 3.15.2, a loopback-only scripted gateway exercised the actual process. An attempted write outside the workspace was denied. The native result still returned exit zero plus a schema-valid answer. The adapter reported `denied`, one decline, no value and a partial amount. Missing prices produced `unknown`. Three malformed answers exhausted schema repair with exit 6. A valid request issued one call and returned the checked `needs_input` value. Eleven additional single-call runs took a median 9.21 ms and nearest-rank p95 13.55 ms from launch through cleanup. These times include the local mock. No external inference occurred. This observation covers the adapter only. It cannot certify isolation, provider costs or model behavior.
