# Provider integration: verification record

This record covers the provider/auth implementation on `feat/multi-provider-auth`.
The user subsequently confirmed end-to-end operation; the automated evidence
below uses synthetic credentials and local fixtures.

## Verified locally (Linux x86_64)

- Blood 0.0.20 type/ownership check and 34 Blood tests.
- Optimized, self-unpacking production build: 255,040 bytes, below the existing 300,000-byte
  size limit. The std-graft checksum remains enforced; its change was audited
  against a clean baseline, with unchanged result layouts.
- Existing smoke test: actual headless and terminal agent sessions, file write,
  shell execution, tool-result ordering, streamed reply, and clean exit.
- Thirteen provider end-to-end scenarios against the production binary:
  gateway regression; eight Chat Completions providers/custom endpoints;
  native Anthropic, Gemini and Responses tool loops; signed Gemini function-call
  replay and saved-session resume; key isolation; missing-key and invalid-URL
  rejection; 401, bounded 429 retries, truncated streams; saved-key login/logout;
  TUI switching, `/new`, environment-key logout, and non-persistence of temporary
  model/endpoint overrides; environment-key alias precedence over saved keys.
- Native OAuth self-tests, including ASan/UBSan: PKCE standard vector, pending,
  denied, expired and malformed responses, failed exchange, cache permissions,
  lock-symlink rejection, token rotation, timeout, and local logout.
- Whole-CLI OAuth fixture: login, `0600` cache, Codex-format inference, expiry,
  refreshed/rotated credentials, second inference, logout, and denied use after logout.

## Guided connection wizard proof (current implementation)

The actual CLI and TUI are driven through Python standard-library PTYs, with
synthetic credentials, isolated homes, and local HTTP fixtures. The wizard
suite has 23 tests (including parameterized cases). The production run skips
three OAuth-specific tests; all 23 run with the fixture-only binary.

The assertions cover provider/method selection, Back and cancellation, hidden
secrets, terminal restoration, successful checks, rejected credentials and retry,
unsupported endpoints, truncated replies, a 15-second check timeout, explicit
unverified saving, model selection, private persisted files, failed-save rollback, and the next
inference's credential and model. OAuth cases cover CLI and TUI approval,
denial, expiry, in-flight exchange cancellation, credential staging, and TUI
logout. Native auth tests additionally wait for a cancelled worker to finish
and prove that its late result cannot be committed over the old credentials.
The fixtures also prove that an existing group-writable typ0 directory is
secured before OAuth starts.

These tests caught terminal restoration and truncated-response acceptance bugs
during implementation. No live provider credentials are used.

## Endpoint model discovery

The login picker, TUI `/models`, and CLI `models` share a bounded catalog
loader. Tests cover server-supplied IDs, native ChatGPT display names and visible
slugs, pagination, explicit refresh, local filtering, malformed catalog errors,
labelled session-cache fallback, and rejection of credential header injection
before network access. Custom endpoint tests cover endpoint → optional key → server model selection
and first inference in both CLI and TUI, rejected keys, cancellation, empty
catalogs, and endpoints without discovery. No live OpenAI model catalog was queried with user
credentials. Codex discovery is fixture-tested on typ0's existing backend route.

## Earlier connected-browser proof

The actual fixture-built CLI printed a device authorization URL and fake code.
I opened that local URL in the existing connected browser, entered the synthetic
code, and clicked **Approve fake login**. The browser showed **Fake login
approved**, with a successful HTTP 200 POST.

The CLI then completed sign-in and passed the subsequent cache/inference/refresh/
logout checks: one authorization-code exchange, one refresh, two inference
requests, and twenty-three pending polls before browser approval. These are
observations of a local issuer fixture, **not a real OpenAI login**.

## Reproduce

```sh
blood check
blood test
tools/build.sh
cc -o build/smoke tools/ci/smoke.c
build/smoke build/typ0
python3 tools/ci/provider_e2e.py --binary build/typ0
python3 tools/ci/connect_cli_e2e.py build/typ0
bash tools/ci/test-auth.sh
```

For browser-driven local approval, use the fixture binary produced by
`test-auth.sh`:

```sh
python3 tools/ci/oauth_e2e.py --binary build/typ0-auth-fixture --manual
```

`test-auth.sh` also runs all guided-wizard tests with `--oauth` against the
separately built fixture binary.

Open the printed local URL and enter only the printed **fake** code. The issuer
override is compiled only into this separately named fixture binary. Never
install that binary as typ0; the production build fixes the OAuth issuer.

## Not verified

- Live paid-provider inference, live ChatGPT approval, subscription entitlement,
  or current third-party-client access policy.
- macOS, Linux arm64, or distribution-container execution on this machine.
  The existing CI matrix was extended but has not been run remotely.
- Gemini signatures on text parts; only signed function-call parts are retained.

The dedicated interactive-terminal MCP was unavailable because its configured
executable was missing. The existing C smoke test and Python standard-library
PTY regression exercised the TUI instead; the OAuth browser interaction above
was performed through the connected browser.
