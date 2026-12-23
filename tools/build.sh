#!/usr/bin/env bash
# Smallest release build. With LLVM 21+ (LLVM_BIN, Homebrew or PATH) the IR goes through tools/shrink.py; without it, a plain build.
# With --tiny the result is build/typ0-tiny, one file that unpacks itself: repeated code stays, because LZMA folds it better than the outliner.
set -euo pipefail
tiny="${1:-}"
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"
out=build/typ0
[ "$tiny" = --tiny ] && out=build/typ0-plain
mkdir -p build
llvm="${LLVM_BIN:-}"
for dir in /opt/homebrew/opt/llvm/bin /usr/lib/llvm-23/bin /usr/lib/llvm-22/bin /usr/lib/llvm-21/bin; do
    [ -z "$llvm" ] && [ -x "$dir/opt" ] && llvm="$dir"
done
if [ -z "$llvm" ]; then
    blood build --release --opt z --lto full -o "$out"
else
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    blood build --emit ir -o "$work/ir" >/dev/null
    "$llvm/llvm-link" "$work"/ir/*.ll -S -o "$work/all.ll" 2>/dev/null
    python3 tools/shrink.py early "$work/all.ll" "$work/early.ll"
    "$llvm/opt" -internalize-public-api-list=main -enable-gvn-hoist -enable-gvn-sink -disable-licm-promotion \
        -passes='internalize,default<O2>,lto<O2>,mergefunc,globaldce' "$work/early.ll" -S -o "$work/opt.ll"
    python3 tools/shrink.py late "$work/opt.ll" "$work/late.ll"
    "$llvm/opt" -passes='function(simplifycfg,dce,adce,simplifycfg),mergefunc,globaldce' "$work/late.ll" -o "$work/small.bc"
    outline=(-mllvm -enable-machine-outliner=always -mllvm -machine-outliner-reruns=6)
    [ "$tiny" = --tiny ] && outline=(-mllvm -enable-machine-outliner=never)
    if [ "$(uname -s)" = Darwin ]; then
        target=(--target=arm64-apple-macosx15.0 -mcpu=apple-m1)
        link=(-Wl,-dead_strip -Wl,-x -Wl,-S -Wl,-no_data_const -Wl,-no_function_starts)
    else
        target=()
        link=(-Wl,--gc-sections -Wl,-s -Wl,-z,norelro -Wl,--build-id=none -lm -ldl -pthread)
    fi
    "$llvm/clang" "${target[@]+"${target[@]}"}" -Oz -Wno-override-module -mllvm -disable-lsr "${outline[@]}" -c "$work/small.bc" -o "$work/small.o"
    for file in term net proc mcp search; do cc "${target[@]+"${target[@]}"}" -std=c11 -Oz -Icsrc -c "csrc/$file.c" -o "$work/$file.o"; done
    if [ "$tiny" = --tiny ] && [ "$(uname -s)" = Darwin ]; then
        python3 tools/order.py "$work/small.o" "$work/order.txt"
        link+=("-Wl,-order_file,$work/order.txt")
    fi
    cc "${target[@]+"${target[@]}"}" -o "$out" "$work"/small.o "$work"/{term,net,proc,mcp,search}.o "${link[@]}"
    if [ "$(uname -s)" = Darwin ]; then strip "$out" 2>/dev/null; fi
fi
if [ "$tiny" = --tiny ]; then
    pack=(linux --arch "$(uname -m | sed 's/aarch64/arm64/')")
    [ "$(uname -s)" = Darwin ] && pack=(macos --algo lzma)
    [ -x "$llvm/ld.lld" ] && export LD_LLD="$llvm/ld.lld"
    CC="$llvm/clang" python3 tools/pack/pack.py "${pack[@]}" --in "$out" --out build/typ0-tiny >/dev/null
    out=build/typ0-tiny
fi
printf '%s bytes\n' "$(wc -c < "$out" | tr -d '[:space:]')"
