#!/usr/bin/env bash
# temporary: each and race on Linux
T=$PWD/build/typ0; G=$PWD/tools/ci/tmp-gw.py
python3 "$G" 8123 & GW=$!; sleep 1
export AI_GATEWAY_API_KEY=x TYP0_BASE_URL=http://127.0.0.1:8123/v1 TYP0_MODEL=m
suite() {
W=$(mktemp -d "$1/w.XXXX"); export HOME=$W/home; mkdir -p "$HOME" "$W/repo"; cd "$W/repo"; export PWD; STATE=$HOME/.local/state/typ0
git init -q .; git config user.name t; git config user.email t@t; for i in 1 2 3; do echo start > f$i; done; echo build/ > .gitignore; git add -A; git commit -qm one; echo mine > dirty; mkdir build; echo keep > build/out; dd if=/dev/zero of=build/big bs=1M count=64 2>/dev/null
echo "== shared"; for i in $(seq 60); do echo "FILE:s$i"; done | $T each -j 60 "do {}" >/dev/null 2>e; echo "exit $?"; tail -1 e; ls s* | wc -l; git clean -fdq -e dirty -e build
echo "== isolated"; df -T . | tail -1; before=$(df --output=used . | tail -1); printf 'FILE:f1\nFILE:f2 FAILALWAYS\nFILE:f3 BASH:ls build > seen; git commit -qam x\n' | $T each --isolated --full-access --retries 0 "do {}" --check 'grep -q done $(echo {} | sed "s/FILE:\([^ ]*\).*/\1/")' >/dev/null; echo "exit $?"; git status --short; cat f1 f2 f3 seen; ls "$STATE/patches"; sleep 1; echo "left: $(ls "$STATE/runs")"
echo "== race"; $T race -n 3 -y "FILE:f2 FAILFIRST" --check 'grep -q done f2' </dev/null >/dev/null; echo "exit $?"; cat f2
echo "== worktree"; git worktree add -q ../wt; cd ../wt; export PWD; h=$(git rev-parse HEAD; sha1sum < "$(git rev-parse --git-dir)/index"); $T race -n 2 -y --full-access "FILE:f1 BASH:git add -A; git commit -qm agent" --check 'grep -q done f1' </dev/null >/dev/null; echo "exit $?"; [ "$h" = "$(git rev-parse HEAD; sha1sum < "$(git rev-parse --git-dir)/index")" ] && echo "index and HEAD as before"; git status --short; cd ../repo; export PWD
echo "== a check that wants to write elsewhere"; mkdir "$W/out"; printf 'FILE:z1\n' | $T each --isolated --retries 0 "do {}" --check "echo x > $W/out/x; echo x > $W/repo/f1; echo y > here; cat here; ls $W/out" 2>e >r; echo "exit $?"; cat e; grep -o '"error":"[^"]*"' r | cut -c1-300; ls "$W/out"; cat f1
echo "== ctrl+c and a crash"; printf 'FILE:a BASH:sleep 44\nFILE:b BASH:sleep 45\n' | $T each --isolated --full-access "do {}" >/dev/null 2>e & P=$!; sleep 3; du -sh "$STATE/runs" | cut -f1; kill -INT $P; wait $P; echo "exit $?"; cat e; sleep 1.5; echo "left: $(ls "$STATE/runs") $(pgrep -x sleep | wc -l)"
printf 'FILE:a BASH:sleep 46\n' | $T each --isolated --full-access "do {}" >/dev/null 2>&1 & P=$!; sleep 3; kill -9 $P; wait $P 2>/dev/null; echo "left: $(ls "$STATE/runs")"; echo FILE:c | $T each --isolated "do {}" >/dev/null 2>&1; sleep 1.5; echo "left: $(ls "$STATE/runs") sleep: $(pgrep -x sleep | wc -l)"; pkill -x sleep; cd /
}
mkdir -p "$HOME/fleet-test"; REAL=$HOME; suite "$REAL/fleet-test"
if command -v mkfs.btrfs >/dev/null || sudo apt-get install -qqy btrfs-progs >/dev/null 2>&1; then
    truncate -s 1G /tmp/b.img; mkfs.btrfs -q /tmp/b.img; sudo mkdir -p /mnt/b; sudo mount -o loop /tmp/b.img /mnt/b; sudo chmod 777 /mnt/b; echo "#### btrfs"; suite /mnt/b
fi
kill $GW
