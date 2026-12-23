#!/bin/sh
# Install the latest typ0 release into ~/.local/bin without sudo.
set -eu

say() { printf '%s\n' "$*"; }
err() { printf 'typ0-install: %s\n' "$*" >&2; }
die() { err "$*"; exit 1; }

command -v curl >/dev/null 2>&1 || die "curl is required"
command -v tar >/dev/null 2>&1 || die "tar is required"

platform=$(uname -sm) || die "failed to detect platform"
case "$platform" in
  "Darwin arm64") host=macos-arm64 ;;
  "Linux x86_64") host=linux-x86_64 ;;
  "Linux aarch64"|"Linux arm64") host=linux-arm64 ;;
  *) die "unsupported platform: $platform (supported: macOS arm64, Linux x86_64, Linux arm64)" ;;
esac

[ -n "${HOME:-}" ] || die "HOME is unset"
bindir="$HOME/.local/bin"
repo="galfrevn/typ0"
curl_fetch() {
  curl -q -fsSL --proto '=https' --tlsv1.2 --connect-timeout 30 --max-time 300 --retry 3 --retry-delay 2 "$@"
}

latest_url=$(curl_fetch -I -o /dev/null -w '%{url_effective}' "https://github.com/$repo/releases/latest") || die "could not resolve latest release"
case "$latest_url" in
  "https://github.com/$repo/releases/tag/"*) ;;
  *) die "could not resolve latest release" ;;
esac
tag=${latest_url##*/}
case "$tag" in
  ""|*/*) die "could not resolve latest release" ;;
esac

archive="typ0-$host.tar.gz"
base="https://github.com/$repo/releases/download/$tag"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/typ0-install.XXXXXX") || die "could not create temporary directory"
tmp_bin=""
cleanup() {
  rc=$?
  if [ -n "$tmp_bin" ]; then rm -f "$tmp_bin" 2>/dev/null || :; fi
  if [ -n "$tmp" ] && [ -d "$tmp" ]; then rm -rf "$tmp" 2>/dev/null || :; fi
  return "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

say "Downloading typ0 $tag ($host)..."
curl_fetch "$base/$archive" -o "$tmp/$archive" || die "could not download $archive"
curl_fetch "$base/SHA256SUMS" -o "$tmp/SHA256SUMS" || die "could not download SHA256SUMS"

expected=""
while IFS= read -r raw || [ -n "$raw" ]; do
  raw=$(printf '%s' "$raw" | tr -d '\r')
  case "$raw" in
    ""|"#"*) continue ;;
  esac
  digest=$(printf '%s' "$raw" | cut -c1-64)
  sep=$(printf '%s' "$raw" | cut -c65-66)
  name=$(printf '%s' "$raw" | cut -c67-)
  [ "${#digest}" -eq 64 ] || die "malformed SHA256SUMS"
  case "$digest" in
    *[!0-9a-fA-F]*) die "malformed SHA256SUMS" ;;
  esac
  case "$sep" in
    "  "|" *") ;;
    *) die "malformed SHA256SUMS" ;;
  esac
  case "$name" in
    ./*) name=${name#./} ;;
  esac
  if [ "$name" = "$archive" ]; then
    lower=$(printf '%s' "$digest" | tr 'A-F' 'a-f')
    if [ -z "$expected" ]; then
      expected=$lower
    elif [ "$expected" != "$lower" ]; then
      die "conflicting checksums for $archive"
    fi
  fi
done < "$tmp/SHA256SUMS"
[ -n "$expected" ] || die "SHA256SUMS has no entry for $archive"

if command -v sha256sum >/dev/null 2>&1; then
  actual=$(sha256sum "$tmp/$archive" | awk '{ print tolower($1) }') || die "could not hash $archive"
elif command -v shasum >/dev/null 2>&1; then
  actual=$(shasum -a 256 "$tmp/$archive" | awk '{ print tolower($1) }') || die "could not hash $archive"
else
  die "neither sha256sum nor shasum is available"
fi
[ "$actual" = "$expected" ] || die "checksum mismatch for $archive"

mkdir "$tmp/extract" || die "could not create temporary directory"
tar -xzf "$tmp/$archive" -C "$tmp/extract" || die "could not extract $archive"
[ -f "$tmp/extract/typ0" ] && [ ! -L "$tmp/extract/typ0" ] || die "archive did not contain typ0"
chmod 0755 "$tmp/extract/typ0" || die "could not make typ0 executable"

mkdir -p "$bindir" || die "could not create $bindir"
tmp_bin=$(mktemp "$bindir/.typ0.XXXXXX") || die "could not create temporary file in $bindir"
cp "$tmp/extract/typ0" "$tmp_bin" || die "could not copy typ0"
chmod 0755 "$tmp_bin" || die "could not make typ0 executable"
mv -f "$tmp_bin" "$bindir/typ0" || die "could not install typ0"
tmp_bin=""
say "Installed typ0 to $bindir/typ0"
case ":${PATH:-}:" in
  *":$bindir:"*) ;;
  *) say "Add $bindir to your PATH." ;;
esac
