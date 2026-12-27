#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
name=$(awk -F'"' '/^pub const NAME: str/ {print $2}' src/main.blood)
version=${REQUESTED_VERSION:-$(awk -F'"' '/^pub const VERSION: str/ {print $2}' src/main.blood)}
[[ $name =~ ^[a-z][a-z0-9]+$ && $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 2
[[ -z ${EXPECTED_SHA256:-} || $EXPECTED_SHA256 =~ ^[0-9a-f]{64}$ ]] || exit 2
prefix=$(mktemp -d "${RUNNER_TEMP:?}/terminal-agent.XXXXXXXX")
key=$(printf '%s' "$name" | tr '[:lower:]' '[:upper:]')_RELEASE_URL
env HOME="$prefix" "$key=https://github.com/galfrevn/$name/releases/download/v$version" sh tools/install.sh
binary=$prefix/.local/bin/$name
if [[ -n ${EXPECTED_SHA256:-} ]]; then
    if command -v sha256sum >/dev/null; then hash=$(sha256sum < "$binary"); else hash=$(shasum -a 256 < "$binary"); fi
    [[ ${hash%% *} == "$EXPECTED_SHA256" ]] || { echo 'Checksum mismatch' >&2; exit 1; }
fi
[[ $("$binary" --version) == "$name $version" ]]
printf '%s\n' "${binary%/*}" >> "${GITHUB_PATH:?}"
printf 'binary=%s\n' "$binary" >> "${GITHUB_OUTPUT:?}"
