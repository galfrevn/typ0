#!/usr/bin/env bash
# Packs a program into one file that unpacks itself in memory.
# usage: pack.sh macos PROGRAM OUT CUTS    CUTS as printed by hot.sh
set -euo pipefail
here="$(dirname "$0")"
kind="$1" in="$2" out="$3"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cc -std=gnu11 -O2 -Wall -Wextra -o "$work/pack" "$here/pack.c" -lm
case "$kind" in
macos)
    "$work/pack" macos "$in" "$work/payload" "${4:-}"
    cc -target arm64-apple-macosx15.0 -O2 -Wall -Wextra -fno-vectorize -fno-slp-vectorize -fno-unroll-loops -fno-unwind-tables \
        -fno-asynchronous-unwind-tables -fno-stack-protector -fno-builtin \
        -Wl,-dead_strip -Wl,-x -Wl,-no_function_starts -Wl,-no_exported_symbols -Wl,-no_source_version -Wl,-no_adhoc_codesign \
        -Wl,-no_fixup_chains -Wl,-bind_at_load "-Wl,-sectcreate,__TEXT,__payload,$work/payload" "$here/macos.c" -o "$work/launcher"
    strip "$work/launcher" 2>/dev/null
    "$work/pack" macos-finish "$work/launcher"
    ;;
*)
    echo "pack.sh: unknown target $kind" >&2
    exit 2
    ;;
esac
chmod 0755 "$work/launcher"
mv "$work/launcher" "$out"
