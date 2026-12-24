#!/bin/sh
# The packed program unpacks its code when it first runs, so what runs first is kept together. hot.txt lists those functions in groups with an
# empty line between: options that answer and leave; the first screen; typing and leaving; a first prompt and its answer; the common
# tools. After those come the features below, each a group of its own, and before them what has no feature. A function that is missing in the list
# costs some time at its first call. A name that the program does not have is an error, unless it ends in a hash, which changes with types.
# usage: hot.sh record             makes the list again, after changes to the code: builds typ0, starts it in many ways, writes hot.txt
#        hot.sh order ORDER_FILE    prints the order file by groups. Each but the first starts with a function that shrink2 makes up: typ0_part_N, or
#                                   typ0_page_N if it needs pages of its own, or typ0_later_N if its constants do, too, as they are unpacked later
#        hot.sh pages PROGRAM       prints for the packer where the groups start after the first one, a slash, and where mix_unpack is
#        hot.sh uses MAP ASSEMBLY   prints for the packer which constants each function can get at, also by way of others and of data: the address of
#                                   the function, that of the constant, and its size. MAP is what the linker writes with -map
#        hot.sh list PROGRAM        prints the list that `record` writes
set -eu
here="$(dirname "$0")"
hot="$here/hot.txt"
# What long conversations use sooner or later goes with the tools: a block that unpacks late does so when the program is at its largest.
with_tools='ask prune compact spill'
features='fleet subagent race activity detached clone|mcp websearch html schema acp|commit upgrade images|tui picker menu'
names='
    # The name without the hashes and numbers that change with the code.
    function plain(name) {
        sub(/\.[0-9]+$/, "", name)
        sub(/\$[0-9a-f]+$/, "", name)
        if (hashed(name)) name = substr(name, 1, RSTART - 1)
        sub(/^_blood\$(app_)?/, "", name)
        return name
    }
    function hashed(name) { return match(name, /_[0-9a-f]+$/) && RLENGTH > 20 }
'

if [ "$1" = record ]; then
    RECORD=1 exec "$here/../build.sh"
elif [ "$1" = uses ]; then
    awk '
        function offset(hex, i, n) {
            for (i = length(hex) - 7; i <= length(hex); i++) n = n * 16 + index("123456789ABCDEF", substr(hex, i, 1))
            return n
        }
        function reach(name, k, names, n) {
            if (seen[name] == code || (name in runs && name != code)) return
            seen[name] = code
            if (name in at && name != code) print at[code], at[name], size[name]
            n = split(uses[name], names, "\n")
            for (k = 1; k < n; k++) reach(names[k])
        }
        NR == FNR {
            if (/^0x.*\] /) { name = $0; sub(/^[^]]*\] /, "", name); at[name] = offset($1); size[name] = offset($2) }
            next
        }
        /^\t\.(section|text)/ { in_code = /text/; next }
        /^[^ \t.;#].*:/ {
            name = $0
            sub(/:[^:]*$/, "", name)
            gsub(/"/, "", name)
            if (name ~ /^L/) next # a place in a function, or a table of jumps, which the packer sees
            current = name
            if (in_code) runs[name] = 1
            next
        }
        /@(GOT)?PAGE/ || /^\t\.(quad|long)\t.*[_l"]/ {
            name = $0
            sub(/@.*/, "", name)
            sub(/^\t\.(quad|long)\t/, "", name)
            sub(/.*[ \t\[]/, "", name)
            sub(/[-+][0-9]+$/, "", name)
            gsub(/"/, "", name)
            uses[current] = uses[current] name "\n"
        }
        END { for (code in runs) if (code in at) reach(code) }' "$2" "$3"
    exit
elif [ "$1" = list ]; then
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    nm -n "$2" | awk 'NF == 3 && $2 ~ /[tT]/ && $3 !~ /^(ltmp|__mh_)/ { print $3, $1 }' > "$work/symbols"
    cc -std=gnu11 -O2 -Wall -Wextra -o "$work/record" "$here/record.c"
    cp "$2" "$work/program"
    strip "$work/program" 2>/dev/null
    LAUNCHER_FLAGS=-DRECORD "$here/pack.sh" macos "$work/program" "$work/recorder" ""
    "$work/record" "$work/recorder" "$work/symbols" > "$work/ran"
    awk "$names"'
        # Signal handlers cannot wait for a block, and the allocator meets other sizes elsewhere: the first screen brings both. The network thread
        # starts at the first key: its fault makes the launcher unpack what a prompt needs.
        function placed(group, name) {
            if (name ~ /^_(on_(wake|stop|fatal)_signal|proc_sigchld|sys_term_restore|term_cook|write_all_fd|bind_find)$/) return group == 1 ? 1 : 2
            if (name ~ /\$std\.rt\.(slab|buf|cache|str|arena)_/) return group == 1 ? 1 : 2
            if (name ~ /^_mix_/) return 3
            return name == "_lib_thread" ? 4 : group
        }
        $2 ~ /^_OUTLINED_FUNCTION_/ { next }
        { group[++n] = placed($1, $2); name[n] = $2; same[plain($2)]++ }
        END {
            for (g = 1; g <= 5; g++) {
                for (i = 1; i <= n; i++) if (group[i] == g) {
                    # A name that several functions share stays whole, unless only a number tells them apart.
                    listed = same[plain(name[i])] > 1 && name[i] !~ /^[^$]*\.[0-9]+$/ ? name[i] : plain(name[i])
                    if (!(listed in done)) print g, listed
                    done[listed] = 1
                }
            }
        }' "$work/ran" | LC_ALL=C sort | awk 'last && last != $1 { print "" } { print $2; last = $1 }'
    exit
fi
elf=1
if [ "$1" = order ]; then cat "$2"; else nm "$2"; fi | grep -c '^_blood\$app\| _blood\$app' > /dev/null && elf=0
if [ "$1" = order ]; then cat "$2"; else nm -n "$2" | awk 'NF == 3 && $3 !~ /^(_init|_fini|frame_dummy|_start)$|_tm_clones$|_global_dtors_aux$/ && $2 ~ /[tT]/ { print $3, $1 }'; fi | awk -v mode="$1" -v features="$with_tools|$features" -v elf="$elf" "$names"'
    BEGIN {
        count = split(features, lists, "|") - 1
        for (i = 1; i <= count + 1; i++) for (k = split(lists[i], modules, " "); k; k--) feature[modules[k]] = i - 1
    }
    # The shared starts and ends of functions run with whatever runs first.
    # In ELF files names have no underscore in front.
    function key(name) { return elf ? "_" name : name }
    function group(name, short) {
        if (name ~ /^_OUTLINED_FUNCTION_/) return 1
        if (name ~ /^_?mix_/) return 3 # it unpacks what comes later
        if (name in of) return of[name]
        short = plain(name)
        if (short in of) return of[short]
        if (name !~ /^_blood\$app_/) return groups
        sub(/^app\./, "", short)
        sub(/[^a-z].*/, "", short)
        return groups + (short in feature ? feature[short] : count + 1)
    }
    function offset(hex, i, n) {
        for (i = length(hex) - 7; i <= length(hex); i++) n = n * 16 + index("123456789abcdef", substr(hex, i, 1))
        return n
    }
    NR == FNR { if ($0 == "") groups++; else { of[$0] = groups; listed[++n] = $0 }; next }
    $1 ~ /^_?typ0_(part|page|later)_/ { sub(/.*_/, "", $1); start[$1] = offset($2); next }
    $1 ~ /^_?mix_unpack$/ { mixer = "/" offset($2) }
    { name = key($1); found[name] = found[plain(name)] = 1; k = group(name) }
    mode == "order" { lines[k] = lines[k] $1 "\n"; next }
    END {
        for (i = 1; i <= n; i++) if (!(listed[i] in found)) {
            # The order file does not have the functions of the C files.
            if (mode == "order") lines[of[listed[i]]] = lines[of[listed[i]]] substr(listed[i], 1 + elf) "\n"
            else if (!elf && !hashed(listed[i]) && listed[i] !~ /\$/) { print "hot.txt: the program has no " listed[i] > "/dev/stderr"; bad = 1 }
        }
        if (bad) exit 1
        for (k = 1; k <= groups + count + 1; k++) {
            if (mode != "order") { if (k > 1) printf "%d%s", start[k], (k <= groups + count ? "," : mixer "\n"); continue }
            if (k > 1) print (elf ? "" : "_") "typ0_" (k == 3 ? "page" : k > 3 && k <= groups + 1 ? "later" : "part") "_" k
            printf "%s", lines[k]
        }
    }' groups=1 "$hot" -
