# Providers and authentication

The agent loop and tools are shared across providers. Adapters translate the
conversation, tool calls, streamed replies, and usage into each API's format.
Vercel AI Gateway remains the default; direct providers do not need a Vercel key.

## Guided connection in the TUI and CLI

Start `typ0`, then enter `/login` or `/connect`. The searchable provider picker
leads to authentication, then model selection, and returns you to chat without
restarting. OpenAI appears once, with **Sign in with ChatGPT** and **API key** as
its two methods. Other providers offer API-key entry. `/login openai` skips the
provider picker.

The standalone CLI uses the same controller and requires an interactive terminal:

```sh
typ0 login
typ0 login openai
typ0 login openai --method key
typ0 login openai --method oauth
```

In the CLI, enter a menu number or name. In the TUI, type to filter and use the
arrow keys and Enter. Keys are masked in both interfaces. Escape goes back, or
cancels a pending network operation; Ctrl+C cancels. OAuth displays its URL and
device code while the app remains responsive. Press `o` to open the browser, or
open the displayed URL manually. There is no need to leave the TUI.

API keys are checked using a provider's authenticated models, key, or credits
endpoint; no paid inference is sent. Rejected keys cannot be saved through the
wizard. If the endpoint is unavailable, times out, or fails to complete, an
explicit **Save without verification** action is available. Custom endpoints use the same authenticated model-list check. A successful credential check does not establish
access to every model.

Until authentication succeeds, cancellation and failures leave the previous
connection intact. OAuth credentials stay in a private staging directory until
commit; cancelled workers cannot overwrite the active token cache. An HTTP job
already in flight may finish before another OAuth attempt can start; Retry
handles the temporary busy message. The owned `~/.typ0` directory is secured to
mode `0700` when OAuth starts, including after prior API-key setup.

For custom endpoints, the wizard asks for the API base URL and then an optional
masked key (Enter skips the key). It does not require a model ID before
discovery. A rejected key keeps the previous connection. An unavailable models
endpoint offers explicit unverified saving followed by manual model entry.

After authentication, typ0 fetches the provider catalog once and displays only
returned choices; it does not insert its bundled default into the inventory.
OpenAI API-key discovery uses `/models` with the API key. The existing ChatGPT
device-login route uses its Codex backend's `/models?client_version=0.178.0`,
with the same bearer token and account header as inference. This is the existing
Codex integration, not the newer public ChatGPT token-sharing flow. Native
catalogs use visible slugs for requests and display names in the picker.

Typing and navigation filter locally. **Refresh models** explicitly fetches a
new catalog; in the inline CLI use `/refresh` at the model prompt. `/models`
and CLI `models` use the same discovery implementation. The TUI model menu also
offers **Refresh models**. OpenAI-style and Gemini pagination are bounded by a
15-second total deadline, 20 pages, and 5,000 model IDs.

On a failed refresh, a successful catalog from this process may be shown with
`cached` labels. This session-only cache is scoped to the provider, endpoint,
account, and credential; it is cleared on identity changes or rejected access.
No catalog or credentials are written to a model-cache file. Empty or malformed
catalogs are reported explicitly. Retry with Refresh, or enter a model ID
manually. No default is advertised as provider-verified availability. A listed
ID alone does not guarantee support for tools or every inference protocol.

Selecting a model saves it for the next run. Escape or Ctrl+C during this final
step keeps the completed connection. Start `typ0` to use it. Environment
provider, endpoint, model, and global key overrides still apply.

## Choose a provider

```sh
typ0 providers
typ0 --provider openai --model gpt-4.1
typ0 --provider anthropic ask "explain this project"
```

`--provider` (or `-p`) overrides `TYP0_PROVIDER`, which overrides the saved
`provider` in `~/.typ0/config.json`. In the TUI, use `/provider <name>` to switch
and save your choice. `/providers` lists providers, and `/model <id>` chooses a
model. Switching providers resets the model and endpoint to that provider's
defaults rather than reusing another provider's endpoint or key.

Use a model actually available to your account. Defaults are starting points,
not guarantees of model access. Gateway and OpenRouter use `creator/model`
identifiers; direct APIs use their own model identifiers.

| Provider | Authentication | Wire API |
| --- | --- | --- |
| `gateway` | `AI_GATEWAY_API_KEY` or `VERCEL_OIDC_TOKEN` | Gateway Chat Completions |
| `openai` | `OPENAI_API_KEY` | Chat Completions |
| `responses` | `OPENAI_API_KEY` | OpenAI Responses |
| `anthropic` | `ANTHROPIC_API_KEY` | Anthropic Messages |
| `google` (alias `gemini`) | `GOOGLE_GENERATIVE_AI_API_KEY`, `GEMINI_API_KEY`, or `GOOGLE_API_KEY` | Gemini streaming GenerateContent |
| `openrouter` | `OPENROUTER_API_KEY` | Chat Completions |
| `groq` | `GROQ_API_KEY` | Chat Completions |
| `deepseek` | `DEEPSEEK_API_KEY` | Chat Completions |
| `mistral` | `MISTRAL_API_KEY` | Chat Completions |
| `together` | `TOGETHER_API_KEY` | Chat Completions |
| `xai` (alias `x-ai`) | `XAI_API_KEY` | Chat Completions |
| `custom` (alias `openai-compatible`) | `TYP0_API_KEY`, optional for local servers | Chat Completions |
| `codex` (alias `chatgpt`) | ChatGPT OAuth | Codex Responses |

## API keys

Prefer a provider's environment variable:

```sh
export OPENAI_API_KEY='your-key'
typ0 --provider openai ask "summarize this project"
```

Alternatively, `typ0 login openai --method key` prompts for a masked key and checks it before activation. The optional
`typ0 login openai <key>` form is useful for compatibility but exposes the key
to your shell history and process argument list; avoid it for real credentials.
The legacy `typ0 login <key>` form still works with the default gateway setup.

Keys are stored separately under `~/.typ0/providers/<provider>.json` with mode
`0600`, using atomic writes. The old `api_key` in `~/.typ0/config.json` is treated
as a **gateway-only** credential. Selecting a different provider never imports
the gateway key or Vercel token.

For the selected API-key provider, precedence is:

1. `TYP0_API_KEY` (an explicit override for the selected provider).
2. A saved key explicitly selected by the connection wizard (`prefer_saved_key`).
3. That provider's environment variable, then its saved key for legacy logins.
4. The legacy top-level key, only for the gateway.

`typ0 logout openai` removes the saved OpenAI credential only. It cannot unset
environment variables in your shell. `openai` and `responses` share the standard
OpenAI environment variable but have separate saved credential entries.

## ChatGPT sign-in

```sh
typ0 login codex
typ0 --provider codex ask "explain this project"
typ0 logout codex
```

ChatGPT subscription access is separate from OpenAI Platform API-key billing.
Sign-in requires an eligible account/workspace with Codex access. Follow the
authorization instructions printed by the login command; never approve a
device code or login you did not initiate.

Tokens are kept in a private typ0-owned cache, not in project files. The agent
refreshes expiring credentials before requests. API keys and gateway tokens
are not used as substitutes for ChatGPT sign-in, and typ0 does not silently
read or modify another application's Codex credentials.

On Linux, device sign-in also needs OpenSSL's `libcrypto` (3 or 1.1) for the
standard PKCE challenge check. macOS uses system CommonCrypto. Direct API-key
providers do not use this dependency. Logout removes the local cache; it does
not revoke the session remotely.

This integration follows the authentication protocol used by the official
[Codex client](https://developers.openai.com/codex/auth/). Availability and
third-party-client access remain subject to OpenAI's current policies.
Do not interpret a local fixture test as proof of subscription entitlement.

## Custom endpoints and configuration

```sh
TYP0_PROVIDER=custom \
TYP0_BASE_URL=http://127.0.0.1:8080/v1 \
TYP0_MODEL=my-local-model \
typ0 ask "hello"
```

`TYP0_BASE_URL` is the API **base**, not the complete inference URL. For example,
Chat Completions appends `/chat/completions`; Anthropic appends `/messages`.
HTTPS is required except for loopback HTTP (`localhost` or `127.0.0.1`).
Userinfo, queries, fragments, whitespace, and invalid loopback ports are rejected.
Only set a custom base to a server you trust: it receives your selected credential.

Global settings can also be saved in `~/.typ0/config.json`:

```json
{
  "provider": "openai",
  "model": "gpt-4.1",
  "base_url": "https://api.openai.com/v1"
}
```

`TYP0_MODEL` overrides the saved model; `--model` overrides both. `TYP0_BASE_URL`
overrides the selected provider's endpoint. A key alone does not make an
incompatible server work: custom endpoints must implement streaming Chat
Completions and tool calls.

## Provider-specific limitations

- `search_web` uses the gateway's search worker and is available only with
  `gateway`. The `fetch` tool and configured MCP search tools remain available
  with direct providers.
- Gateway `/credits` is not sent to other providers.
- Model-catalog formats differ. For Google and Codex, specify a model ID with
  `--model` or `/model`; there is no generic catalog request.
- A common wire format does not guarantee every vendor-specific feature.
  Account access, model capabilities, quotas, and billing are provider-specific.

## Verify the integration

```sh
blood check
blood test
tools/build.sh
cc -o build/smoke tools/ci/smoke.c
build/smoke build/typ0
python3 tools/ci/provider_e2e.py --binary build/typ0
bash tools/ci/test-auth.sh
```

The end-to-end tests run the actual binary with isolated homes and synthetic
keys against local HTTP fixtures. They check tool execution and the follow-up
request, native schemas, credential separation, login/logout, errors, and
truncated streams. They do not contact paid model APIs or prove live provider
availability. Real ChatGPT approval and live vendor inference must be checked
separately with authorized accounts.
