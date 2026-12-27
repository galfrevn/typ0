#!/bin/sh
set -eu
cd "$(dirname "$0")"
case "$(uname -m)" in
    arm64|aarch64) arch=arm64 ;;
    x86_64) arch=amd64 ;;
    *) echo "Unsupported CPU" >&2; exit 1 ;;
esac
if [ -f /etc/alpine-release ]; then
    file=agent-$arch
    apk add --no-cache libcurl ca-certificates
elif command -v apt-get >/dev/null; then
    file=glibc-$arch
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libcurl4 ca-certificates
else
    echo "Expected Debian, Ubuntu or Alpine" >&2
    exit 1
fi
name=$(cat name)
case "$name" in ''|*[!A-Za-z0-9_-]*) exit 1 ;; esac
chmod 755 "$file"
"./$file" --version
install -m 755 "$file" "/usr/local/bin/$name"
