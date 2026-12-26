#!/usr/bin/env bash
set -euo pipefail
out=${1:?usage: site/embed/build.sh OUTPUT_DIRECTORY}
mkdir -p "$out"
out=$(cd "$out" && pwd)
cd "$(dirname "$0")/../.."
name=$(sed -n 's/^pub const NAME: str = "\([^"]*\)"$/\1/p' src/main.blood)
: "${name:?missing app.NAME}"
site/wasm/build.sh "$out/agent.wasm" embed
bun build site/embed/index.ts --target browser --format esm --minify --define "APP_NAME=\"$name\"" --outfile "$out/agent.mjs"
cp site/embed/cli.mjs "$out/"
