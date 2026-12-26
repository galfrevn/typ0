#!/bin/sh
# Install one verified release binary into ~/.local/bin without sudo.
set -eu
repo=galfrevn/typ0
name=${repo##*/}
say() { printf '%s\n' "$*"; }
die() { printf '%s-install: %s\n' "$name" "$*" >&2; exit 1; }

[ -n "${HOME:-}" ] || die "HOME is unset"
tmp=${TMPDIR:-/tmp}
case "$(uname -sm)" in
  "Darwin arm64") host=macos-arm64 ;;
  "Linux x86_64") host=linux-x86_64 ;;
  "Linux aarch64"|"Linux arm64") host=linux-arm64 ;;
  *) die "unsupported platform: $(uname -sm)" ;;
esac
case "$host" in
  linux-*)
    if [ -n "${TERMUX_VERSION:-}" ] || [ -x /system/bin/getprop ] || [ "${PREFIX:-}" = /data/data/com.termux/files/usr ]; then
      [ "$host" = linux-arm64 ] || die "Android requires ARM64"
      host=android-arm64
      tmp=${TMPDIR:-$HOME}
    elif [ -f /etc/alpine-release ] || ldd --version 2>&1 | grep -qi musl; then
      case "$host" in
        linux-arm64) host=musl-aarch64 ;;
        linux-x86_64) host=musl-x86_64 ;;
      esac
    fi ;;
esac

proto="=https"
if [ -n "${TYP0_RELEASE_URL:-}" ]; then
  base=${TYP0_RELEASE_URL%/}
  case "$base" in
    http://127.0.0.1:*|http://localhost:*)
      port=${base#http://*:}
      case "${port%%/*}" in ""|*[!0-9]*) die "invalid loopback port" ;; esac
      proto="=http,https" ;;
    https://*) ;;
    *) die "expected HTTPS or a loopback server" ;;
  esac
else
  latest=$(curl -q -fsSLI --proto "$proto" --proto-redir "$proto" --connect-timeout 30 --max-time 60 --tlsv1.2 -o /dev/null -w '%{url_effective}' "https://github.com/$repo/releases/latest") || die "could not resolve latest release"
  case "$latest" in
    "https://github.com/$repo/releases/tag/"*/*) die "could not resolve latest release" ;;
    "https://github.com/$repo/releases/tag/"*) tag=${latest##*/}; base="https://github.com/$repo/releases/download/$tag" ;;
    *) die "could not resolve latest release" ;;
  esac
fi

fetch() { curl -q -fsSL --proto "$proto" --proto-redir "$proto" --tlsv1.2 --connect-timeout 30 --max-time 300 --retry 3 --retry-delay 2 "$@"; }
asset="$name-$host"
tmpdir=$(mktemp -d "$tmp/$name-install.XXXXXX") || die "could not create temporary directory"
staged=""
trap 'rm -rf "$tmpdir" "$staged"' EXIT
trap 'exit 130' INT; trap 'exit 143' TERM

fetch --max-filesize 307199 "$base/$asset" -o "$tmpdir/$asset" || die "could not download $asset"
size=$(wc -c < "$tmpdir/$asset")
if [ "$size" -eq 0 ] || [ "$size" -ge 307200 ]; then die "invalid executable size for $asset"; fi
fetch --max-filesize 65536 "$base/SHA256SUMS" -o "$tmpdir/SHA256SUMS" || die "could not download SHA256SUMS"
expected=$(awk -v a="$asset" '$2 == a { print tolower($1) }' "$tmpdir/SHA256SUMS")
case "$expected" in ""|*[!0-9a-f]*) die "no valid checksum for $asset" ;; esac
[ "${#expected}" -eq 64 ] || die "no valid checksum for $asset"
if command -v sha256sum >/dev/null 2>&1; then actual=$(sha256sum "$tmpdir/$asset" | awk '{ print tolower($1) }')
elif command -v shasum >/dev/null 2>&1; then actual=$(shasum -a 256 "$tmpdir/$asset" | awk '{ print tolower($1) }')
else die "sha256sum or shasum is required"; fi
[ "$actual" = "$expected" ] || die "checksum mismatch for $asset"
bindir="$HOME/.local/bin"
mkdir -p "$bindir" || die "could not create $bindir"
staged=$(mktemp "$bindir/.$name.XXXXXX") || die "could not create temporary file in $bindir"
cp "$tmpdir/$asset" "$staged" || die "could not copy $name"
chmod 0755 "$staged" || die "could not make $name executable"
mv -f "$staged" "$bindir/$name" || die "could not install $name"
staged=""
say "Installed $name to $bindir/$name"
case ":${PATH:-}:" in *":$bindir:"*) exit ;; esac
case "${SHELL:-}" in
  */zsh) add="echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.zshrc" ;;
  */fish) add="fish_add_path ~/.local/bin" ;;
  *) add="echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.bashrc" ;;
esac
say "To add the folder to PATH, run this once and open a new terminal."
say "  $add"
