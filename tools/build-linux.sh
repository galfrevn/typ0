#!/usr/bin/env bash
# Cross-build Linux typ0 ELFs and wrap each in the self-extracting launcher.
# Usage: tools/build-linux.sh [x86_64] [arm64]
# Env: BLOOD_MUSL_SYSROOT (or BLOOD_SYSROOT), BLOOD_CC, LLVM_BIN, LD_LLD, CURL_INCLUDE_DIR
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD

targets=()
for arg in "$@"; do
    case "$arg" in
        x86_64|arm64) targets+=("$arg") ;;
        -h|--help) echo "usage: tools/build-linux.sh [x86_64] [arm64]"; exit 0 ;;
        *) echo "unknown target: $arg" >&2; exit 2 ;;
    esac
done
[ ${#targets[@]} -eq 0 ] && targets=(x86_64 arm64)

workdir=$(mktemp -d "${TMPDIR:-/tmp}/typ0-linux.XXXXXX")
trap 'rm -rf "$workdir"' EXIT

export PATH="$HOME/.blood/bin:$PATH"
mkdir -p build/linux

missing_tools=()
blood_bin=${BLOOD:-}
if [ -z "$blood_bin" ]; then
    blood_bin=$(command -v blood || true)
fi
[ -n "$blood_bin" ] || missing_tools+=("blood compiler (install Blood 0.0.20)")

llvm_bin=${LLVM_BIN:-}
if [ -z "$llvm_bin" ]; then
    for d in /opt/homebrew/opt/llvm/bin /usr/lib/llvm-23/bin /usr/lib/llvm-22/bin /usr/lib/llvm-21/bin; do
        if [ -x "$d/llvm-link" ] && [ -x "$d/opt" ]; then llvm_bin=$d; break; fi
    done
fi
if [ -z "$llvm_bin" ]; then
    d=$(command -v llvm-link || true)
    [ -n "$d" ] && llvm_bin=$(dirname "$d")
fi
if [ -z "$llvm_bin" ] || [ ! -x "$llvm_bin/llvm-link" ] || [ ! -x "$llvm_bin/opt" ]; then
    missing_tools+=("LLVM tools llvm-link and opt (set LLVM_BIN)")
fi

c_cc=${BLOOD_CC:-${CC:-}}
if [ -z "$c_cc" ]; then
    if [ -n "$llvm_bin" ] && [ -x "$llvm_bin/clang" ]; then
        c_cc="$llvm_bin/clang"
    else
        c_cc=$(command -v clang || command -v cc || true)
    fi
fi
if [ -z "$c_cc" ] || ! command -v "$c_cc" >/dev/null 2>&1; then
    missing_tools+=("C compiler (set BLOOD_CC)")
    c_cc=""
fi
ir_cc="$llvm_bin/clang"
if [ -z "$llvm_bin" ] || [ ! -x "$ir_cc" ]; then ir_cc=$c_cc; fi

lld=${LD_LLD:-${BLOOD_LLD:-}}
if [ -z "$lld" ]; then
    for name in ld.lld rust-lld; do
        p=$(command -v "$name" || true)
        if [ -n "$p" ]; then lld=$p; break; fi
    done
fi
if [ -z "$lld" ]; then
    for p in "$HOME"/.rustup/toolchains/*/lib/rustlib/aarch64-apple-darwin/bin/rust-lld \
             "$HOME"/.rustup/toolchains/*/lib/rustlib/aarch64-apple-darwin/bin/gcc-ld/ld.lld; do
        if [ -x "$p" ]; then lld=$p; fi
    done
fi
[ -n "$lld" ] && [ -x "$lld" ] || missing_tools+=("LLD linker (set LD_LLD to ld.lld or rust-lld)")

lld_link=$lld
if [ -n "$lld" ] && [ -x "$lld" ] && [ "$(basename "$lld")" != "ld.lld" ]; then
    lld_link="$workdir/ld.lld"
    ln -s "$lld" "$lld_link"
fi

if [ ${#missing_tools[@]} -gt 0 ]; then
    echo "missing build tools:"
    for item in "${missing_tools[@]}"; do echo "  - $item"; done
fi

res_inc=""
if [ -n "$c_cc" ]; then
    res_inc=$("$c_cc" -print-resource-dir 2>/dev/null || true)
    [ -n "$res_inc" ] && res_inc="$res_inc/include"
fi

sysroot=${BLOOD_MUSL_SYSROOT:-${BLOOD_SYSROOT:-}}
sysroot=${sysroot%/}
failed=0

for arch in "${targets[@]}"; do
    if [ "$arch" = x86_64 ]; then
        musl_name=ld-musl-x86_64.so.1
        glibc_name=ld-linux-x86-64.so.2
        abi_dirs=(x86_64-linux-gnu x86_64-linux-musl)
    else
        musl_name=ld-musl-aarch64.so.1
        glibc_name=ld-linux-aarch64.so.1
        abi_dirs=(aarch64-linux-gnu aarch64-linux-musl)
    fi

    missing=()
    if [ -z "$sysroot" ]; then
        missing+=("Linux sysroot (set BLOOD_MUSL_SYSROOT to a glibc or musl sysroot for $arch)")
    elif [ ! -d "$sysroot" ]; then
        missing+=("sysroot $sysroot does not exist")
    fi

    inc_dirs=()
    lib_dirs=()
    if [ -n "$sysroot" ] && [ -d "$sysroot" ]; then
        for d in "$sysroot/usr/include" "$sysroot/include" \
                 "$sysroot/usr/include/${abi_dirs[0]}" "$sysroot/usr/include/${abi_dirs[1]}" \
                 "$sysroot/${abi_dirs[0]}/include" "$sysroot/${abi_dirs[1]}/include"; do
            [ -d "$d" ] && inc_dirs+=("$d")
        done
        for d in "$sysroot/usr/lib/${abi_dirs[0]}" "$sysroot/usr/lib/${abi_dirs[1]}" \
                 "$sysroot/lib/${abi_dirs[0]}" "$sysroot/lib/${abi_dirs[1]}" \
                 "$sysroot/${abi_dirs[0]}/lib" "$sysroot/${abi_dirs[1]}/lib" \
                 "$sysroot/usr/lib64" "$sysroot/lib64" "$sysroot/usr/lib" "$sysroot/lib"; do
            [ -d "$d" ] && lib_dirs+=("$d")
        done
    fi

    curl_shim=""
    curl_hdr=""
    if [ -n "${CURL_INCLUDE_DIR:-}" ]; then
        if [ -f "$CURL_INCLUDE_DIR/curl/curl.h" ]; then
            curl_hdr="$CURL_INCLUDE_DIR/curl/curl.h"
        elif [ -f "$CURL_INCLUDE_DIR/curl.h" ]; then
            curl_hdr="$CURL_INCLUDE_DIR/curl.h"
        fi
    fi
    if [ -z "$curl_hdr" ]; then
        sdk=$(xcrun --show-sdk-path 2>/dev/null || true)
        for d in ${inc_dirs[@]+"${inc_dirs[@]}"} /opt/homebrew/include /usr/local/include /usr/include \
                 ${sdk:+"$sdk/usr/include"}; do
            if [ -f "$d/curl/curl.h" ]; then curl_hdr="$d/curl/curl.h"; break; fi
        done
    fi
    if [ -n "$curl_hdr" ]; then
        curl_dir=$(dirname "$curl_hdr")
        curl_shim="$workdir/curl-$arch"
        mkdir -p "$curl_shim"
        ln -s "$curl_dir" "$curl_shim/curl"
    fi

    inc_flags=(-nostdinc)
    [ -n "$res_inc" ] && [ -d "$res_inc" ] && inc_flags+=(-isystem "$res_inc")
    for d in ${inc_dirs[@]+"${inc_dirs[@]}"}; do inc_flags+=(-isystem "$d"); done
    [ -n "$curl_shim" ] && inc_flags+=(-I "$curl_shim")

    triple="${arch}-unknown-linux-gnu"
    if [ -n "${BLOOD_MUSL_SYSROOT:-}" ]; then
        triple="${arch}-unknown-linux-musl"
    elif [ -n "$sysroot" ] && { [ -f "$sysroot/lib/$musl_name" ] || [ -L "$sysroot/lib/$musl_name" ] ||
       [ -f "$sysroot/usr/lib/$musl_name" ] || [ -L "$sysroot/usr/lib/$musl_name" ]; }; then
        triple="${arch}-unknown-linux-musl"
    fi

    if [ -n "$c_cc" ]; then
        missing_headers=()
        while IFS= read -r hdr; do
            [ -n "$hdr" ] || continue
            if ! printf '#include <%s>\n' "$hdr" | "$c_cc" -target "$triple" "${inc_flags[@]}" -E -x c - >/dev/null 2>&1; then
                missing_headers+=("$hdr")
            fi
        done < <(grep -hE '^#include <' csrc/*.c csrc/sys.h | sed -E 's/.*<([^>]+)>.*/\1/' | grep -v '^spawn.h$' | sort -u)
        if [ ${#missing_headers[@]} -gt 0 ]; then
            missing+=("C headers: ${missing_headers[*]}")
            if [ -z "$curl_hdr" ]; then
                for hdr in "${missing_headers[@]}"; do
                    if [ "$hdr" = "curl/curl.h" ]; then
                        missing+=("curl/curl.h (set CURL_INCLUDE_DIR to curl headers)")
                    fi
                done
            fi
        fi
    fi

    loader_rel=""
    if [ -n "$sysroot" ] && [ -d "$sysroot" ]; then
        candidates=("lib/$musl_name" "usr/lib/$musl_name" "lib64/$musl_name"
                    "lib/$glibc_name" "lib64/$glibc_name" "usr/lib/$glibc_name")
        for abi in "${abi_dirs[@]}"; do
            candidates+=("lib/$abi/$glibc_name" "usr/lib/$abi/$glibc_name" "lib/$abi/$musl_name")
        done
        [ "$arch" = x86_64 ] && candidates+=("lib64/ld-linux-x86-64.so.2" "lib/ld-linux-x86-64.so.2")
        for rel in "${candidates[@]}"; do
            if [ -f "$sysroot/$rel" ] || [ -L "$sysroot/$rel" ]; then
                loader_rel="/$rel"
                break
            fi
        done
        if [ -z "$loader_rel" ]; then
            missing+=("dynamic loader (expected $musl_name or $glibc_name under $sysroot)")
        fi
    fi

    link_flags=(-target "$triple")
    [ -n "$sysroot" ] && [ -d "$sysroot" ] && link_flags+=(--sysroot="$sysroot")
    [ -n "$lld_link" ] && [ -x "$lld_link" ] && link_flags+=(--ld-path="$lld_link")
    [ -n "$loader_rel" ] && link_flags+=(-Wl,-dynamic-linker,"$loader_rel")
    for d in ${lib_dirs[@]+"${lib_dirs[@]}"}; do link_flags+=(-B "$d" -L "$d"); done

    if [ -n "$sysroot" ] && [ -d "$sysroot" ] && [ -n "$c_cc" ] && [ -n "$lld_link" ] && [ -x "$lld_link" ]; then
        probe="$workdir/probe-$arch"
        mkdir -p "$probe"
        cat > "$probe/base.c" <<'EOF'
int main(void) { return 0; }
EOF
        if ! "$c_cc" "${link_flags[@]}" -Wl,--gc-sections -Wl,-s -Wl,-z,norelro -Wl,--build-id=none \
                "$probe/base.c" -o "$probe/base" > /dev/null 2> "$probe/base.err"; then
            errs=$(grep -E 'error:|cannot find|unable to find' "$probe/base.err" | head -4 | sed 's/^/      /' || true)
            missing+=("link probe failed (crt/libc/loader):")
            [ -n "$errs" ] && missing+=("$errs")
        else
            for item in "libm:-lm:extern double cos(double); int main(void) { return cos(0.0) > 2.0; }" \
                        "libdl:-ldl:extern void *dlopen(const char *, int); int main(void) { return dlopen(0, 0) != 0; }" \
                        "libpthread:-pthread:extern int pthread_create(void *, const void *, void *(*)(void *), void *); int main(void) { return pthread_create(0, 0, 0, 0) == 0; }"; do
                lib=${item%%:*}
                rest=${item#*:}
                flag=${rest%%:*}
                code=${rest#*:}
                printf '%s\n' "$code" > "$probe/$lib.c"
                if ! "$c_cc" "${link_flags[@]}" -Wl,--gc-sections -Wl,-s -Wl,-z,norelro -Wl,--build-id=none \
                        "$probe/$lib.c" "$flag" -o "$probe/$lib" > /dev/null 2> "$probe/$lib.err"; then
                    errs=$(grep -E 'error:|cannot find|unable to find' "$probe/$lib.err" | head -3 | sed 's/^/      /' || true)
                    missing+=("link probe failed for $flag:")
                    [ -n "$errs" ] && missing+=("$errs")
                fi
            done
        fi
    fi

    if [ ${#missing[@]} -gt 0 ]; then
        echo "== $arch ($triple): BLOCKED =="
        for item in "${missing[@]}"; do echo "  - $item"; done
        failed=1
        continue
    fi

    echo "== $arch ($triple): building =="
    target_work="$workdir/$arch"
    mkdir -p "$target_work/ir"
    "$blood_bin" build --emit ir --target "$triple" -o "$target_work/ir" >/dev/null
    "$llvm_bin/llvm-link" "$target_work"/ir/*.ll -S -o "$target_work/all.ll" 2>/dev/null
    python3 tools/shrink.py "$target_work/all.ll" "$target_work/small.ll"
    "$llvm_bin/opt" -internalize-public-api-list=main -passes='internalize,default<O2>,mergefunc,globaldce' \
        "$target_work/small.ll" -o "$target_work/small.bc"
    "$ir_cc" -target "$triple" -Oz -Wno-override-module -mllvm -enable-machine-outliner=always \
        -mllvm -machine-outliner-reruns=6 -c "$target_work/small.bc" -o "$target_work/small.o"
    for file in term net proc; do
        "$c_cc" -target "$triple" -std=c11 -Oz -Icsrc "${inc_flags[@]}" \
            -c "csrc/$file.c" -o "$target_work/$file.o"
    done
    elf="$root/build/linux/typ0-$arch"
    "$c_cc" "${link_flags[@]}" -o "$elf" "$target_work/small.o" "$target_work"/{term,net,proc}.o \
        -Wl,--gc-sections -Wl,-s -Wl,-z,norelro -Wl,--build-id=none -lm -ldl -pthread
    final="$root/build/typ0-linux-$arch"
    LD_LLD="$lld" python3 tools/pack/pack.py linux --in "$elf" --out "$final" --arch "$arch"
    echo "  ELF $arch: $(wc -c < "$elf" | tr -d '[:space:]') bytes; packed: $(wc -c < "$final" | tr -d '[:space:]') bytes"
done

exit "$failed"
