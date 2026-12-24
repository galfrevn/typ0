#!/usr/bin/env bash
# Device OAuth is tested only with synthetic credentials and a local fake issuer.
# The compiler wrapper enables the issuer override in a separate fixture binary,
# never in build/typ0 or build/typ0-raw.
set -euo pipefail
cd "$(dirname "$0")/../.."
export PATH="$HOME/.blood/bin:$PATH"
work="$(mktemp -d "${TMPDIR:-/tmp}/typ0-auth-ci.XXXXXX")"
trap 'rm -rf "$work"' EXIT
cc="${BLOOD_CC:-}"
if [ -z "$cc" ]; then
    for dir in "${LLVM_BIN:-}" /opt/homebrew/opt/llvm/bin /usr/lib/llvm-23/bin /usr/lib/llvm-22/bin /usr/lib/llvm-21/bin; do
        if [ -n "$dir" ] && [ -x "$dir/clang" ]; then cc="$dir/clang"; break; fi
    done
fi
if [ -z "$cc" ]; then cc="$(command -v clang)"; fi
libs=()
if [ "$(uname -s)" = Linux ]; then libs=(-ldl); fi
"$cc" -std=c11 -Wall -Wextra -Werror -Wno-deprecated-declarations \
    -DAUTH_SELFTEST -pthread csrc/auth.c "${libs[@]}" -o "$work/auth-selftest"
"$work/auth-selftest"
printf '#!/bin/sh\nexec "%s" -DTYP0_AUTH_TEST_ISSUER=1 "$@"\n' "$cc" > "$work/clang-auth-test"
chmod +x "$work/clang-auth-test"
BLOOD_CC="$work/clang-auth-test" BLOOD_DAEMON=0 blood build -o build/typ0-auth-fixture
python3 tools/ci/oauth_e2e.py --binary build/typ0-auth-fixture
python3 tools/ci/connect_cli_e2e.py build/typ0-auth-fixture --oauth
