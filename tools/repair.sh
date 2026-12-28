#!/bin/sh
# Usage from a clean Git root: repair.sh 'sh check.sh' 'fix the parser' [-n 2]
# AGENT_BIN is the executable. REPAIR_STORE is a trusted, private folder per project outside the checkout.
set -eu
umask 077
die() { printf '%s\n' "$*" >&2; exit 2; }
[ "$#" -ge 2 ] && [ -n "$1" ] && [ -n "$2" ] || die "expected a check and a prompt"
check=$1 prompt=$2
shift 2
case ${AGENT_BIN:-} in /*) [ -x "$AGENT_BIN" ] || die "cannot run AGENT_BIN" ;; *) die "set AGENT_BIN to an absolute path" ;; esac
case ${REPAIR_STORE:-} in /*) ;; *) die "set REPAIR_STORE to an absolute path" ;; esac

# Never let a flag apply a patch to the original checkout.
options() {
    while [ "$#" -gt 0 ]; do
        case $1 in
            -n|-m|--model|--max-time|--timeout|--max-cost|--retries)
                [ "$#" -ge 2 ] && [ -n "$2" ] || die "missing value for $1"
                shift 2 ;;
            --smallest) shift ;;
            *) die "unsupported repair option: $1" ;;
        esac
    done
}
options "$@"

root=$(git rev-parse --show-toplevel)
[ "$root" = "$(pwd -P)" ] || die "run from the root of the checkout"
base=$(git rev-parse --verify HEAD)
unchanged() {
    current=$(git rev-parse --verify HEAD) || return 1
    changes=$(git status --porcelain --untracked-files=normal) || return 1
    [ "$current" = "$base" ] && [ -z "$changes" ]
}
unchanged || die "repair needs a clean checkout"
case "$REPAIR_STORE/" in "$root/"*) die "keep REPAIR_STORE outside the project" ;; esac
mkdir -p "$REPAIR_STORE"
store=$(cd "$REPAIR_STORE" && pwd -P)
unset REPAIR_STORE
case "$store/" in "$root/"*) die "keep REPAIR_STORE outside the project" ;; esac
key=$(printf '%s\0%s\0' "$check" "$prompt" | git hash-object --stdin)
proof="$store/$key.proof"
work=$(mktemp -d "$store/.repair.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
patch="$work/change.patch"

# A cache hit is only a candidate. Run the same independent check again on this checkout.
prove() {
    "$AGENT_BIN" race --prove --check "$check" "$@" </dev/null >"$patch"
}
saved=""
if [ -f "$proof" ]; then
    read -r id <"$proof" || id=""
    case "$id" in
        ''|*[!0-9a-f]*) ;;
        *) saved="$store/$id.patch" ;;
    esac
fi
if [ -n "$saved" ] && [ -s "$saved" ] && [ "$(git hash-object --no-filters "$saved")" = "$id" ]; then
    if prove --replay "$saved" "$@"; then
        echo "Reverified a saved repair without a model" >&2
    else
        code=$?
        [ "$code" = 1 ] || exit "$code"
        echo "Saved repair did not pass, trying a new one" >&2
        prove "$@" -- "$prompt"
    fi
else
    prove "$@" -- "$prompt"
fi
[ -s "$patch" ] || die "no verified patch"
unchanged || die "checkout changed during verification"
git apply --check "$patch"
id=$(git hash-object --no-filters "$patch")
# Publish the record last so concurrent readers always get a complete patch.
printf '%s\nbase %s\ncheck %s\n' "$id" "$base" "$check" >"$work/proof"
mv "$patch" "$store/$id.patch"
mv "$work/proof" "$proof"
printf 'Verified against %s. Saved in %s/%s.patch\n' "$base" "$store" "$id" >&2
cat "$store/$id.patch"
