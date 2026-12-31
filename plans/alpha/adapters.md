# v1 Development Interoperability

Scope local evidence only. No external account, provider execution, published package, or end to end work execution claim.

## Roles

Existing native wrappers only launch one CLI ask request. TeamAPI provides role checks and a real local backend. The host handles authentication. TeamAPI methods `request`, `pending`, `acknowledge`, `admin_revoke`, `admin_purge`, and `admin_delete` are documented in `team.md`.

Additional control clients are transport adapters. The Python client is stateless. The TypeScript Node client is stateful per job cursor. The C control SDK in `tools/sdk/agent.h` is strict C99 POSIX and compiled with `-Wall -Wextra -Werror`. The C client delegates reply validation to the host transport callback. Callers supply transport through injection. Clients do not authenticate or retry. Clients do not execute work.

Python API import `tools.sdk.control.ControlClient` requires checkout. `control.py` imports `json` and `protocol` from `..factory`. `ControlClient` exposes `create`, `cancel`, `pause`, `resume`, `retry`, `answer`, `approve_publication`, `revoke`, `get`, and `follow`. `FollowPage` is immutable. Follow page limit is 512 events.

TypeScript API import `./control.ts`. `events.ts` requires Node 24 with `--experimental-transform-types`. `control.ts` imports `Cursor` and `ProtocolError`, plus type `FactoryEvent`, from `events.ts`. `ControlClient` exposes async `create`, `cancel`, and `follow`. Limits are 65536 byte control line, 128 event page, and 8192 character text. IDs, allowlists, and actions are validated locally.

## Local Evidence

Executed with Python 3.9 and 3.15, plus Node 24.14.1 with `--experimental-transform-types`. Cases covered local `TeamAPI` invocation, create, cancel, receipt deduplication, malformed replies, authorization denial, and journal cursor follow, using a disposable authenticated project backend and test coordinator producing `job.accepted` and `job.closed`. Rejected cases covered invalid IDs, invalid version, tiny buffer, revision overflow, and non-ASCII input. A real three frame stream covered create, replay, and cancel through Python 3.9 and 3.15 `TeamAPI`, checked journal, and distinct final receipt. No results beyond these local cases are asserted.

## Certification

Use the conformance registry. Each exact platform version requires independently certified live evidence before advertising support. Registry review and replay do not replace platform evidence.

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
| I12 | Pending |
| I13 | Pending |
| I14 | Pending |
| R03 | Pending |
| R04 | Pending |
| R07 | Pending |
| R08 | Pending |
| R09 | Pending |
| R10 | Pending |

Pending entries have no live evidence. Remote identifier mapping is not assumed without supplied data.
