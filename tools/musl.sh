#!/usr/bin/env bash
# Build from a glibc Linux or Apple silicon host using Alpine's own headers and startup objects.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-$(uname -m)}" in
    aarch64|arm64) arch=aarch64; platform=linux/arm64 ;;
    x86_64|amd64) arch=x86_64; platform=linux/amd64 ;;
    *) echo 'usage: tools/musl.sh [aarch64|x86_64] [commands...]' >&2; exit 2 ;;
esac
if [ "$#" -gt 0 ]; then shift; fi
if [ -z "${LD_LLD:-}" ] && ! command -v ld.lld >/dev/null && command -v rustc >/dev/null; then
    for path in "$(rustc --print sysroot)"/lib/rustlib/*/bin/gcc-ld/ld.lld; do
        if [ -x "$path" ]; then export LD_LLD="$path"; break; fi
    done
fi
sysroot=$(mktemp -d)
trap 'rm -rf "$sysroot"' EXIT
docker run --rm --platform "$platform" alpine:3.22 sh -ec '
    apk add --no-cache musl-dev curl-dev linux-headers >&2
    tar cf - usr/include usr/lib/Scrt1.o usr/lib/crti.o usr/lib/crtn.o "lib/ld-musl-$1.so.1"
' sh "$arch" | tar xf - -C "$sysroot"
export MUSL_ROOT="$sysroot" MUSL_ARCH="$arch"
if [ "$#" -gt 0 ]; then tools/profile.py "$@"; else tools/build.sh; fi
