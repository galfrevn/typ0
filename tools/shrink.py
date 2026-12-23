"""Rewrites Blood's LLVM IR for size. Blood marks no function minsize, aligns many to 64 bytes and builds a message for each trap.

Every bounds, overflow and ownership check stays; a failed one stops the program without a message.
"""
import re, sys

src, dst = sys.argv[1:3]
TRAP = re.compile(r"define .*@(?:__blood_trap_\w+|__blood_rt_trap|__blood_blame)\(")
# Diagnostics a release never shows: the crash unwinder and the profiler's exit hook.
STUBS = [(re.compile(r"define .*@__blood_unwind_write(?:_body)?\("), "ret void"),
         (re.compile(r"define .*@blood_rt_profile_exit\("), "ret void"),
         (re.compile(r'define .*@"blood\$std\.rt\.profile_process_exit\$'), "ret i8 0")]
out, skip, declared = [], False, False
for line in open(src):
    if skip:
        skip = not line.startswith("}")
        continue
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
open(dst, "w").write("".join(out))
