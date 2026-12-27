#!/usr/bin/env bash
# Usage: build.sh [output.wasm] [embed]. Needs Blood 0.0.20, bun and wasm-ld (rustup's works).
# The sources are copied and adapted here, so src/ never knows about the browser.
set -euo pipefail
out=${1:-}
if [[ -n "$out" && "$out" != /* ]]; then out=$PWD/$out; fi
cd "$(dirname "$0")/../.."
root=$PWD
name=$(sed -n 's/^pub const NAME: str = "\([^"]*\)"$/\1/p' src/main.blood)
: "${name:?missing app.NAME}"
out=${out:-$root/site/public/$name.wasm}
export PATH="$HOME/.blood/bin:$PATH"
lld="${WASM_LD:-$(command -v wasm-ld || ls "$(rustc --print sysroot)"/lib/rustlib/*/bin/gcc-ld/wasm-ld)}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp -R src "$work/src"
cp site/wasm/web.blood "$work/src/web.blood"
cat >"$work/ld.sh" <<LD
#!/bin/sh
exec "$lld" "\$@" --strip-all --compress-relocations
LD
chmod +x "$work/ld.sh"
cat >"$work/package.blood" <<'P'
Package {
    name: "app"
    version: "0.1.0"
    entry: "app.main"
    src: "src"
    toolchain: "0.0.20"
    ffi: Ffi { symbols: ["sys_*"], common: Link { ld_flags: ["--allow-undefined"] } }
}
P
bun site/wasm/adapt.ts "$work/src" "${2:-}"
cd "$work"
BLOOD_WASM_LD="$work/ld.sh" blood build app.main --target wasm32-unknown-unknown --release --opt z -o agent.wasm
bun "$root/site/wasm/check.ts" agent.wasm
mkdir -p "$(dirname "$out")"
cp agent.wasm "$out"
printf '%s bytes, %s gzipped\n' "$(wc -c <agent.wasm | tr -d ' ')" "$(gzip -9c agent.wasm | wc -c | tr -d ' ')"
