#!/bin/sh
# The packed program for macOS unpacks its code when it first runs, so what runs first is kept together. hot.txt lists those functions in groups
# with an empty line between: --version and --help, the first frame, typing. A name that is gone does no harm, a missing one costs a little time.
# usage: hot.sh order ORDER_FILE    prints the order file with the groups first
#        hot.sh pages PROGRAM       prints the pages where the groups end, for the packer
set -eu
hot="$(dirname "$0")/hot.txt"
if [ "$1" = order ]; then cat "$2"; else nm -n "$2" | awk 'NF == 3 { print $3, $1 }'; fi | awk -v mode="$1" '
    # The name without the hashes that change with the code.
    function plain(name) {
        sub(/\$[0-9a-f]+(\.[0-9]+)?$/, "", name)
        if (match(name, /_[0-9a-f]+$/) && RLENGTH > 20) name = substr(name, 1, RSTART - 1)
        sub(/^_blood\$(app_)?/, "", name)
        return name
    }
    function group(name) { return name in of ? of[name] : plain(name) in of ? of[plain(name)] : groups + 1 }
    function offset(hex, i, n) {
        for (i = length(hex) - 7; i <= length(hex); i++) n = n * 16 + index("123456789abcdef", substr(hex, i, 1))
        return n
    }
    NR == FNR { if ($0 == "") groups++; else { of[$0] = groups; listed[++n] = $0 }; next }
    mode == "order" { k = group($1); found[$1] = found[plain($1)] = 1; lines[k] = lines[k] $1 "\n"; next }
    { if (last && last <= groups) end[last] = offset($2); last = group($1) }
    END {
        # The functions of the C files are not in the order file.
        for (i = 1; mode == "order" && i <= n; i++) if (!(listed[i] in found)) lines[of[listed[i]]] = lines[of[listed[i]]] listed[i] "\n"
        for (k = 1; k <= groups + 1; k++) printf "%s", lines[k]
        for (k = 1; mode == "pages" && k <= groups; k++) printf "%d%s", int((end[k] + 16383) / 16384), (k < groups ? "," : "\n")
    }' groups=1 "$hot" -
