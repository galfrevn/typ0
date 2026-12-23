"""Orders functions so that similar ones are neighbors, which packs about 1% smaller.

usage: order.py OBJECT ORDER_FILE [READELF]
An ELF object needs llvm-readelf and one section per function.
"""
import subprocess, sys, struct, collections, re


def macho(obj):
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
    return fns


def elf(obj, readelf):
    data = open(obj, "rb").read()
    step = 4 if data[18] == 183 else 1
    show = lambda flag: subprocess.run([readelf, flag, "-W", obj], capture_output=True, text=True, check=True).stdout.splitlines()
    sections = {}
    for line in show("-S"):
        m = re.match(r"\s*\[\s*(\d+)\]\s+\.text\S*\s+PROGBITS\s+\S+\s+(\S+)\s+(\S+)", line)
        if m: sections[m[1]] = (int(m[2], 16), int(m[3], 16))
    fns = []
    for line in show("-s"):
        p = line.split()
        if len(p) == 8 and p[3] == "FUNC" and p[6] in sections:
            at, size = sections[p[6]]
            code = data[at:at + size]
            fns.append((p[7], frozenset(code[i:i + 4] for i in range(0, size - 3, step)), size))
    return fns


obj, out_path = sys.argv[1:3]
fns = elf(obj, sys.argv[3]) if len(sys.argv) > 3 else macho(obj)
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
