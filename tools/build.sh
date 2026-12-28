#!/usr/bin/env bash
# Builds build/typ0, one file that unpacks itself in memory, and build/typ0-raw, the same program before packing, for debuggers.
# With LLVM 21 or later (LLVM_BIN, Homebrew or apt) the IR goes through tools/shrink.blood and tools/shrink2.c on its way, and csrc/std.c
# replaces large parts of Blood's std; without it, this is a plain build.
# Repeated code stays (no outliner), because the compressor folds it better. For the same reason code generation is kept plain: the basic
# register allocator, no scheduling and nothing hoisted give more instructions, but the same ones again and again.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"
name=$(awk -F'"' '/^pub const NAME: str/ {print $2}' src/main.blood)
: "${name:?missing app.NAME}"
platform=$(uname -s)
arch=$(uname -m)
blood_flags=(--emit ir)
if [ -n "${ANDROID_SYSROOT:-}" ]; then
    platform=Linux
    arch=aarch64
    export BLOOD_CPU=generic
    blood_flags+=(--target aarch64-linux-android28)
    name="$name-android-arm64"
elif [ -n "${MUSL_ROOT:-}" ]; then
    platform=Linux
    case "${MUSL_ARCH:-$arch}" in
        aarch64|arm64) arch=aarch64 ;;
        x86_64) arch=x86_64 ;;
        *) echo "Unsupported musl architecture" >&2; exit 1 ;;
    esac
    if [ "$arch" = aarch64 ]; then export BLOOD_CPU=generic; fi
    blood_flags+=(--target "$arch-unknown-linux-musl")
    name="$name-musl-$arch"
fi
out="build/$name-raw"
mkdir -p build
llvm="${LLVM_BIN:-}"
for dir in /opt/homebrew/opt/llvm/bin /usr/lib/llvm-23/bin /usr/lib/llvm-22/bin /usr/lib/llvm-21/bin; do
    [ -z "$llvm" ] && [ -x "$dir/opt" ] && llvm="$dir"
done

tool() { # NAME ARGS...: runs tools/NAME.blood, which blood compiles only when it changed
    blood run --release "tools/$1.blood" -- "${@:2}"
}

if [ -z "$llvm" ]; then
    [ -z "${MUSL_ROOT:-}${ANDROID_SYSROOT:-}" ] || { echo "LLVM_BIN required for cross builds" >&2; exit 1; }
    blood build --release --opt z --lto full -o "$out"
else
    plain=(-regalloc=basic -enable-misched=false -disable-machine-licm -disable-machine-cse -disable-postra-machine-sink -phi-elim-split-all-critical-edges)
    passes='internalize,default<O2>,lto<O2>,mergefunc,globaldce'
    if [ "$platform" = Darwin ]; then
        cc=cc
        sdk="${SDKROOT:-$(xcrun --sdk macosx --show-sdk-path 2>/dev/null || true)}"
        target=(--target=arm64-apple-macosx15.0 -mcpu=apple-m1 -mno-outline)
        if [ -n "$sdk" ] && [ -d "$sdk" ]; then target+=(-isysroot "$sdk"); fi
        link=(-Wl,-dead_strip -Wl,-no_data_const -Wl,-no_function_starts)
        order=-Wl,-order_file,
    else
        cc="$llvm/clang"
        target=(-ffunction-sections -fdata-sections -fPIE -fno-ident)
        link=(-pie "--ld-path=$llvm/ld.lld" -Wl,--gc-sections -Wl,--icf=all -Wl,-O2 -Wl,-s -Wl,-z,relro,-z,now -Wl,--build-id=none
            -Wl,--no-warn-symbol-ordering -lm -ldl -pthread)
        if [ -n "${MUSL_ROOT:-}${ANDROID_SYSROOT:-}" ]; then
            lld=${LD_LLD:-$llvm/ld.lld}
            [ -x "$lld" ] || lld=$(command -v ld.lld) || { echo "Set LD_LLD to ld.lld" >&2; exit 1; }
            target+=(-Wno-deprecated-declarations)
            [ "$arch" = x86_64 ] || target+=(-mno-outline-atomics)
            link=(-pie "--ld-path=$lld" -nostdlib -Wl,--gc-sections -Wl,--icf=all -Wl,-O2 -Wl,--build-id=none
                -Wl,--no-warn-symbol-ordering -Wl,-s)
            if [ -n "${ANDROID_SYSROOT:-}" ]; then
                target+=(--target=aarch64-linux-android28 --sysroot="$ANDROID_SYSROOT")
                crt="$ANDROID_SYSROOT/usr/lib/aarch64-linux-android/28"
                # The packer filters instructions in executable segments. Keep strings separate.
                link+=(-Wl,--rosegment -Wl,-z,max-page-size=16384 "$crt/crtbegin_dynamic.o" -lc -ldl -lm "$crt/crtend_android.o")
            else
                target+=(--target="$arch-unknown-linux-musl" --sysroot="$MUSL_ROOT")
                link+=("$MUSL_ROOT/usr/lib/Scrt1.o" "$MUSL_ROOT/usr/lib/crti.o"
                    "$MUSL_ROOT/lib/ld-musl-$arch.so.1" "$MUSL_ROOT/usr/lib/crtn.o")
            fi
        fi
        order=-Wl,--symbol-ordering-file,
        # ARM64 addresses in one instruction and a nop pack worse than all of them in two.
        [ "$arch" = x86_64 ] || link+=(-Wl,--no-relax)
    fi
    optimizer=(-inline-threshold=0)
    # Two words for a text instead of its address are more code.
    passes="$("$llvm/opt" -passes="$passes" -print-pipeline-passes -disable-output /dev/null | sed 's/,argpromotion//g; s/argpromotion,//g')"
    if [ "$arch" = x86_64 ]; then
        plain+=(-x86-cmov-converter=false -disable-x86-lea-opt -disable-block-placement -disable-constant-hoisting -terminal-rule=false -tail-merge-size=2)
        optimizer=(-inline-threshold=5 -bonus-inst-threshold=0)
    else
        plain+=(-homogeneous-prolog-epilog -frame-helper-size-threshold=6)
    fi
    codegen=(-mllvm -disable-lsr -mllvm -enable-machine-outliner=never)
    for flag in "${plain[@]}"; do codegen+=(-mllvm "$flag"); done
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    headers=(-Icsrc)
    if [ -n "${ANDROID_SYSROOT:-}" ] && [ -n "${CURL_INCLUDE:-}" ]; then
        # Only curl headers may come from the host.
        ln -s "$CURL_INCLUDE/curl" "$work/curl"
        headers+=(-I"$work")
    fi

    # The C files go through the optimizer together with Blood's code, all but the assembly of bind.c.
    "$cc" -std=c11 -O2 -D_GNU_SOURCE tools/shrink2.c -o "$work/shrink2"
    for file in term net wire proc fence mcp search fleet files serve std; do
        "$llvm/clang" "${target[@]}" -std=c23 -Oz "${headers[@]}" -fstack-protector-strong -fno-asynchronous-unwind-tables \
            -Xclang -disable-llvm-passes -S -emit-llvm "csrc/$file.c" -o "$work/$file.ll"
    done
    "$cc" "${target[@]}" -std=c11 -Oz -c csrc/bind.c -o "$work/bind.o"
    blood build "${blood_flags[@]}" -o "$work/ir" >/dev/null
    "$llvm/llvm-link" "$work"/ir/*.ll "$work"/{term,net,wire,proc,fence,mcp,search,fleet,files,serve,std}.ll -S -o "$work/linked.ll" 2>/dev/null
    "$work/shrink2" std "$work/linked.ll" "$work/all.ll"
    tool shrink early "$work/all.ll" "$work/early.ll"
    "$llvm/opt" -internalize-public-api-list=main -disable-licm-promotion "${optimizer[@]}" \
        -passes="$passes" "$work/early.ll" -S -o "$work/opt.ll"
    tool shrink late "$work/opt.ll" "$work/late.ll"
    "$llvm/opt" -passes='function(simplifycfg,dce,adce,simplifycfg),mergefunc,globaldce,function(instnamer)' "$work/late.ll" -S -o "$work/named.ll"
    "$work/shrink2" slots "$work/named.ll" "$work/slots.ll"
    "$work/shrink2" texts "$work/slots.ll" "$work/small.ll"
    if [ "$arch" = x86_64 ]; then
        # Only 6 registers survive a call there. ARM64 has 10, and would get slower for a few hundred bytes.
        "$work/shrink2" calls "$work/small.ll" "$work/calls.ll"
        mv "$work/calls.ll" "$work/small.ll"
    fi
    "$llvm/clang" "${target[@]}" -Oz -Wno-override-module "${codegen[@]}" -S "$work/small.ll" -o "$work/small.s"
    if [ "$arch" = x86_64 ]; then
        # LLVM makes small constants with a push and a pop, which are shorter than a mov. As two instructions they pack worse.
        # Two such pushes in a row are arguments of a call, and a lost one would shift the stack: so none may disappear.
        awk '
            /^\tpushq\t\$-?[0-9]+$/ { if (push) { print push; kept++ } push = $0; n = substr($2, 2); seen++; next }
            push && $1 == "popq" && $2 ~ /^%r/ {
                name = substr($2, 3)
                half = name ~ /^[0-9]+$/ ? "r" name "d" : "e" name
                print (n < 0 ? "\tmovq\t$" n ", " $2 : "\tmovl\t$" n ", %" half)
                push = ""
                turned++
                next
            }
            push { print push; push = ""; kept++ }
            { print }
            END { if (push || seen != kept + turned) exit 1 }' "$work/small.s" > "$work/movs.s"
        mv "$work/movs.s" "$work/small.s"
    fi
    "$llvm/clang" "${target[@]}" -c "$work/small.s" -o "$work/small.o"
    tool order "$work/small.o" "$work/similar.txt"
    if [ "$platform" = Darwin ] && [ -z "${SUBSET:-}" ]; then
        tools/pack/hot.sh order "$work/similar.txt" > "$work/order.txt"
    else
        mv "$work/similar.txt" "$work/order.txt"
    fi
    "$cc" "${target[@]}" -o "$out" "$work"/{bind,small}.o "${link[@]}" "$order$work/order.txt"
    if [ "$platform" = Darwin ]; then
        if [ -n "${RECORD:-}" ]; then
            tools/pack/hot.sh list "$out" > "$work/hot.txt"
            mv "$work/hot.txt" tools/pack/hot.txt
            exit
        fi
        if [ -z "${SUBSET:-}" ]; then pages="$(tools/pack/hot.sh pages "$out")"; fi
        strip "$out" 2>/dev/null
    fi
fi

if [ "$platform" = Darwin ]; then
    tools/pack/pack.sh macos "$out" "build/$name" "${pages:-}"
else
    cc="$llvm/clang" lld="${LD_LLD:-$llvm/ld.lld}"
    [ -x "$cc" ] || cc=clang
    [ -x "$lld" ] || lld=ld.lld
    packed="build/$name"
    if [ -n "${ANDROID_SYSROOT:-}" ]; then packed="$work/packed"; fi
    CC="$cc" LD_LLD="$lld" tools/pack/pack.sh "linux-${arch/aarch64/arm64}" "$out" "$packed"
    if [ -n "${ANDROID_SYSROOT:-}" ]; then
        size=$(wc -c < "$packed")
        [ "$size" -lt 307200 ] || { echo "Android executable exceeds size budget ($size bytes)" >&2; exit 1; }
        mv "$packed" "build/$name"
    fi
fi
printf '%s bytes\n' "$(wc -c < "build/$name" | tr -d '[:space:]')"
