// ChatGPT / Codex device OAuth helper surface. Plain C ABI callable from Blood FFI.
// Out buffers are NUL-separated fields: "<field0>\0<field1>\0...\0"; on error the first two fields
// are empty and the third is a short, sanitized message that never contains a token or code.
// Callers must zero-initialize output buffers: early argument failures may not populate them.
#ifndef AUTH_H
#define AUTH_H
#include <stddef.h>
#include <stdint.h>

// Status codes returned by every sys_auth_* function (except cancel, which returns void).
#define AUTH_OK 0
#define AUTH_ERR_CONFIG (-1)
#define AUTH_ERR_NETWORK (-2)
#define AUTH_ERR_HTTP (-3)
#define AUTH_ERR_STATE (-4)
#define AUTH_ERR_TIMEOUT (-5)
#define AUTH_ERR_PARSE (-6)
#define AUTH_ERR_STORAGE (-7)
#define AUTH_ERR_LOGIN_REQUIRED (-8)
#define AUTH_ERR_CANCELLED (-9)
#define AUTH_ERR_UNSUPPORTED (-10)
#define AUTH_PENDING (-11)

// Config is a NUL-separated byte string with up to six fields (empty field = default):
//   0 issuer            fixed in production; test builds allow a local override
//   1 client_id         fixed in production to the official public Codex client
//   2 reserved
//   3 storage directory default "$HOME/.typ0" (created with mode 0700)
//   4 timeout in ms     default 900000 (device poll deadline)
//   5 reserved

// PKCE S256 (RFC 7636): verifier from OS randomness, challenge = BASE64URL(SHA256(verifier)).
int32_t sys_auth_pkce(uint8_t *verifier, size_t vcap, uint8_t *challenge, size_t ccap);
// Computes the S256 challenge for a caller-supplied verifier (used by tests).
int32_t sys_auth_challenge(const uint8_t *verifier, size_t n, uint8_t *challenge, size_t ccap);
// Percent-encodes bytes with RFC 3986 unreserved characters left intact.
int32_t sys_auth_encode_url(const uint8_t *s, size_t n, uint8_t *out, size_t cap);

// Official OpenAI device-authorization flow (PKCE challenge/verifier supplied by the server).
// The in-flight device session is process-global: begin/poll/cancel have one CLI caller.
// Credential prepare/refresh/logout coordinate cross-process updates through a file lock.
// device_begin -> out: "<user_code>\0<verification_url>\0<interval>\0<message>\0"
int32_t sys_auth_device_begin(const uint8_t *cfg, size_t n, uint8_t *out, size_t cap);
// One poll attempt; AUTH_PENDING while waiting for approval.
// On success -> out: "<access_token>\0<account_id>\0<message>\0"
int32_t sys_auth_device_poll(const uint8_t *cfg, size_t n, uint8_t *out, size_t cap);

// Erases in-flight device state.
void sys_auth_cancel(void);
void sys_auth_wait(int32_t seconds);

// Explicit authorization-code exchange (used internally and by tests).
int32_t sys_auth_exchange_code(const uint8_t *cfg, size_t n,
                               const uint8_t *code, size_t code_len,
                               const uint8_t *verifier, size_t verifier_len,
                               const uint8_t *redirect, size_t redirect_len,
                               uint8_t *out, size_t cap);

// Non-interactive credential lifecycle.
int32_t sys_auth_prepare(const uint8_t *cfg, size_t n, uint8_t *out, size_t cap);
int32_t sys_auth_refresh(const uint8_t *cfg, size_t n, uint8_t *out, size_t cap);
int32_t sys_auth_logout(const uint8_t *cfg, size_t n);
// Deliberate import from an existing Codex auth.json (never called implicitly).
int32_t sys_auth_import(const uint8_t *cfg, size_t n,
                         const uint8_t *src, size_t src_len,
                         uint8_t *out, size_t cap);

// Serialized asynchronous device flow. result returns 1 when no result is ready,
// otherwise consumes a result and returns its AUTH_* code.
int32_t sys_auth_job_start(int32_t kind, uint8_t *out, size_t cap);
int32_t sys_auth_job_result(uint8_t *out, size_t cap);
int32_t sys_auth_job_commit(uint8_t *out, size_t cap);
void sys_auth_job_cancel(void);
int32_t sys_auth_open_url(const uint8_t *url, size_t len);
#endif
