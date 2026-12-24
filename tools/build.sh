#!/usr/bin/env bash
# Builds build/typ0, one file that unpacks itself in memory, and build/typ0-raw, the same program before packing, for debuggers.
# With LLVM 21 or later (LLVM_BIN, Homebrew or apt) the IR goes through tools/shrink.blood on its way; without it, this is a plain build.
# Repeated code stays (no outliner), because the compressor folds it better.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"
out=build/typ0-raw
mkdir -p build
llvm="${LLVM_BIN:-}"
for dir in /opt/homebrew/opt/llvm/bin /usr/lib/llvm-23/bin /usr/lib/llvm-22/bin /usr/lib/llvm-21/bin; do
    [ -z "$llvm" ] && [ -x "$dir/opt" ] && llvm="$dir"
done

tool() { # NAME ARGS...: runs tools/NAME.blood, which blood compiles only when it changed
    blood run --release "tools/$1.blood" -- "${@:2}"
}

if [ -z "$llvm" ]; then
    blood build --release --opt z --lto full -o "$out"
else
    if [ "$(uname -s)" = Darwin ]; then
        cc=cc
        target=(--target=arm64-apple-macosx15.0 -mcpu=apple-m1 -mno-outline)
        link=(-Wl,-dead_strip -Wl,-no_data_const -Wl,-no_function_starts)
        order=-Wl,-order_file,
    else
        cc="$llvm/clang"
        target=(-ffunction-sections -fdata-sections -fPIE -fno-ident -fno-asynchronous-unwind-tables)
        [ "$(uname -m)" = x86_64 ] && target+=(-mllvm -x86-cmov-converter=false)
        link=(-pie "--ld-path=$llvm/ld.lld" -Wl,--gc-sections -Wl,--icf=all -Wl,-O2 -Wl,-s -Wl,-z,norelro -Wl,--build-id=none
            -Wl,--no-warn-symbol-ordering -lm -ldl -pthread)
        order=-Wl,--symbol-ordering-file,
    fi
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT

    # The C files compile meanwhile; if one fails, so does the link.
    for file in term net proc mcp search; do "$cc" "${target[@]}" -std=c11 -Oz -Icsrc -c "csrc/$file.c" -o "$work/$file.o" & done
    blood build --emit ir -o "$work/ir" >/dev/null
    "$llvm/llvm-link" "$work"/ir/*.ll -S -o "$work/all.ll" 2>/dev/null
    tool shrink early "$work/all.ll" "$work/early.ll"
    "$llvm/opt" -internalize-public-api-list=main -enable-gvn-hoist -enable-gvn-sink -disable-licm-promotion \
        -passes='internalize,default<O2>,lto<O2>,mergefunc,globaldce' "$work/early.ll" -S -o "$work/opt.ll"
    tool shrink late "$work/opt.ll" "$work/late.ll"
    "$llvm/opt" -passes='function(simplifycfg,dce,adce,simplifycfg),mergefunc,globaldce' "$work/late.ll" -o "$work/small.bc"
    "$llvm/clang" "${target[@]}" -Oz -Wno-override-module -mllvm -disable-lsr -mllvm -enable-machine-outliner=never \
        -c "$work/small.bc" -o "$work/small.o"
    tool order "$work/small.o" "$work/similar.txt"
    if [ "$(uname -s)" = Darwin ]; then
        tools/pack/hot.sh order "$work/similar.txt" > "$work/order.txt"
    else
        mv "$work/similar.txt" "$work/order.txt"
    fi
    wait
    "$cc" "${target[@]}" -o "$out" "$work"/{small,term,net,proc,mcp,search}.o "${link[@]}" "$order$work/order.txt"
    if [ "$(uname -s)" = Darwin ]; then
        pages="$(tools/pack/hot.sh pages "$out")"
        strip "$out" 2>/dev/null
    fi
fi

python=python3
pack=(linux --arch "$(uname -m | sed 's/aarch64/arm64/')")
if [ "$(uname -s)" = Darwin ]; then
    pack=(macos --pages "${pages:-}")
    if ! python3 -c 'import brotli' 2>/dev/null; then
        python=build/venv/bin/python
        [ -x "$python" ] || { python3 -m venv build/venv && "$python" -m pip install --quiet --require-hashes -r tools/pack/requirements.txt; } >&2
    fi
fi
[ -x "$llvm/ld.lld" ] && export LD_LLD="$llvm/ld.lld"
cc="$llvm/clang"
[ -x "$cc" ] || cc=clang
CC="$cc" "$python" tools/pack/pack.py "${pack[@]}" --in "$out" --out build/typ0 >&2
printf '%s bytes\n' "$(wc -c < build/typ0 | tr -d '[:space:]')"
