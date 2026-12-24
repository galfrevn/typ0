#!/usr/bin/env bash
# Builds site/public/typ0.wasm from the program's own sources. Needs Blood 0.0.20, bun and wasm-ld (rustup's works).
# The sources are copied and adapted here, so src/ never knows about the browser.
set -euo pipefail
cd "$(dirname "$0")/../.."
root=$PWD
export PATH="$HOME/.blood/bin:$PATH"
lld="${WASM_LD:-$(command -v wasm-ld || ls "$(rustc --print sysroot)"/lib/rustlib/*/bin/gcc-ld/wasm-ld)}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp -R src "$work/src"
cp site/wasm/web.blood "$work/src/web.blood"
cat >"$work/ld.sh" <<LD
#!/bin/sh
exec "$lld" "\$@" --strip-all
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
bun site/wasm/adapt.ts "$work/src"
cd "$work"
BLOOD_WASM_LD="$work/ld.sh" blood build app.main --target wasm32-unknown-unknown --release --opt z -o typ0.wasm
bun "$root/site/wasm/check.ts" typ0.wasm
mkdir -p "$root/site/public"
cp typ0.wasm "$root/site/public/typ0.wasm"
printf '%s bytes, %s gzipped\n' "$(wc -c <typ0.wasm | tr -d ' ')" "$(gzip -9c typ0.wasm | wc -c | tr -d ' ')"
