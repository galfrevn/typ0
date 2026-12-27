"""Time the native Linux, Windows or Android terminal and report 11 samples as JSON."""
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time


def windows(exe):
    import ctypes as c
    import msvcrt

    k = c.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = c.c_void_p

    def check(value):
        if not value:
            raise c.WinError(c.get_last_error())

    machine, native = c.c_ushort(), c.c_ushort()
    check(k.IsWow64Process2(c.c_void_p(-1), c.byref(machine), c.byref(native)))
    pe = exe.read_bytes()
    offset = int.from_bytes(pe[60:64], "little")
    if (pe[:2] != b"MZ" or pe[offset:offset+4] != b"PE\0\0" or c.sizeof(c.c_void_p) != 8
            or int.from_bytes(pe[offset+4:offset+6], "little") != native.value):
        sys.exit("Use a native executable and 64-bit Python")
    arch = {0x8664: "x64", 0xAA64: "arm64"}[native.value]
    stdin, stdout = [os.open(name, os.O_RDWR | os.O_BINARY) for name in ("CONIN$", "CONOUT$")]
    hin, hout = [c.c_void_p(msvcrt.get_osfhandle(fd)) for fd in (stdin, stdout)]
    info = (c.c_ushort * 11)()
    count = c.c_uint()
    ctrl_d = (c.c_uint * 5)(1, 1, 0x440001, 4 << 16, 8)
    check(k.GetConsoleScreenBufferInfo(hout, info))
    cols, rows = info[7] - info[5] + 1, info[8] - info[6] + 1
    buf = c.create_unicode_buffer(info[0] * rows)

    def sample(i, cwd, env):
        marker = f"frame-{i:02}"
        start = time.perf_counter()
        with subprocess.Popen([exe, "-m", marker], stdin=stdin, stdout=stdout, stderr=stdout,
                              cwd=cwd, env=env) as child:
            try:
                while True:
                    check(k.GetConsoleScreenBufferInfo(hout, info))
                    check(k.ReadConsoleOutputCharacterW(hout, buf, len(buf), info[6] << 16, c.byref(count)))
                    elapsed = time.perf_counter() - start
                    if marker in buf[:count.value]:
                        break
                    if elapsed > 10 or child.poll() is not None:
                        raise RuntimeError("Missing prompt: " + buf.value.strip()[-300:])
                    time.sleep(0)
                time.sleep(2)
                # PROCESS_MEMORY_COUNTERS on 64-bit Windows, with WorkingSetSize after PeakWorkingSetSize.
                counters = (c.c_size_t * 9)()
                counters[0] = c.sizeof(counters)
                handle = c.c_void_p(k.OpenProcess(0x410, 0, child.pid))
                check(handle)
                try:
                    check(k.K32GetProcessMemoryInfo(handle, counters, c.sizeof(counters)))
                finally:
                    k.CloseHandle(handle)
                check(k.WriteConsoleInputW(hin, ctrl_d, 1, c.byref(count)))
                child.wait(timeout=5)
                return elapsed, counters[2], child.returncode
            finally:
                if child.poll() is None:
                    child.kill()

    return dict(platform="windows-" + arch, build=sys.getwindowsversion().build,
                memory="WorkingSetSize", cols=cols, rows=rows), sample


def linux(exe):
    import errno
    import select
    import termios

    def prop(key):
        return subprocess.check_output(["/system/bin/getprop", key], text=True).strip()

    arch = os.uname().machine
    elf = exe.read_bytes()
    machine = {"aarch64": 183, "x86_64": 62}.get(arch)
    if elf[:4] != b"\x7fELF" or int.from_bytes(elf[18:20], "little") != machine:
        sys.exit("Expected a native ARM64 or x86-64 Linux executable")
    report = dict(platform="linux-" + arch, pageBytes=os.sysconf("SC_PAGE_SIZE"), memory="VmRSS", cols=120, rows=35)
    if Path("/system/bin/getprop").is_file():
        if arch != "aarch64" or prop("ro.kernel.qemu") == "1" or prop("ro.boot.qemu") == "1":
            sys.exit("Use a physical ARM64 device for Android measurements")
        report.update(platform="android-arm64", android=prop("ro.build.version.release"), model=prop("ro.product.model"))

    def sample(i, cwd, env):
        master, slave = os.openpty()
        try:
            termios.tcsetwinsize(slave, (35, 120))
            start = time.perf_counter()
            proc = subprocess.Popen([exe], stdin=slave, stdout=slave, stderr=slave,
                                    cwd=cwd, env=env, start_new_session=True)
            os.close(slave)
            slave = None
            with proc:
                try:
                    data = b""
                    while b"/help" not in data:
                        left = start + 10 - time.perf_counter()
                        if left <= 0 or not select.select([master], [], [], left)[0]:
                            raise RuntimeError("Missing prompt: " + repr(data[-300:]))
                        data = (data + os.read(master, 65536))[-65536:]
                    elapsed = time.perf_counter() - start
                    time.sleep(2)
                    status = Path(f"/proc/{proc.pid}/status").read_text()
                    kb = next(line.split()[1] for line in status.splitlines() if line.startswith("VmRSS:"))
                    os.write(master, b"\x04")
                    deadline = time.perf_counter() + 5
                    while time.perf_counter() < deadline and proc.poll() is None:
                        if select.select([master], [], [], 0.1)[0]:
                            try:
                                if not os.read(master, 65536):
                                    break
                            except OSError as e:
                                if e.errno != errno.EIO:
                                    raise
                                break
                    proc.wait(timeout=1)
                    return elapsed, int(kb) * 1024, proc.returncode
                finally:
                    if proc.poll() is None:
                        proc.kill()
        finally:
            if slave is not None:
                os.close(slave)
            os.close(master)

    return report, sample


def main(exe):
    size = exe.stat().st_size
    if size >= 307200:
        sys.exit(f"Executable exceeds size budget ({size} bytes)")
    report, sample = windows(exe) if os.name == "nt" else linux(exe)
    frames, memory = [], []
    for i in range(12):
        with tempfile.TemporaryDirectory() as root:
            work = Path(root) / "work"
            work.mkdir()
            env = {k: os.environ[k] for k in ("PATH", "TEMP", "TMP", "TMPDIR", "SystemRoot", "ComSpec",
                                              "PREFIX", "SHELL", "LD_LIBRARY_PATH", "LD_PRELOAD") if k in os.environ}
            env.update(HOME=root, USERPROFILE=root, TERM="xterm-256color", LANG="en_US.UTF-8")
            elapsed, rss, code = sample(i, work, env)
            if code or rss <= 0:
                sys.exit(f"Bad sample, exit {code}, memory {rss} bytes")
            if i:
                frames.append(round(elapsed * 1000, 3))
                memory.append(rss)
    report.update(bytes=size, sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                  screenMs=frames, rssBytes=memory, idleSeconds=2,
                  medianMs=statistics.median(frames), medianBytes=statistics.median(memory))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    # Keep the caller's console intact. One hidden console hosts all Windows launches.
    if os.name == "nt" and len(sys.argv) == 2:
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        result = subprocess.run([sys.executable, __file__, sys.argv[1], "--console"],
                                creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup,
                                capture_output=True)
        sys.stderr.buffer.write(result.stderr)
        sys.stdout.buffer.write(result.stdout)
        sys.exit(result.returncode)
    if len(sys.argv) == 2 or (os.name == "nt" and sys.argv[2:] == ["--console"]):
        main(Path(sys.argv[1]).resolve(strict=True))
    else:
        sys.exit("Usage: python tools/benchmark.py EXECUTABLE")
