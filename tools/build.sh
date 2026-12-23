#!/usr/bin/env bash
# Release build of the agent binary, printing its final size in bytes.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
export PATH="$HOME/.blood/bin:$PATH"

mkdir -p build
out="build/typ0"
blood build --release --opt z --lto full -o "$out"

# Blood already strips and ad-hoc signs Mach-O output; re-stripping there breaks the
# signature and re-signing grows the file. On Linux the link already strips too, but
# an external strip is deterministic and shrinks any remaining non-allocated symbols.
if [ "$(uname -s)" = "Linux" ] && command -v strip >/dev/null 2>&1; then
    tmp="$out.strip"
    cp -p "$out" "$tmp"
    if strip --strip-all "$tmp" 2>/dev/null && [ "$(wc -c < "$tmp")" -lt "$(wc -c < "$out")" ]; then
        mv "$tmp" "$out"
    else
        rm -f "$tmp"
    fi
fi

size="$(wc -c < "$out" | tr -d '[:space:]')"
printf '%s bytes\n' "$size"
