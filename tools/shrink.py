"""Makes Blood's LLVM IR small. Two passes around the optimizer:

  shrink.py early IN.ll OUT.ll   minsize on every function, traps without messages, one shared body for each expanded push
  shrink.py late  IN.ll OUT.ll   duplicate tests before frees go away, decoding a str becomes a shared call

Every bounds, overflow and ownership check stays; a failed one stops the program without a message.
"""
import collections, re, sys

TRAP = re.compile(r"define .*@(?:__blood_trap_\w+|__blood_rt_trap|__blood_blame)\(")
# Diagnostics a release never shows: the crash unwinder and the profiler's exit hook.
STUBS = [(re.compile(r"define .*@__blood_unwind_write(?:_body)?\("), "ret void"),
         (re.compile(r"define .*@blood_rt_profile_exit\("), "ret void"),
         (re.compile(r'define .*@"blood\$std\.rt\.profile_process_exit\$'), "ret i8 0")]
# Runtime features driven only by BLOOD_* environment knobs, plus the crash handler.
STUBS += [(re.compile(r"define .*@__blood_rt_init\("), "ret void"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_sanitize_flags\$'), "ret i64 6442450944"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_sanitize_init\$'), "ret i64 6442450944"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_prof_init_env_with\$'), "ret i1 false"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_prof_init_env\$'), "ret i1 false"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_prof_try_late_init\$'), "ret i64 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_prof_register_exit\$'), "ret i8 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_prof_init_retain_with\$'), "ret i8 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_prof_retain_ptr\$'), "ret i64 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_prof_retain_slab_kept\$'), "ret i8 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_prof_record_alloc\$'), "ret i8 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_prof_record_site\$'), "ret i8 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_prof_live_alloc\$'), "ret i8 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_prof_live_free\$'), "ret i8 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.prof_mark_incomplete\$'), "ret i8 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.prof_table_insert_callers\$'), "ret i8 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.lockdep_capture_env\$'), "ret i1 false"),
          (re.compile(r'define .*@"blood\$std\.rt\.lockdep_register_atfork\$'), "ret i8 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.lockdep_ensure_atfork_impl\$'), "ret i1 false"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_guard_alloc\$'), "ret i64 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_guard_free\$'), "ret i8 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_guard_holds\$'), "ret i1 false"),
          (re.compile(r'define .*@"blood\$std\.rt\.guard_ensure\$'), "ret i64 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.guard_read_knobs\$'), "ret { i64, i64 } zeroinitializer"),
          (re.compile(r'define .*@"blood\$std\.rt\.guard_knobs_word\$'), "ret i64 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.pool_env_limit\$'), "ret i64 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.pool_env_limit_mt\$'), "ret i64 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.pool_state\$'), "ret i32 0"),
          (re.compile(r'define .*@"blood\$std\.rt\.host_multi_threaded\$'), "ret i1 false"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_scrub_enabled\$'), "ret i1 false"),
          (re.compile(r'define .*@"blood\$std\.rt\.rt_nocache_enabled\$'), "ret i1 false")]


def trim(text):
    out, skip, declared = [], False, False
    for line in text.splitlines(True):
        if skip:
            skip = not line.startswith("}")
            continue
        if line.startswith("@__blood_rt_tls = "):
            # Same flags as the sanitizer latch gives a single-threaded host with no knobs.
            line = re.sub(r"(\{ i64 )(\d+)(,)", lambda m: m.group(1) + str(int(m.group(2)) | 2147483648) + m.group(3), line, count=1)
        if line.startswith("attributes #") and "nocallback" not in line:
            line = line.replace("alwaysinline ", "").replace("inlinehint ", "")
            line = re.sub(r' "(?:probe-stack|stack-probe-size)"="[^"]*"', "", line).replace('"frame-pointer"="non-leaf"', '"frame-pointer"="none"')
            line = line.replace("= { ", "= { minsize optsize ", 1)
        elif line.startswith("define "):
            line = re.sub(r" align \d+ \{$", " {", line)
            body = "call void @llvm.trap()\n  unreachable" if TRAP.match(line) else next((b for p, b in STUBS if p.match(line)), None)
            if body:
                out.append(line + "  " + body + "\n}\n")
                skip = True
                continue
        elif not line.startswith("@"):
            line = re.sub(r"@\.site_[\w.\-]+", "null", line)
        declared |= line.startswith("declare void @llvm.trap()")
        out.append(line)
    if not declared:
        out.append("\ndeclare void @llvm.trap()\n")
    return "".join(out)


def fold(t):
    stat = collections.Counter()
    # aliasing hints that keep values alive and block the rewrites below
    t = re.sub(r'  call void @llvm\.assume\(i1 true\) \[ "separate_storage"[^\n]*\n', '', t)
    # ---- str.push
    m = re.search(r'@("blood\$std\.rt\.str_push_slow_place\$[0-9a-f]+")', t)
    slow = m.group(1) if m else None
    out, pos = [], 0
    for m in re.finditer(r"  br i1 %sp_pos_(\d+), label %sp_chk_\1, label %sp_slow_\1[^\n]*\n", t):
        k = m.group(1)
        end = t.find("\n}\n", m.end())
        s = re.search(rf"%sp_ng_{k} = getelementptr inbounds {{ ptr, i64, i64 }}, ptr (\S+), i64 0, i32 1", t[max(0, m.start() - 4000):m.start()])
        i = t.find(f"\nsp_slow_{k}:", m.end(), end); d = t.find(f"\nsp_done_{k}:", m.end(), end)
        if not s or i < 0 or d < 0 or not slow: stat["str skip"] += 1; continue
        blk = t[i:t.find("\n\n", i)]
        c = re.search(re.escape(slow) + r"\(i64 (\S+), i64 (\S+), i64 (\S+), i64 [^)]*\)", blk)
        dn = t[d:d + 300].split("\n")
        if not c or " phi " in (dn[2] if len(dn) > 2 else ""): stat["str skip"] += 1; continue
        src = re.search(re.escape(c.group(2)) + r" = ptrtoint ptr (\S+) to i64", blk)
        if not src: stat["str skip"] += 1; continue
        out.append(t[pos:m.start()])
        out.append(f"  call fastcc void @typ0_str_push(ptr {s.group(1)}, ptr {src.group(1)}, i64 {c.group(3)})\n  br label %sp_done_{k}\n")
        pos = m.end(); stat["str"] += 1
    out.append(t[pos:]); t = "".join(out)
    # ---- str.push of another text; it may be a part of the target, so memmove
    m = re.search(r'@("blood\$std\.rt\.str_push_bytes\$[0-9a-f]+")', t)
    any_text = m.group(1) if m else None
    out, pos = [], 0
    for m in re.finditer(r"  br i1 %sp_go_(\d+), label %sp_fast_\1, label %sp_slow_\1[^\n]*\n", t):
        k = m.group(1)
        end = t.find("\n}\n", m.end())
        i = t.find(f"\nsp_slow_{k}:", m.end(), end)
        blk = t[i:t.find("\n\n", i)] if i > 0 else ""
        c = any_text and re.search(re.escape(any_text) + r"\(i64 (\S+), i64 (\S+), i64 (\S+), i64 [^)]*\)", blk)
        src = c and re.search(re.escape(c.group(2)) + r" = ptrtoint ptr (\S+) to i64", blk)
        s = re.search(rf"%sp_cur_{k} = load {{ ptr, i64, i64 }}, ptr (\S+), align 8", blk)
        fast = t[m.end():i] if i > 0 else ""
        if not (c and src and s) or f"%sp_tail_{k}" not in fast or fast.count("\n\n") > 1 or f"br label %sp_done_{k}" not in fast: continue
        out.append(t[pos:m.start()])
        out.append(f"  call fastcc void @typ0_str_add(ptr {s.group(1)}, ptr {src.group(1)}, i64 {c.group(3)})\n  br label %sp_done_{k}\n")
        pos = m.end(); stat["add"] += 1
    out.append(t[pos:]); t = "".join(out)
    # ---- Vec.push
    out, pos = [], 0; helpers = {}
    for m in re.finditer(r"  br i1 %bpfull_(\d+), label %bp_grow_\1, label %bp_write_\1[^\n]*\n", t):
        k = m.group(1); end = t.find("\n}\n", m.end())
        a = t.find(f"\nbp_alloc_{k}:", m.end(), end); w = t.find(f"\nbp_write_{k}:", m.end(), end)
        if a < 0 or w < 0: stat["vec skip"] += 1; continue
        ab = t[a:t.find("\n\n", a)]; we = t.find("\n\n", w); wb = t[w:we]
        c = re.search(r'call fastcc \{ i64, i64 \} @("blood\$std\.rt\.buf_grow[^"]+")\(([^)]*)\)', ab)
        sl = re.search(rf"store ptr %bpgrh_{k}, ptr (\S+), align 8", ab)
        ph = re.search(rf"  %bpwh_{k} = phi ptr [^\n]*\n", wb)
        ge = re.search(rf"  %bpwep_{k} = getelementptr inbounds ([^\n]*), ptr %bpwh_{k}, i64 %bp{k}_l\n", wb)
        st = re.search(rf"  store i64 %bpwant_{k}, ptr %bpwh_{k}_lp[^\n]*\n", wb)
        args = [x.strip() for x in c.group(2).split(",")] if c else []
        if not (c and sl and ph and ge and st) or len(re.findall(rf"%bpwh_{k}\b(?!_lp)", wb)) != 2 or len(re.findall(rf"%bpwant_{k}\b", t[m.end():end])) != 2 or not all(re.fullmatch(r"i\d+ -?\d+", x) for x in args[3:-1]):
            stat["vec skip"] += 1; continue
        key = (c.group(1), len(args)); name = helpers.setdefault(key, f"@typ0_slot{len(helpers)}")
        extra = "".join(", " + x for x in args[3:-1])
        nb = wb.replace(ph.group(0), "").replace(ge.group(0), f"  %bpwep_{k} = call fastcc ptr {name}(ptr {sl.group(1)}{extra})\n").replace(st.group(0), "")
        nb = re.sub(rf"  %bpwant_{k} = [^\n]*\n", "", nb)
        out.append(t[pos:m.start()]); out.append(f"  br label %bp_write_{k}\n"); out.append(t[m.end():a])
        # the grow blocks stay, unreachable, but must not branch into the block that lost its phi
        out.append(ab.replace(f"br label %bp_write_{k}", "unreachable")); out.append(t[a + len(ab):w]); out.append(nb); pos = we; stat["vec"] += 1
    out.append(t[pos:]); t = "".join(out)
    add = []
    for name, callee, used in (("push", slow, stat["str"]), ("add", any_text, stat["add"])):
        if not used: continue
        add.append(f"""
define internal fastcc void @typ0_str_{name}(ptr nonnull %s, ptr %src, i64 %n) minsize optsize noinline nounwind {{
  %tmp = alloca {{ ptr, i64, i64 }}, align 8
  %lp = getelementptr inbounds {{ ptr, i64, i64 }}, ptr %s, i64 0, i32 1
  %cp = getelementptr inbounds {{ ptr, i64, i64 }}, ptr %s, i64 0, i32 2
  %l = load i64, ptr %lp, align 8
  %c = load i64, ptr %cp, align 8
  %heap = icmp sgt i64 %c, 0
  %sum = add i64 %l, %n
  %fits = icmp ule i64 %sum, %c
  %ok = and i1 %heap, %fits
  br i1 %ok, label %fast, label %slow
fast:
  %d = load ptr, ptr %s, align 8
  %e = getelementptr inbounds i8, ptr %d, i64 %l
  call void @llvm.memmove.p0.p0.i64(ptr align 1 %e, ptr align 1 %src, i64 %n, i1 false)
  store i64 %sum, ptr %lp, align 8
  ret void
slow:
  %cur = load {{ ptr, i64, i64 }}, ptr %s, align 8
  store {{ ptr, i64, i64 }} %cur, ptr %tmp, align 8
  %ti = ptrtoint ptr %tmp to i64
  %si = ptrtoint ptr %src to i64
  %new = call fastcc {{ ptr, i64, i64 }} @{callee}(i64 %ti, i64 %si, i64 %n, i64 0)
  store {{ ptr, i64, i64 }} %new, ptr %s, align 8
  ret void
}}
""")
    for (callee, n), name in helpers.items():
        ps = [f"i64 %a{i}" for i in range(n - 4)]
        add.append(f"""
define internal fastcc ptr {name}(ptr nonnull %s{"".join(", " + p for p in ps)}) minsize optsize noinline nounwind {{
  %lp = getelementptr inbounds {{ ptr, i64, i64 }}, ptr %s, i64 0, i32 1
  %cp = getelementptr inbounds {{ ptr, i64, i64 }}, ptr %s, i64 0, i32 2
  %h = load ptr, ptr %s, align 8
  %l = load i64, ptr %lp, align 8
  %c = load i64, ptr %cp, align 8
  %full = icmp uge i64 %l, %c
  br i1 %full, label %grow, label %write
grow:
  %bad = icmp eq i64 %l, -1
  br i1 %bad, label %oom, label %alloc
oom:
  call void @llvm.trap()
  unreachable
alloc:
  %hi = ptrtoint ptr %h to i64
  %r = call fastcc {{ i64, i64 }} @{callee}(i64 %hi, i64 %l, i64 %c{"".join(", " + p for p in ps)}, i64 0)
  %r0 = extractvalue {{ i64, i64 }} %r, 0
  %r1 = extractvalue {{ i64, i64 }} %r, 1
  %nh = inttoptr i64 %r0 to ptr
  store ptr %nh, ptr %s, align 8
  store i64 %r1, ptr %cp, align 8
  br label %write
write:
  %b = phi ptr [ %h, %0 ], [ %nh, %alloc ]
  %l1 = add nuw i64 %l, 1
  store i64 %l1, ptr %lp, align 8
  %off = mul i64 %l, %a0
  %e = getelementptr inbounds i8, ptr %b, i64 %off
  ret ptr %e
}}
""")
    if "declare void @llvm.memmove.p0.p0.i64(" not in t: add.append("\ndeclare void @llvm.memmove.p0.p0.i64(ptr, ptr, i64, i1)\n")
    return t + "".join(add)


def guards(t):
    """Blood tests whether there is something to free before it calls the drop function, which tests it again. The first test lets
    LLVM remove calls that do nothing, so it goes only after the optimizer has run."""
    drops = set(re.findall(r"@(__blood_drop_t_(?:Str|Buf_u8)_[0-9a-f]+)", t))
    heads = {m.group(1).strip('"') for m in re.finditer(
        r"(?m)^([\w.\"$\-]+):[^\n]*\n\s*(?:tail |musttail )?call fastcc void @(__blood_drop_t_\w+)\(", t) if m.group(2) in drops}
    label = r'%("[^"]+"|[\w.\-$]+)'
    t = re.sub(rf"br i1 %srdeep_[\w.]+, label {label}, label {label}", r"br i1 true, label %\1, label %\2", t)
    return re.sub(rf"br i1 %sdst_[\w.]+, label {label}, label {label}",
                  lambda m: f"br i1 false, label %{m.group(1)}, label %{m.group(2)}" if m.group(2).strip('"') in heads else m.group(0), t)


SSO = "-6917529027641081856"; BOR = "-5764607523034234880"
# Anything between the loads and the call that may write memory.
TOUCHES = re.compile(r"^\s*(?:store|(?:%\S+ = )?(?:tail |musttail )?call (?!.*@llvm\.(?:lifetime|assume|experimental)))")


def view(t):
    st = collections.Counter(); out = []; pos = 0; uid = 0
    for fm in re.finditer(r"(?ms)^define [^\n]*\{\n.*?^\}\n", t):
        f = fm.group(0)
        if SSO not in f or "@typ0_" in f.split("(", 1)[0]: continue
        defs = dict(re.findall(r"(?m)^  (%[\w.$\"\-]+) = (.*)$", f))
        lines = f.split("\n"); at = {}
        blk = 0; block = {}
        for i, l in enumerate(lines):
            if re.match(r'^[\w."$\-]+:', l): blk = i
            m = re.match(r"^  (%[\w.$\"\-]+) = ", l)
            if m: at[m.group(1)] = i; block[m.group(1)] = blk
        def load(v, ty):
            m = re.match(rf"load {ty}, ptr (%[\w.$\"\-]+)", defs.get(v, "")); return m.group(1) if m else None
        def split(p):   # pointer as (root, constant offset)
            o = 0
            while True:
                m = re.match(r"getelementptr (?:inbounds )?(?:nuw )?i8, ptr (%[\w.$\"\-]+), i64 (\d+)$", defs.get(p, ""))
                if not m: return p, o
                p = m.group(1); o += int(m.group(2))
        def short_len(v, cap):   # (cap >> 56) & 31
            m = re.match(r"and i64 (%[\w.$\"\-]+), 31$", defs.get(v, ""))
            return bool(m) and re.match(rf"lshr i64 {re.escape(cap)}, 56$", defs.get(m.group(1), "")) is not None
        sel = collections.defaultdict(list)
        for v, d in defs.items():
            m = re.match(r"select i1 (%[\w.$\"\-]+), (ptr|i64) ([^,]+), (?:ptr|i64) ([^,]+)$", re.sub(r", !.*$", "", d))
            if m: sel[m.group(1)].append((v,) + m.groups()[1:])
        edits = {}
        for x, d in defs.items():
            m = re.match(rf"icmp slt i64 (%[\w.$\"\-]+), {SSO}$", d)
            if not m: continue
            cap = m.group(1); st["sites"] += 1
            P = N = None
            for v, ty, a, b in sel[x]:
                if ty == "ptr" and load(b, "ptr"): P = (v, a, b)
                if ty == "i64" and load(b, "i64") and short_len(a, cap): N = (v, a, b)
            pc = load(cap, "i64")
            root = pc and split(pc)
            if not root or root[1] < 16 or not (P or N): continue
            root = (root[0], root[1] - 16)
            if P and (split(load(P[2], "ptr") or "") != root or split(P[1]) != root): continue
            if N and split(load(N[2], "i64") or "") != (root[0], root[1] + 8): continue
            vs = [cap, x] + [v for s in (P, N) if s for v in (s[2], s[0])]
            if len({block[v] for v in vs}) != 1: continue
            lo, hi = min(at[v] for v in vs), max(at[v] for v in vs)
            if any(TOUCHES.search(lines[i]) for i in range(lo, hi)): continue
            uid += 1
            got = sorted((s[0] for s in (P, N) if s), key=lambda v: at[v])
            take = {s[0]: f"  {s[0]} = extractvalue {{ ptr, i64 }} %tv{uid}, {n}" for n, s in ((0, P), (1, N)) if s}
            edits[at[got[0]]] = (f"  %tp{uid} = getelementptr inbounds i8, ptr {root[0]}, i64 {root[1]}\n"
                                 f"  %tv{uid} = call preserve_mostcc {{ ptr, i64 }} @typ0_view(ptr %tp{uid})\n{take[got[0]]}")
            for v in got[1:]: edits[at[v]] = take[v]
            st["folded"] += 1
        if edits:
            for i, l in edits.items(): lines[i] = l
            out.append(t[pos:fm.start()]); out.append("\n".join(lines)); pos = fm.end()
    out.append(t[pos:]); t = "".join(out)
    if st["folded"]: t += f"""
define internal preserve_mostcc {{ ptr, i64 }} @typ0_view(ptr readonly captures(ret: address, provenance) %s) minsize optsize noinline nounwind willreturn memory(argmem: read) {{
  %p = load ptr, ptr %s, align 8
  %lp = getelementptr inbounds i8, ptr %s, i64 8
  %l = load i64, ptr %lp, align 8
  %cp = getelementptr inbounds i8, ptr %s, i64 16
  %c = load i64, ptr %cp, align 8
  %x = icmp slt i64 %c, {SSO}
  %h = lshr i64 %c, 56
  %n = and i64 %h, 31
  %rp = select i1 %x, ptr %s, ptr %p
  %rn = select i1 %x, i64 %n, i64 %l
  %a = insertvalue {{ ptr, i64 }} poison, ptr %rp, 0
  %b = insertvalue {{ ptr, i64 }} %a, i64 %rn, 1
  ret {{ ptr, i64 }} %b
}}
"""
    return t


if __name__ == "__main__":
    stage, src, dst = sys.argv[1:4]
    text = open(src).read()
    open(dst, "w").write(fold(trim(text)) if stage == "early" else view(guards(text)))
