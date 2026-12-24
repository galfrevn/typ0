#!/bin/sh
# Install a typ0 release binary into ~/.local/bin without sudo.
set -eu
say() { printf '%s\n' "$*"; }
die() { printf 'typ0-install: %s\n' "$*" >&2; exit 1; }

case "$(uname -sm)" in
  "Darwin arm64") host=macos-arm64 ;;
  "Linux x86_64") host=linux-x86_64 ;;
  "Linux aarch64"|"Linux arm64") host=linux-arm64 ;;
  *) die "unsupported platform: $(uname -sm)" ;;
esac
[ -n "${HOME:-}" ] || die "HOME is unset"

repo=galfrevn/typ0
proto="=https"
if [ -n "${TYP0_RELEASE_URL:-}" ]; then
  base=${TYP0_RELEASE_URL%/}
  proto="=http,https"
else
  latest=$(curl -q -fsSLI --proto "$proto" --tlsv1.2 -o /dev/null -w '%{url_effective}' "https://github.com/$repo/releases/latest") || die "could not resolve latest release"
  case "$latest" in
    "https://github.com/$repo/releases/tag/"*/*) die "could not resolve latest release" ;;
    "https://github.com/$repo/releases/tag/"*) tag=${latest##*/}; base="https://github.com/$repo/releases/download/$tag" ;;
    *) die "could not resolve latest release" ;;
  esac
fi

fetch() { curl -q -fsSL --proto "$proto" --proto-redir "$proto" --tlsv1.2 --connect-timeout 30 --max-time 300 --retry 3 --retry-delay 2 "$@"; }
asset="typ0-$host"
tmpdir=$(mktemp -d "${TMPDIR:-/tmp}/typ0-install.XXXXXX") || die "could not create temporary directory"
staged=""
trap 'rm -rf "$tmpdir" "$staged"' EXIT
trap 'exit 130' INT; trap 'exit 143' TERM

fetch "$base/$asset" -o "$tmpdir/$asset" || die "could not download $asset"
fetch "$base/SHA256SUMS" -o "$tmpdir/SHA256SUMS" || die "could not download SHA256SUMS"
expected=$(awk -v a="$asset" '$2 == a { print tolower($1) }' "$tmpdir/SHA256SUMS")
case "$expected" in ""|*[!0-9a-f]*) die "no valid checksum for $asset" ;; esac
[ "${#expected}" -eq 64 ] || die "no valid checksum for $asset"
if command -v sha256sum >/dev/null 2>&1; then actual=$(sha256sum "$tmpdir/$asset" | awk '{ print tolower($1) }')
elif command -v shasum >/dev/null 2>&1; then actual=$(shasum -a 256 "$tmpdir/$asset" | awk '{ print tolower($1) }')
else die "sha256sum or shasum is required"; fi
[ "$actual" = "$expected" ] || die "checksum mismatch for $asset"
bindir="$HOME/.local/bin"
mkdir -p "$bindir" || die "could not create $bindir"
staged=$(mktemp "$bindir/.typ0.XXXXXX") || die "could not create temporary file in $bindir"
cp "$tmpdir/$asset" "$staged" || die "could not copy typ0"
chmod 0755 "$staged" || die "could not make typ0 executable"
mv -f "$staged" "$bindir/typ0" || die "could not install typ0"
staged=""
say "Installed typ0 to $bindir/typ0"
case ":${PATH:-}:" in *":$bindir:"*) exit ;; esac
case "${SHELL:-}" in
  */zsh) add="echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.zshrc" ;;
  */fish) add="fish_add_path ~/.local/bin" ;;
  *) add="echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.bashrc" ;;
esac
say "That folder is not in your PATH yet. Run this once, and open a new terminal:"
say "  $add"
