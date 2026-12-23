"""Orders functions so that similar ones are neighbors, which LZMA packs about 1% smaller. macOS only.

usage: order.py OBJECT ORDER_FILE
"""
import subprocess, sys, struct, collections
obj, out_path = sys.argv[1:3]
syms = []
for line in subprocess.run(["nm", "-n", obj], capture_output=True, text=True).stdout.splitlines():
    p = line.split(maxsplit=2)
    if len(p) < 3: continue
    a, t, n = p
    if t in "tT" and not n.startswith("ltmp"): syms.append((int(a, 16), n))
otool = subprocess.run(["otool", "-l", obj], capture_output=True, text=True).stdout.split("sectname __text")[1]
f = {k: int(v, 0) for k, v in (l.split()[:2] for l in otool.splitlines()[1:8] if len(l.split()) >= 2) if k in ("addr", "size", "offset")}
text = open(obj, "rb").read()[f["offset"]:f["offset"] + f["size"]]
fns = []
for i, (a, n) in enumerate(syms):
    if a >= f["size"]: continue
    e = syms[i + 1][0] if i + 1 < len(syms) and syms[i + 1][0] <= f["size"] else f["size"]
    w = struct.unpack(f"<{(e - a) // 4}I", text[a:a + (e - a) // 4 * 4])
    fns.append((n, frozenset(zip(w, w[1:])) | frozenset(x for x in w), e - a))
df = collections.Counter(g for _, s, _ in fns for g in s)
idx = collections.defaultdict(list)
for i, (_, s, _) in enumerate(fns):
    for g in s:
        if 1 < df[g] <= 60: idx[g].append(i)
left = set(range(len(fns))); cur = max(left, key=lambda i: fns[i][2]); out = []
recent = []
while left:
    left.discard(cur); out.append(fns[cur][0]); recent = (recent + [cur])[-6:]
    score = collections.Counter()
    for k, r in enumerate(reversed(recent)):
        for g in fns[r][1]:
            if 1 < df[g] <= 60:
                for j in idx[g]:
                    if j in left: score[j] += (6 - k) / df[g]
    if not left: break
    cur = max(score, key=lambda j: score[j] / (fns[j][2] + 64) ** 0.5) if score else max(left, key=lambda i: fns[i][2])
open(out_path, "w").write("\n".join(out) + "\n")
