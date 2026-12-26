#!/usr/bin/env bash
# Cross-build the Windows terminal and headless agent in one PE.
set -euo pipefail
cd "$(dirname "$0")/../.."
export PATH="$HOME/.blood/bin:$PATH"
name=$(awk -F'"' '/^pub const NAME: str/ {print $2}' src/main.blood)
: "${name:?missing app.NAME}"
arch=${1:-x64}
case "$arch" in
    x64) target=x86_64-pc-windows-msvc ;;
    arm64) target=aarch64-pc-windows-msvc ;;
    *) echo "usage: $0 [x64|arm64]" >&2; exit 2 ;;
esac
out="build/$name-windows-$arch.exe"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

cp -R src "$work/"
sed '/^pub fn main(/,$d' src/main.blood > "$work/src/main.blood"
cp tools/windows/ask.blood "$work/src/windows.blood"
cp tools/windows/console.blood "$work/src/winconsole.blood"
cp tools/windows/tools.blood "$work/src/wintools.blood"
sed -e 's/entry: "app.main"/entry: "app.windows.main"/' -e '/^    ffi:/,$d' package.blood > "$work/package.blood"
cat >> "$work/package.blood" <<'BLOOD'
    ffi: Ffi { symbols: [
        "sys_*", "WinHttp*", "GetStdHandle", "GetConsoleMode", "SetConsoleMode", "GetConsoleScreenBufferInfo",
        "ReadConsoleInputW", "GetNumberOfConsoleInputEvents", "FlushConsoleInputBuffer",
        "CreateProcessW", "CreatePipe", "GetFileAttributesExW",
        "InitializeProcThreadAttributeList", "UpdateProcThreadAttribute", "DeleteProcThreadAttributeList",
        "LocalAlloc", "LocalFree", "ConvertStringSidToSidW", "EqualSid", "OpenProcessToken", "GetTokenInformation", "GetEnvironmentVariableW",
        "GetFinalPathNameByHandleW", "GetFullPathNameW", "CompareStringOrdinal",
        "PeekNamedPipe", "WaitForSingleObject", "GetExitCodeProcess", "GetSystemDirectoryW", "GetTickCount64",
        "SetHandleInformation", "GetFileAttributesW", "CreateDirectoryW", "DeleteFileW", "MoveFileExW",
        "FindFirstFileW", "FindNextFileW", "FindClose", "CreateJobObjectW", "AssignProcessToJobObject",
        "TerminateJobObject", "ResumeThread", "CloseHandle", "ReadFile", "WriteFile", "CreateFileW",
        "TerminateProcess", "GetLastError", "GetCurrentProcessId", "SetInformationJobObject", "ExitProcess"
    ] }
}
BLOOD
(cd "$work" && BLOOD_CPU=generic blood build --target "$target" --emit ir -o ir)
bash tools/windows/link.sh "$work/ir" "$work/agent.exe"
size=$(wc -c < "$work/agent.exe")
if [ "$size" -ge 307200 ]; then
    echo "Windows executable exceeds size budget ($size bytes)" >&2
    exit 1
fi
mkdir -p build
mv "$work/agent.exe" "$out"
echo "$out ($((size)) bytes)"
