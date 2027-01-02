# U01 Optional terminal components

The terminal recognizes `/alerts`, `/memory` and `/factory` only when `AGENT_CONTROL` names a non-empty absolute path to a trusted local executable outside the current project. `/control:alerts`, `/control:memory` and `/control:factory` are equivalent component forms. Leave `AGENT_CONTROL` unset or empty to disable the bridge. Never load it from project configuration. The executable must resolve outside the project root, `HOME` must be absolute and the resolved working directory must be valid. Existing commands and skills keep their meanings.

These names are entry points only. The installed helper must provide the requested component. The bridge does not deliver alerts, store memory or perform factory work. When a component name is also a skill name, a bare `/alerts` refuses to choose. Use `/control:alerts` for the component or `/skill:alerts` for the skill. The skill path uses ordinary model and permission handling. The same rule applies to `/memory` and `/factory`. Skills whose names start with `control:` or `skill:` also appear with the `/skill:` prefix while the bridge is enabled.

No component process or probe starts at terminal startup, and no additional storage is added. Typing a slash command while `AGENT_CONTROL` is set does not start the usual provider connection. Headless behavior and public parser signatures are unchanged. A composer text that begins with a component command or `/control:` line while the bridge is enabled is omitted from saved drafts, and component commands bypass composer history.

The composer now applies its history guard after expanding pastes, so `Composer.full` output is checked for last repeat, login lines, and control lines before storage. Unknown `/control:` prefixes are reserved and no longer fall back to skill prompts, while `/skill:control:typo` remains the explicit skill form. Collapsed non-command pastes, recognized by the pasted text label, now skip provider preconnect, trading earlier warming for avoiding preconnect on non-command paste content.

## Trust boundary

An approved absolute helper must resolve to a trusted regular executable with exactly one hard link, and its directory at project depth is compared by identity. Legitimate hardlinked installs are refused, so install the helper standalone outside the project. An external symlink to a trusted file that resolves outside the project is acceptable. The trusted executable and parent directories must be immutable. Concurrent replacement and mount aliases cannot be defended against.

The helper is a trusted local client running as the user. Install the executable, its interpreter and imported modules outside the working tree. The bridge is not a sandbox. Clearing the helper environment does not protect against a compromised installation. The system launcher inherits the parent environment before `/usr/bin/env -i` clears it. The helper cannot rely on ambient provider credentials.

## Local display protocol

One invocation starts one child process with arguments `terminal-v1` and the component name without its slash. The bridge starts `/usr/bin/env -i` with a fixed `PATH` of `/usr/bin:/bin`, `HOME` and the resolved executable as separate arguments. The child starts in `/`. No shell receives command text. The bridge sends no transcript.

All three records are compact UTF-8 JSON with keys in the order shown, one final LF, and at most 4,096 bytes per record including LF.

1. A compatible helper first writes and flushes a capability record on stdout. It must decline unsupported components before requesting project data.

   ```json
   {"v":1,"component":"alerts"}
   ```

2. Only after an exact match does the terminal write a request on stdin. Read one line. Do not wait for EOF. The working directory is resolved and the arguments contain only the trimmed remainder of the slash command.

   ```json
   {"v":1,"cwd":"/work/example","args":"list"}
   ```

3. The helper writes one display response, flushes and closes stdout. The text must be non-empty after trimming. A newline in the text must be escaped. Other C0 and C1 controls, DEL and bidirectional overrides are rejected.

   ```json
   {"v":1,"text":"No active alerts."}
   ```

The display exchange carries no authority. Resolve the trusted project, actor, current policy and version in the helper. Validate every operation under the [component protocol](protocol.md). A line displayed in the terminal cannot establish approval, verified delivery or cancellation. Use reviewed references for sensitive material. Output can remain in terminal scrollback.

One request can be outstanding. If another component command is accepted, the terminal reports that a component is busy. The keyboard remains active. Escape or Ctrl+C at the prompt stops waiting. A session switch or exit closes the transport. The five-second deadline covers the entire exchange. Reject short request writes, malformed, duplicated, truncated or oversized responses. No automatic retry occurs. After interruption, check durable component state before repeating a mutation. The helper must use idempotent control records and commit all effects before it closes stdout.

Child process memory is counted on use. Integration validation is pending.

## Browsing memory versions

`/control:memory list` shows up to eight versions in ASCII order. Follow `Next` e.g. `/control:memory list a07`. It requests IDs strictly after `a07`. Any existing project version ID can be the cursor. Restart from first page if data changes.

Each page needs a separate high grant for `memory_list`. The first reference is `list` and digest input `("list", total, shown)`. Later reference is a cursor ID and input `("list_after", cursor, has_more, shown)`. `shown` is ordered pairs of version ID and display state. `has_more` is boolean. The digest is SHA-256 over sorted compact ASCII JSON.

### Reading version pages in the web console

Use `list ID` in the web console to read one version page. Each page needs its own grant. The console makes no automatic requests. A successful read may show the Next hint for `list VERSION`, but you must run it yourself.

## Checking a recorded edit

Use `/control:memory observe REF` in the experimental PA2 terminal. This manual F0 control covers synthetic registry edits only. It makes no inference or learning claim, performs no writes, and activates no recipe. Outcomes are `Shadow match. No edits.`, `Shadow mismatch. No edits.`, `Shadow unchanged. No edits.`, `Shadow abstained. No edits.`, or `Denied.`

Exact match needs an independent check plus idempotence. Versions use schema registry-v1 and remain shadow. The host rechecks version and grant deadline after comparison. Evidence paths are `memory_evidence.observe[ref]` and `memory_evidence.version[v["version_id"]]`. Base64 uses standard canonical encoding and decodes to 1 to 65536 bytes each. Independent host stamps must bind the verifier and external tests before and after and match.

```python
import base64
import hashlib
import json

e = {
    "version_id": v["version_id"],
    "before": base64.b64encode(before_bytes).decode("ascii"),
    "after": base64.b64encode(after_bytes).decode("ascii"),
    "protected_before": before_stamp,
    "protected_after": after_stamp,
    "name": name,
    "category": category,
    "description": description,
    "visibility": visibility,
    "position": position,
}
payload = json.dumps(
    ("observe", e, v),
    sort_keys=True,
    separators=(",", ":"),
    ensure_ascii=True,
)
digest = hashlib.sha256(payload.encode("ascii")).hexdigest()
grant = dict(
    scope="high",
    purpose="memory_observe",
    actor=actor,
    project=project,
    reference=ref,
    digest=digest,
    expires=expires,
)
```

## Factory decisions

List up to six jobs with `/control:factory queue 0`. Resume with the returned cursor separately for each feed. Costs are recorded to date in millionths USD. The historical event `decision.required waiting_input question a1 r7` is not a live prompt. Send a synthetic yes only if the current trusted coordinator confirms that choice.

For an answer, private config must include `"execution": true`. Use `/control:factory answer job1 7 a1 yes k1` only when confirmed. A pending receipt alone cannot prove execution, so use `/control:factory follow job1 0` to check.

## Inspect a delivered diff in the terminal

Open with `/control:factory diff APPROVAL` alone. Follow the printed continuation using exactly `/control:factory diff APPROVAL INDEX OFFSET HASH`. `INDEX` is a zero-based canonical decimal file index at most 255. `OFFSET` is a byte offset below 1048576. `HASH` is a lowercase 64 hex artifact hash. Each page displays up to 128 bytes per side. The command rechecks the full selected snapshot and delivered revision. Displayed ranges run from the first difference to the end before the common suffix. They are not individual hunks. Use the same live user for every page. The current working tree must match the exact approved base and selected paths. Inspection never executes delivered content.

`diff` is read-only local inspection of a previously delivered change and never approves anything. A grant is always required. The live actor must be authenticated for the same project and match the delivery actor. `cfg` already provides `actor`, `tenant`, `project`, `cwd`, `dev`, `ino`, and `service_root`.

Configure optional `cfg["reviews"]` with exactly the keys `authority`, `store`, `owner`, `epoch`, `entries`. `authority` and `store` are absolute canonical existing DB paths outside the project with dedicated private parents, distinct directories, and distinct file identities. `authority` must be outside `service_root` and backups. `owner` is a protocol ID and `epoch` is a positive protocol integer. `entries` is a nonempty dict of at most 32 approval IDs. Existing configuration size limits also apply. Each entry has exactly the keys `identity`, `artifact_hash`, `paths`, `ignored`, `grant_id`, `valid_from`, `expires_at`. `identity` is ten strings, the first four protocol IDs and the remaining six 64 lowercase hex strings. `artifact_hash` is 64 lowercase hex. `paths` is a nonempty list of at most 256 distinct relative strings with lengths 1..512. `ignored` is a list of at most 64 distinct relative strings with lengths 1..512. `grant_id` is a protocol ID. `valid_from` is a uint and `expires_at` is a positive integer greater than `valid_from`. Keep raw data out of config. Terminal scrollback and process memory can retain rendered pages.

Reads cover at most 8MiB for each base and delivery. Grant limits are `Limits(16777216, 5, 0, 0)`. Use the real `Authority.guard` for authorization. Under that guard, `inspect_change` gets the actor from `contextlib.nullcontext(cfg["actor"])`. A trusted owner explicitly calls `authority.issue(owner,epoch,grant)`. The command never issues a grant or adds implicit authorization. The hash input is the ASCII encoding of `json.dumps` with `ensure_ascii=True` and `separators=(",", ":")` over `["diff", cfg["tenant"], approval, entry["artifact_hash"], entry["identity"], entry["paths"], entry["ignored"]]`. The object ID is the lowercase SHA-256 hex digest of that input.

Standalone construction example from already verified data and optional reviews.

```python
import hashlib
import json

from tools.factory.policy import Grant, Limits, Scope


def build_from_cfg(cfg, approval, entry):
    reviews = cfg.get("reviews")
    if reviews is None:
        raise PermissionError("reviews_required")
    object_id = hashlib.sha256(
        json.dumps(
            [
                "diff",
                cfg["tenant"],
                approval,
                entry["artifact_hash"],
                entry["identity"],
                entry["paths"],
                entry["ignored"],
            ],
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode("ascii")
    ).hexdigest()
    scope = Scope(
        cfg["project"],
        cfg["actor"],
        entry["identity"][2],
        "observe",
        object_id,
        1,
        "local",
    )
    limits = Limits(16777216, 5, 0, 0)
    grant = Grant(
        entry["grant_id"],
        scope,
        reviews["epoch"],
        entry["valid_from"],
        entry["expires_at"],
        limits,
    )
    return scope, limits, grant
```

Checks at opening and at return do not protect against a malicious same user swapping private SQLite files between those checks and restoring the original names. Keep trusted private state outside writable projects, backups, and untrusted processes, and do not store secret data in it.

## Measured explicit control dispatch

With the bridge enabled, explicit `/control:` commands skip project and home skill scanning on submission. Opening the slash menu can still scan. Explicit `/skill:` commands are unchanged. Bare skill collisions still require a choice.

Measured on Darwin arm64 M3 Pro with Blood compiler 0.0.26, packed development variant, 340528 to 339864 bytes. A synthetic interactive PTY test checked the request with 15 alternating pairs in two running processes per case. The first use of a new disposable shell helper took 285 to 311 ms and was excluded. Repeated commands are the timed cases below.

| Case | Metric | Old ms | New ms |
|---|---|---|---|
| 384 synthetic project skills | p50 | 11.693 | 4.730 |
| 384 synthetic project skills | p90 | 14.983 | 6.008 |
| No skills | p50 | 5.622 | 5.240 |
| No skills | p90 | 6.621 | 6.669 |

This does not establish effects on first frame or actual learning latency.
