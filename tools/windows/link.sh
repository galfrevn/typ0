#!/usr/bin/env bash
# Link Blood IR to a console PE using the Windows 10+ system DLLs.
set -euo pipefail
[ "$#" = 2 ] || { echo "usage: $0 IR_DIRECTORY OUTPUT_EXE" >&2; exit 1; }
llvm=${LLVM_BIN:-}
for dir in /opt/homebrew/opt/llvm/bin /usr/lib/llvm-{23,22,21}/bin; do
    [ -z "$llvm" ] && [ -x "$dir/llvm-link" ] && llvm=$dir
done
if [ -n "$llvm" ]; then PATH="$llvm:$PATH"; fi
if ! command -v lld-link >/dev/null && command -v rustc >/dev/null; then
    host=$(rustc -vV | sed -n 's/^host: //p')
    PATH="$(rustc --print sysroot)/lib/rustlib/$host/bin/gcc-ld:$PATH"
fi
for tool in clang llvm-link opt llc llvm-dlltool lld-link; do
    command -v "$tool" >/dev/null || { echo "Missing $tool. Set LLVM_BIN to an LLVM installation with LLD." >&2; exit 1; }
done

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
shards=("$1"/*.ll)
sed -n '/^target /p' "${shards[0]}" >"$tmp/start.ll"
target=$(awk -F'"' '/^target triple/{print $2}' "$tmp/start.ll")
case "$target" in
    x86_64-pc-windows-msvc) machine=i386:x86-64 ;;
    aarch64-pc-windows-msvc) machine=arm64 ;;
    *) echo "Expected Blood IR for Windows x64 or ARM64" >&2; exit 1 ;;
esac
# Supply the TLS directory and use UCRT's Unicode argument parser.
cat >>"$tmp/start.ll" <<'IR'
@_fltused = global i32 39029
@_tls_index = global i32 0
@tls_start = global i8 0, section ".tls"
@tls_end = global i8 0, section ".tls$ZZZ"
@_tls_used = constant {ptr, ptr, ptr, ptr, i32, i32} {ptr @tls_start, ptr @tls_end, ptr @_tls_index, ptr null, i32 0, i32 0}, section ".rdata$T"

; The UCRT exposes snprintf through its headers. Flag 2 requests standard truncation.
declare i32 @__stdio_common_vsprintf(i64, ptr, i64, ptr, ptr, ptr)
declare void @llvm.va_start.p0(ptr)
declare void @llvm.va_end.p0(ptr)
define i32 @snprintf(ptr %out, i64 %size, ptr %fmt, ...) {
  %ap = alloca ptr
  call void @llvm.va_start.p0(ptr %ap)
  %args = load ptr, ptr %ap
  %length = call i32 @__stdio_common_vsprintf(i64 2, ptr %out, i64 %size, ptr %fmt, ptr null, ptr %args)
  call void @llvm.va_end.p0(ptr %ap)
  ret i32 %length
}

declare i32 @_configure_wide_argv(i32)
declare i32 @main(i32, ptr, ptr)
declare void @exit(i32) noreturn
define void @mainCRTStartup() noreturn {
entry:
  %args = call i32 @_configure_wide_argv(i32 1)
  %ok = icmp eq i32 %args, 0
  br i1 %ok, label %run, label %done
run:
  %status = call i32 @main(i32 0, ptr null, ptr null)
  br label %done
done:
  %code = phi i32 [ 1, %entry ], [ %status, %run ]
  call void @exit(i32 %code)
  unreachable
}
IR

# Keep the fallback hooks referenced by Blood's /alternatename linker directives.
public=main,mainCRTStartup,_tls_used,_tls_index,_fltused,__blood_default___b2_stage_ids_ptr
public+=,__blood_default_blood_restore_abnormal_exit,__blood_default_blood_restore_abnormal_exit_async
root=$(cd "$(dirname "$0")/../.." && pwd)
cc -std=c11 -D_GNU_SOURCE -O2 "$root/tools/shrink2.c" -o "$tmp/shrink2"
for unit in std net; do
    clang --target="$target" -nostdlibinc -fno-stack-protector -std=c23 -Oz -Xclang -disable-llvm-passes \
        -S -emit-llvm "$root/csrc/$unit.c" -o "$tmp/$unit.ll"
done
llvm-link "${shards[@]}" "$tmp/start.ll" "$tmp/std.ll" "$tmp/net.ll" -S -o "$tmp/linked.ll"
"$tmp/shrink2" std "$tmp/linked.ll" "$tmp/all.ll"
blood run --release "$root/tools/shrink.blood" -- early "$tmp/all.ll" "$tmp/early.ll"
# Share the same constant text and stack layout passes as the POSIX builds.
passes=$(opt -passes='internalize,default<O2>,lto<O2>,mergefunc,globaldce' -print-pipeline-passes -disable-output /dev/null |
    sed 's/,argpromotion//g; s/argpromotion,//g')
opt -inline-threshold=5 -bonus-inst-threshold=0 -internalize-public-api-list="$public" \
    -passes="$passes" "$tmp/early.ll" -S -o "$tmp/opt.ll"
blood run --release "$root/tools/shrink.blood" -- late "$tmp/opt.ll" "$tmp/late.ll"
opt -passes='function(simplifycfg,dce,adce,simplifycfg),mergefunc,globaldce,function(instnamer)' "$tmp/late.ll" -S -o "$tmp/named.ll"
"$tmp/shrink2" slots "$tmp/named.ll" "$tmp/slots.ll"
"$tmp/shrink2" texts "$tmp/slots.ll" "$tmp/small.ll"
grep -q '^declare .*@strlen(' "$tmp/small.ll" || echo 'declare i64 @strlen(ptr)' >> "$tmp/small.ll"
if [ "$machine" = i386:x86-64 ]; then
    "$tmp/shrink2" calls "$tmp/small.ll" "$tmp/calls.ll"
    mv "$tmp/calls.ll" "$tmp/small.ll"
fi
llc -filetype=obj -function-sections -data-sections "$tmp/small.ll" -o "$tmp/main.obj"

imports() {
    local name=$1
    shift
    printf 'LIBRARY %s.dll\nEXPORTS\n' "$name" >"$tmp/$name.def"
    printf '%s\n' "$@" >>"$tmp/$name.def"
    llvm-dlltool -m "$machine" -d "$tmp/$name.def" -l "$tmp/$name.lib"
}
imports kernel32 CancelIoEx CloseHandle CreateEventW CreateFileW DeviceIoControl ExitProcess FlsAlloc FlsGetValue FlsSetValue \
    SetConsoleMode GetConsoleScreenBufferInfo ReadConsoleInputW GetNumberOfConsoleInputEvents FlushConsoleInputBuffer \
    GetFinalPathNameByHandleW GetFullPathNameW CompareStringOrdinal \
    CreateProcessW CreatePipe PeekNamedPipe WaitForSingleObject GetExitCodeProcess GetSystemDirectoryW GetTickCount64 \
    InitializeProcThreadAttributeList UpdateProcThreadAttribute DeleteProcThreadAttributeList LocalAlloc LocalFree \
    GetFileAttributesW CreateDirectoryW DeleteFileW MoveFileExW FindFirstFileW FindNextFileW FindClose \
    CreateJobObjectW AssignProcessToJobObject TerminateJobObject ResumeThread GetCurrentProcessId SetInformationJobObject \
    WideCharToMultiByte MultiByteToWideChar GetConsoleMode GetCurrentProcess GetEnvironmentVariableW GetFileAttributesExW GetFileInformationByHandle \
    GetFileInformationByHandleEx GetFileType GetLastError GetOverlappedResult GetStdHandle GetSystemInfo ReOpenFile ReadConsoleW ReadFile \
    RtlCaptureStackBackTrace SetErrorMode SetFilePointerEx SetHandleInformation SetLastError SetThreadStackGuarantee \
    SetUnhandledExceptionFilter TerminateProcess VirtualAlloc VirtualFree WriteConsoleW WriteFile
imports advapi32 ConvertStringSidToSidW EqualSid OpenProcessToken GetTokenInformation
imports api-ms-win-core-synch-l1-2-0 WaitOnAddress WakeByAddressAll WakeByAddressSingle
imports kernelbase __chkstk
imports ucrtbase __p___argc __p___wargv __stdio_common_vsprintf _configure_wide_argv \
    _aligned_free _aligned_malloc _exit _setmode exit fflush free getenv malloc realloc memchr memcmp memcpy memmove memset strlen
imports winhttp WinHttpOpen WinHttpConnect WinHttpOpenRequest WinHttpSetOption WinHttpSetTimeouts WinHttpSetStatusCallback \
    WinHttpSendRequest WinHttpReceiveResponse WinHttpQueryHeaders WinHttpQueryDataAvailable WinHttpReadData WinHttpCloseHandle

lld-link /entry:mainCRTStartup /subsystem:console /timestamp:0 /nodefaultlib /opt:ref,icf \
    /stack:16777216 /include:_tls_used /out:"$2" "$tmp/main.obj" "$tmp"/*.lib
