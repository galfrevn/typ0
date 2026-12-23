"""Rewrites Blood's LLVM IR for size. Blood marks no function minsize, aligns many to 64 bytes and builds a message for each trap.

Every bounds, overflow and ownership check stays; a failed one stops the program without a message.
Runtime diagnostics that a release build never enables (profiler, heap guard, lockdep, pool workers,
crash handler) are stubbed so opt can drop their code.
"""
import re, sys

src, dst = sys.argv[1:3]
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
out, skip, declared = [], False, False
for line in open(src):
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
open(dst, "w").write("".join(out))
