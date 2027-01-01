#!/usr/bin/env bash
# Build-only module. Vercel can run the same renderer without LLVM or Blood.
set -euo pipefail
cd "$(dirname "$0")"
here=$PWD
export PATH="$HOME/.blood/bin:$PATH"
export BLOOD_WASM_LD="${WASM_LD:-$(command -v wasm-ld || ls "$(rustc --print sysroot)"/lib/rustlib/*/bin/gcc-ld/wasm-ld)}"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/src"
cp ./*.blood "$work/src/"
cd "$work"
cat > package.blood <<'MANIFEST'
Package {
    name: "landing"
    src: "src"
    toolchain: "0.0.30"
    ffi: Ffi { symbols: ["render"] }
}
MANIFEST
blood check
blood lint
blood build --emit cdylib --target wasm32-unknown-unknown --release --opt z -o render.wasm
cp render.wasm "$here/render.wasm"
