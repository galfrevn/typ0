#!/usr/bin/env bash
# Cross-build a standalone ARM64 terminal executable against Bionic.
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -z "${ANDROID_SYSROOT:-}" ]; then
    : "${ANDROID_NDK_HOME:?Set ANDROID_NDK_HOME to the unpacked Android NDK}"
    for dir in "$ANDROID_NDK_HOME"/toolchains/llvm/prebuilt/*; do
        if [ -d "$dir/sysroot" ]; then
            ANDROID_SYSROOT="$dir/sysroot"
            break
        fi
    done
fi
crt=usr/lib/aarch64-linux-android/28/crtbegin_dynamic.o
[ -f "${ANDROID_SYSROOT:-}/$crt" ] || { echo "Missing Android ARM64 API 28 sysroot" >&2; exit 1; }
ANDROID_SYSROOT=$(cd "$ANDROID_SYSROOT" && pwd)
export ANDROID_SYSROOT
if [ -z "${LD_LLD:-}" ] && [ -x "${ANDROID_SYSROOT%/*}/bin/ld.lld" ]; then
    export LD_LLD="${ANDROID_SYSROOT%/*}/bin/ld.lld"
fi
if [ -z "${CURL_INCLUDE:-}" ] && [ "$(uname -s)" = Darwin ]; then
    CURL_INCLUDE="$(xcrun --show-sdk-path)/usr/include"
fi
if [ -z "${CURL_INCLUDE:-}" ]; then
    for dir in "$ANDROID_SYSROOT/usr/include" /usr/include /usr/include/*-linux-gnu /usr/local/include; do
        if [ -f "$dir/curl/curl.h" ]; then CURL_INCLUDE="$dir"; break; fi
    done
fi
[ -f "${CURL_INCLUDE:-}/curl/curl.h" ] || { echo "Set CURL_INCLUDE to the directory containing curl/curl.h" >&2; exit 1; }
CURL_INCLUDE=$(cd "$CURL_INCLUDE" && pwd)
export CURL_INCLUDE
if [ "$#" -gt 0 ]; then exec tools/profile.py "$@"; fi
exec tools/build.sh
