#!/usr/bin/env python3
"""Pack typ0 into one runnable file.

usage: pack.py macos --in build/typ0 --out build/typ0-packed [--algo lzma|lzfse]
       pack.py linux --in build/typ0-linux --out build/typ0-linux-packed --arch x86_64|arm64
"""
import argparse
import ctypes
import ctypes.util
import lzma
import os
import shutil
import struct
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LZMA = 0x306
LZFSE = 0x801


class _lzma_options(ctypes.Structure):
    _fields_ = [
        ("dict_size", ctypes.c_uint32), ("pad", ctypes.c_uint32),
        ("preset_dict", ctypes.c_void_p), ("preset_dict_size", ctypes.c_uint32),
        ("lc", ctypes.c_uint32), ("lp", ctypes.c_uint32), ("pb", ctypes.c_uint32),
        ("mode", ctypes.c_int), ("nice_len", ctypes.c_uint32), ("mf", ctypes.c_int),
        ("depth", ctypes.c_uint32), ("ext_flags", ctypes.c_uint32),
        ("ext_size_low", ctypes.c_uint32), ("ext_size_high", ctypes.c_uint32),
        ("reserved_int4", ctypes.c_uint32), ("reserved_int5", ctypes.c_uint32),
        ("reserved_int6", ctypes.c_uint32), ("reserved_int7", ctypes.c_uint32),
        ("reserved_int8", ctypes.c_uint32), ("reserved_enum1", ctypes.c_int),
        ("reserved_enum2", ctypes.c_int), ("reserved_enum3", ctypes.c_int),
        ("reserved_enum4", ctypes.c_int), ("reserved_ptr1", ctypes.c_void_p),
        ("reserved_ptr2", ctypes.c_void_p),
    ]


class _lzma_filter(ctypes.Structure):
    _fields_ = [("id", ctypes.c_uint64), ("options", ctypes.c_void_p)]


def compress_lzma2_arm64(data):
    try:
        lib = ctypes.CDLL(ctypes.util.find_library("lzma") or "liblzma.5.dylib")
        lib.lzma_lzma_preset.argtypes = [ctypes.POINTER(_lzma_options), ctypes.c_uint32]
        lib.lzma_lzma_preset.restype = ctypes.c_uint8
        lib.lzma_stream_buffer_encode.argtypes = [
            ctypes.POINTER(_lzma_filter), ctypes.c_int, ctypes.c_void_p,
            ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_size_t), ctypes.c_size_t,
        ]
        lib.lzma_stream_buffer_encode.restype = ctypes.c_int
        opts = _lzma_options()
        if lib.lzma_lzma_preset(ctypes.byref(opts), 9 | 0x80000000):
            raise ValueError
        opts.lc, opts.lp, opts.pb, opts.mf = 2, 2, 2, 0x12
        opts.nice_len = 32
        opts.dict_size = 1 << 20
        filters = (_lzma_filter * 3)()
        filters[0].id, filters[0].options = 0x0A, None
        filters[1].id = 0x21
        filters[1].options = ctypes.cast(ctypes.byref(opts), ctypes.c_void_p)
        filters[2].id = 0xFFFFFFFFFFFFFFFF
        out = ctypes.create_string_buffer(len(data) + 65536)
        pos = ctypes.c_size_t(0)
        ret = lib.lzma_stream_buffer_encode(
            filters, 0, None, data, len(data), out, ctypes.byref(pos), len(out))
        if ret:
            raise ValueError
        return out.raw[:pos.value]
    except Exception:
        filt = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME,
                 "dict_size": 1 << 20, "lc": 2, "lp": 2, "pb": 2,
                 "mf": lzma.MF_BT2, "nice_len": 32}]
        return lzma.compress(data, format=lzma.FORMAT_XZ, check=lzma.CHECK_NONE, filters=filt)


def macos_trim_and_split(data):
    if len(data) < 32:
        raise SystemExit("bad Mach-O")
    ncmds = struct.unpack_from("<I", data, 16)[0]
    off = 32
    split = None
    fix_end = 0
    for _ in range(ncmds):
        if off + 8 > len(data):
            raise SystemExit("bad Mach-O load commands")
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmdsize < 8 or off + cmdsize > len(data):
            raise SystemExit("bad Mach-O load command size")
        if cmd == 0x19:
            segname = data[off + 8:off + 24].split(b"\0", 1)[0]
            nsects = struct.unpack_from("<I", data, off + 64)[0]
            sec = off + 72
            for _s in range(nsects):
                if sec + 80 > off + cmdsize:
                    raise SystemExit("bad Mach-O section")
                sectname = data[sec:sec + 16].split(b"\0", 1)[0]
                size = struct.unpack_from("<Q", data, sec + 40)[0]
                soff = struct.unpack_from("<I", data, sec + 48)[0]
                if segname == b"__TEXT" and sectname == b"__text":
                    split = soff + size
                sec += 80
        elif cmd == 0x80000034:
            doff, dsize = struct.unpack_from("<II", data, off + 8)
            fix_end = max(fix_end, doff + dsize)
        off += cmdsize
    if split is None or split <= 0 or split >= len(data):
        raise SystemExit("no Mach-O split point")
    # Launcher reads only sections and chained fixups, so blank the rest of __LINKEDIT.
    out = bytearray(data)
    if fix_end and fix_end < len(out):
        out[fix_end:] = b"\0" * (len(out) - fix_end)
    return bytes(out[:split]), bytes(out[split:])


def compress_macos(data, algo):
    if algo == "lzma":
        return compress_lzma2_arm64(data)
    lib = ctypes.CDLL("libcompression.dylib")
    lib.compression_encode_scratch_buffer_size.argtypes = [ctypes.c_int]
    lib.compression_encode_scratch_buffer_size.restype = ctypes.c_size_t
    lib.compression_encode_buffer.argtypes = [
        ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_int
    ]
    lib.compression_encode_buffer.restype = ctypes.c_size_t
    src = ctypes.create_string_buffer(data, len(data))
    cap = len(data) + 65536
    dst = ctypes.create_string_buffer(cap)
    scratch_size = lib.compression_encode_scratch_buffer_size(LZFSE)
    scratch = ctypes.create_string_buffer(scratch_size) if scratch_size else None
    n = lib.compression_encode_buffer(dst, cap, src, len(data), scratch, LZFSE)
    if not n:
        raise SystemExit("compression failed")
    return dst.raw[:n]


def pack_macos(inp, out, algo):
    with open(inp, "rb") as f:
        data = f.read()
    if data[:4] != b"\xcf\xfa\xed\xfe":
        raise SystemExit("input is not a 64-bit Mach-O")
    head, tail = macos_trim_and_split(data)
    c0 = compress_macos(head, algo)
    c1 = compress_macos(tail, algo)
    with tempfile.TemporaryDirectory() as tmp:
        payload = os.path.join(tmp, "payload")
        with open(payload, "wb") as f:
            f.write(struct.pack("<QI", len(data), len(head)) + c0)
        payload_data = os.path.join(tmp, "payload_data")
        with open(payload_data, "wb") as f:
            f.write(c1)
        launcher = os.path.join(tmp, "launcher")
        cmd = [
            "cc", "-target", "arm64-apple-macosx15.0", "-Oz", "-Wall", "-Wextra",
            "-Wl,-dead_strip", "-Wl,-x",
            "-Wl,-sectcreate,__TEXT,__payload," + payload,
            "-Wl,-sectcreate,__DATA_CONST,__payload_data," + payload_data,
            os.path.join(HERE, "macos.c"), "-lcompression", "-o", launcher,
        ]
        if algo == "lzfse":
            cmd.insert(3, "-DPACK_LZFSE")
        subprocess.run(cmd, check=True)
        subprocess.run(["strip", launcher], check=False)
        out = os.path.abspath(out)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        tmp_out = out + ".tmp"
        shutil.copyfile(launcher, tmp_out)
        os.chmod(tmp_out, 0o755)
        os.replace(tmp_out, out)
    print(f"{os.path.basename(out)}: {os.path.getsize(out)} bytes ({algo}, payload {len(c0) + len(c1)} bytes)")


def find_lld():
    env = os.environ.get("LD_LLD") or os.environ.get("BLOOD_LLD")
    if env:
        return env
    for name in ("ld.lld", "rust-lld"):
        path = shutil.which(name)
        if path:
            return path
    home = os.path.expanduser("~")
    root = os.path.join(home, ".rustup", "toolchains")
    if os.path.isdir(root):
        for tool in sorted(os.listdir(root), reverse=True):
            path = os.path.join(root, tool, "lib", "rustlib", "aarch64-apple-darwin", "bin", "rust-lld")
            if os.path.exists(path):
                return path
    raise SystemExit("no lld linker found (set LD_LLD)")


def bcj_x86(data):
    b = bytearray(data)
    n = len(b)
    i = 0
    while i + 4 < n:
        if (b[i] & 0xFE) == 0xE8:
            u = int.from_bytes(b[i + 1:i + 5], "little")
            t = (u + i + 5) & 0xFFFFFFFF
            if ((u >> 24) in (0, 0xFF)) and ((t >> 24) in (0, 0xFF)):
                b[i + 1:i + 5] = t.to_bytes(4, "little")
            i += 5
        else:
            i += 1
    return bytes(b)


def bcj_arm64(data):
    b = bytearray(data)
    n = len(b)
    for i in range(0, n - 3, 4):
        x = int.from_bytes(b[i:i + 4], "little")
        if (x & 0xFC000000) == 0x94000000:
            imm = x & 0x03FFFFFF
            if imm & 0x02000000:
                imm -= 0x04000000
            dest = (i + (imm << 2)) & 0xFFFFFFFF
            x = 0x94000000 | ((dest >> 2) & 0x03FFFFFF)
            b[i:i + 4] = x.to_bytes(4, "little")
        elif (x & 0x9F000000) == 0x90000000:
            imm = (((x >> 5) & 0x7FFFF) << 2) | ((x >> 29) & 3)
            page = ((i >> 12) + imm) & 0x1FFFFF
            x = (x & 0x9F00001F) | (((page >> 2) & 0x7FFFF) << 5) | ((page & 3) << 29)
            b[i:i + 4] = x.to_bytes(4, "little")
    return bytes(b)


LZMA_PARAMS = {
    "x86_64": (4, 0, 0, 96, bcj_x86),
    "arm64": (2, 2, 2, 48, bcj_arm64),
}


def compress_lzma1(data, arch):
    lc, lp, pb, nice, bcj = LZMA_PARAMS[arch]
    filt = [{"id": lzma.FILTER_LZMA1, "preset": 9 | lzma.PRESET_EXTREME,
             "dict_size": 1 << 20, "lc": lc, "lp": lp, "pb": pb,
             "mf": lzma.MF_BT2, "nice_len": nice}]
    return lzma.compress(bcj(data), format=lzma.FORMAT_RAW, filters=filt)


LINK_LD = """ENTRY(_start)
PHDRS { text PT_LOAD FILEHDR PHDRS FLAGS(5); }
SECTIONS {
  . = 0x400000 + SIZEOF_HEADERS;
  .text : { *(.text*) *(.rodata*) . = ALIGN(4); *(.payload) } :text
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.llvm_addrsig) *(.gnu*) }
}
"""


def trim_elf(path):
    with open(path, "rb") as f:
        data = bytearray(f.read())
    if data[:5] != b"\x7fELF\x02":
        raise SystemExit("not an ELF64 output")
    phoff = struct.unpack_from("<Q", data, 32)[0]
    phentsize, phnum = struct.unpack_from("<HH", data, 54)
    end = phoff + phentsize * phnum
    for i in range(phnum):
        p_type, _flags, p_offset, _vaddr, _paddr, p_filesz, _memsz, _align = struct.unpack_from(
            "<IIQQQQQQ", data, phoff + i * phentsize)
        if p_type == 1 and p_offset + p_filesz > end:
            end = p_offset + p_filesz
    struct.pack_into("<Q", data, 40, 0)
    struct.pack_into("<HHH", data, 58, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(data[:end])


def pack_linux(inp, out, arch):
    if arch not in ("x86_64", "arm64"):
        raise SystemExit("unknown arch")
    with open(inp, "rb") as f:
        data = f.read()
    if data[:4] != b"\x7fELF":
        raise SystemExit("input is not an ELF binary")
    target = "x86_64-unknown-linux-gnu" if arch == "x86_64" else "aarch64-unknown-linux-gnu"
    emul = "elf_x86_64" if arch == "x86_64" else "aarch64linux"
    lc, lp, pb, _nice, _bcj = LZMA_PARAMS[arch]
    comp = compress_lzma1(data, arch)
    with tempfile.TemporaryDirectory() as tmp:
        payload = os.path.join(tmp, "payload.bin")
        with open(payload, "wb") as f:
            f.write(struct.pack("<I", len(data)) + comp)
        payload_s = os.path.join(tmp, "payload.S")
        with open(payload_s, "w") as f:
            f.write('.section .payload,"a"\n.globl payload_start\n.globl payload_end\n'
                    '.p2align 2\npayload_start:\n.incbin "' + payload + '"\npayload_end:\n')
        script = os.path.join(tmp, "link.ld")
        with open(script, "w") as f:
            f.write(LINK_LD)
        cc = os.environ.get("CC", "cc")
        flags = ["-target", target, "-Os", "-ffreestanding", "-fno-builtin", "-fno-stack-protector",
                 "-fno-asynchronous-unwind-tables", "-fno-unwind-tables", "-fno-ident", "-fno-pic", "-fno-pie",
                 f"-DPACK_LC={lc}", f"-DPACK_LP={lp}", f"-DPACK_PB={pb}", "-c"]
        obj = os.path.join(tmp, "linux.o")
        pobj = os.path.join(tmp, "payload.o")
        subprocess.run([cc] + flags + [os.path.join(HERE, "linux.c"), "-o", obj], check=True)
        subprocess.run([cc] + flags + [payload_s, "-o", pobj], check=True)
        lld = find_lld()
        cmd = [lld, "-flavor", "gnu", "-m", emul, "-static", "-nostdlib", "-T", script, "-o", out, obj, pobj]
        if os.path.basename(lld) == "ld.lld":
            cmd = [lld, "-m", emul, "-static", "-nostdlib", "-T", script, "-o", out, obj, pobj]
        out = os.path.abspath(out)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        tmp_out = out + ".tmp"
        cmd[cmd.index("-o") + 1] = tmp_out
        subprocess.run(cmd, check=True)
        trim_elf(tmp_out)
        os.chmod(tmp_out, 0o755)
        os.replace(tmp_out, out)
    print(f"{os.path.basename(out)}: {os.path.getsize(out)} bytes ({arch}, payload {len(comp)} bytes)")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    mac = sub.add_parser("macos")
    mac.add_argument("--in", dest="inp", required=True)
    mac.add_argument("--out", dest="out", required=True)
    mac.add_argument("--algo", choices=["lzma", "lzfse"], default="lzma")
    lin = sub.add_parser("linux")
    lin.add_argument("--in", dest="inp", required=True)
    lin.add_argument("--out", required=True)
    lin.add_argument("--arch", choices=["x86_64", "arm64"], required=True)
    args = ap.parse_args()
    if args.cmd == "macos":
        pack_macos(args.inp, args.out, args.algo)
    elif args.cmd == "linux":
        pack_linux(args.inp, args.out, args.arch)


if __name__ == "__main__":
    main()
