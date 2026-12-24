#!/usr/bin/env bash
# Installs what tools/build.sh needs on a GitHub runner: LLVM and the pinned Blood toolchain. Blood and the key of the LLVM
# packages are checked against hashes kept here, the packages by apt and Homebrew.
set -euo pipefail
llvm=23
llvm_key=8b2a587ffd672c4687e7581dad4b2f6c1bb2ad6b480cd9771ba2ff48e0b8c75d
blood=0.0.20
case "$(uname -sm)" in
    "Darwin arm64") host=macos-arm64 blood_sum=37dc883a2d77a5331526331da3afc10ed796ebaae739c5d676e05614f3cd4d92 ;;
    "Linux x86_64") host=linux-x86_64 blood_sum=84c56ebaf9043debfb346ecb1e1463bfe58f95ad533884f2b26b890d7d7d91c7 ;;
    "Linux aarch64") host=linux-arm64 blood_sum=0a743a752bc9577bb88f3b4a73ca159025f5397d893754c868adaec1799b280c ;;
    *) echo "unsupported platform: $(uname -sm)" >&2; exit 1 ;;
esac
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

fetch() { # URL FILE SHA256
    curl -fsSL --retry 3 "$1" -o "$2"
    if command -v sha256sum >/dev/null; then echo "$3  $2" | sha256sum -c -; else echo "$3  $2" | shasum -a 256 -c -; fi
}

if [ "$(uname -s)" = Darwin ]; then
    brew install --quiet "llvm@$llvm"
    echo "LLVM_BIN=$(brew --prefix "llvm@$llvm")/bin" >> "${GITHUB_ENV:-/dev/null}"
else
    fetch https://apt.llvm.org/llvm-snapshot.gpg.key "$tmp/llvm.asc" "$llvm_key"
    sudo install -m 0644 "$tmp/llvm.asc" /etc/apt/trusted.gpg.d/apt.llvm.org.asc
    codename="$(. /etc/os-release && echo "$VERSION_CODENAME")"
    echo "deb https://apt.llvm.org/$codename/ llvm-toolchain-$codename-$llvm main" | sudo tee /etc/apt/sources.list.d/llvm.list >/dev/null
    sudo apt-get update -q
    sudo apt-get install -y -q --no-install-recommends "clang-$llvm" "llvm-$llvm" "lld-$llvm" libcurl4-openssl-dev
fi

fetch "https://github.com/anomalyco/blood/releases/download/v$blood/blood-$blood-$host.tar.gz" "$tmp/blood.tar.gz" "$blood_sum"
mkdir -p "$HOME/.blood/bin"
tar -xzf "$tmp/blood.tar.gz" -C "$HOME/.blood/bin"
"$HOME/.blood/bin/blood" --version
echo "$HOME/.blood/bin" >> "${GITHUB_PATH:-/dev/null}"
