#!/bin/sh
# Stage only explicitly selected local builds in the Docker build context.
set -eu
cd "$(dirname "$0")/../.."
name=$(awk -F'"' '/^pub const NAME: str/ {print $2}' src/main.blood)
: "${name:?missing app.NAME}"
out=build/container
mkdir -p "$out"
cp tools/container/.dockerignore tools/container/Dockerfile tools/container/devcontainer-feature.json tools/container/install.sh "$out/"
printf '%s\n' "$name" > "$out/name"
found=false
for pair in musl-aarch64:agent-arm64 musl-x86_64:agent-amd64 linux-arm64:glibc-arm64 linux-x86_64:glibc-amd64; do
    binary="${AGENT_ASSETS:-build}/$name-${pair%:*}"
    dst=$out/${pair#*:}
    if [ -s "$binary" ]; then
        [ "$(wc -c < "$binary")" -lt 307200 ] || { echo "$binary exceeds 300 KiB" >&2; exit 1; }
        found=true
        install -m 755 "$binary" "$dst"
    elif [ -e "$dst" ]; then
        echo "Missing $binary. Use a fresh output directory to avoid stale builds." >&2
        exit 1
    fi
done
"$found" || { echo "No matching binaries" >&2; exit 1; }
