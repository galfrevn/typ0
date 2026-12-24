#!/bin/sh
# The packed program for macOS unpacks its code when it first runs, so what runs first is kept together. hot.txt lists those functions in groups
# with an empty line between: options that answer and leave; the first screen; typing and leaving; a first prompt. A function that is missing in
# the list costs some time at its first call. A name that the program does not have is an error, unless it ends in a hash, which changes with types.
# usage: hot.sh order ORDER_FILE    prints the order file with the groups first
#        hot.sh pages PROGRAM       prints the pages where the groups end, for the packer
set -eu
hot="$(dirname "$0")/hot.txt"
if [ "$1" = order ]; then cat "$2"; else nm -n "$2" | awk 'NF == 3 { print $3, $1 }'; fi | awk -v mode="$1" '
    # The name without the hashes and numbers that change with the code.
    function plain(name) {
        sub(/\.[0-9]+$/, "", name)
        sub(/\$[0-9a-f]+$/, "", name)
        if (hashed(name)) name = substr(name, 1, RSTART - 1)
        sub(/^_blood\$(app_)?/, "", name)
        return name
    }
    function hashed(name) { return match(name, /_[0-9a-f]+$/) && RLENGTH > 20 }
    # The shared starts and ends of functions run with whatever runs first.
    function group(name) { return name ~ /^_OUTLINED_FUNCTION_/ ? 1 : name in of ? of[name] : plain(name) in of ? of[plain(name)] : groups + 1 }
    function offset(hex, i, n) {
        for (i = length(hex) - 7; i <= length(hex); i++) n = n * 16 + index("123456789abcdef", substr(hex, i, 1))
        return n
    }
    NR == FNR { if ($0 == "") groups++; else { of[$0] = groups; listed[++n] = $0 }; next }
    { found[$1] = found[plain($1)] = 1; k = group($1) }
    mode == "order" { lines[k] = lines[k] $1 "\n"; next }
    { if (last && last <= groups) end[last] = offset($2); last = k }
    END {
        for (i = 1; i <= n; i++) if (!(listed[i] in found)) {
            # The order file does not have the functions of the C files.
            if (mode == "order") lines[of[listed[i]]] = lines[of[listed[i]]] listed[i] "\n"
            else if (!hashed(listed[i]) && listed[i] !~ /\$/) { print "hot.txt: the program has no " listed[i] > "/dev/stderr"; bad = 1 }
        }
        if (bad) exit 1
        for (k = 1; k <= groups + 1; k++) printf "%s", lines[k]
        for (k = 1; mode == "pages" && k <= groups; k++) printf "%d%s", int((end[k] + 16383) / 16384), (k < groups ? "," : "\n")
    }' groups=1 "$hot" -
