#!/usr/bin/env python3
"""Pack typ0 into one runnable file.

usage: pack.py macos --in build/typ0 --out build/typ0-packed [--algo lzma|lzfse]
       pack.py linux --in build/typ0-linux --out build/typ0-linux-packed --arch x86_64|arm64
"""
import argparse
import ctypes
import ctypes.util
import hashlib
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
        opts.lc, opts.lp, opts.pb, opts.mf = int(os.environ.get("LC","2")), 2, 2, int(os.environ.get("MF","0x12"),0)
        opts.nice_len = int(os.environ.get("NICE","32"))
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


def macos_memory_image(data):
    """Return the Mach-O memory image (vm offsets from __TEXT) with zero-fill."""
    if len(data) < 32:
        raise SystemExit("bad Mach-O")
    ncmds = struct.unpack_from("<I", data, 16)[0]
    off = 32
    segs = []
    fixup = None
    for _ in range(ncmds):
        if off + 8 > len(data):
            raise SystemExit("bad Mach-O load commands")
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmdsize < 8 or off + cmdsize > len(data):
            raise SystemExit("bad Mach-O load command size")
        if cmd == 0x19:
            segname = data[off + 8:off + 24].split(b"\0", 1)[0]
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from("<QQQQ", data, off + 24)
            segs.append((segname, vmaddr, vmsize, fileoff, filesize, off))
        elif cmd == 0x80000034:
            doff, dsize = struct.unpack_from("<II", data, off + 8)
            fixup = [doff, dsize, off]
        off += cmdsize
    text = [s for s in segs if s[0] == b"__TEXT"]
    if not text:
        raise SystemExit("no __TEXT segment")
    base = text[0][1]
    total = 0
    for segname, vmaddr, vmsize, fileoff, filesize, _ in segs:
        if segname == b"__PAGEZERO":
            continue
        if vmaddr < base:
            raise SystemExit("segment below __TEXT")
        total = max(total, vmaddr - base + vmsize)
    if total == 0 or total > (1 << 31):
        raise SystemExit("bad Mach-O image size")
    image = bytearray(total)
    for segname, vmaddr, vmsize, fileoff, filesize, _ in segs:
        if segname == b"__PAGEZERO" or filesize == 0:
            continue
        if fileoff + filesize > len(data):
            raise SystemExit("segment past end of file")
        dst = vmaddr - base
        if segname == b"__LINKEDIT":
            # Only the chained fixups blob is needed by the launcher.
            continue
        end = min(dst + filesize, total)
        image[dst:end] = data[fileoff:fileoff + (end - dst)]
    if fixup is None:
        raise SystemExit("no chained fixups")
    doff, dsize, cmdoff = fixup
    linkedit = [s for s in segs if s[0] == b"__LINKEDIT"]
    if not linkedit:
        raise SystemExit("no __LINKEDIT segment")
    _, lvm, _, lfo, _, _ = linkedit[0]
    if doff < lfo or dsize > len(data) - doff:
        raise SystemExit("bad chained fixups range")
    fdst = lvm - base + (doff - lfo)
    if fdst + dsize > total:
        raise SystemExit("chained fixups past image")
    image[fdst:fdst + dsize] = data[doff:doff + dsize]
    # Rewrite dataoff to the vm offset inside the memory image.
    struct.pack_into("<I", image, cmdoff + 8, fdst)
    return bytes(image)


def macos_pack_ranges(data, image):
    """Return (ranges, (fixup_off, fixup_end)) of nonzero bytes to pack."""
    ncmds = struct.unpack_from("<I", data, 16)[0]
    off = 32
    base = None
    segs = []
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmd == 0x19:
            segname = data[off + 8:off + 24].split(b"\0", 1)[0]
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from("<QQQQ", data, off + 24)
            if segname == b"__TEXT":
                base = vmaddr
            segs.append((segname, vmaddr, fileoff, filesize))
        off += cmdsize
    if base is None:
        raise SystemExit("no __TEXT segment")
    in_cmds = struct.unpack_from("<I", image, 16)[0]
    off = 32
    fixoff = fixsize = None
    for _ in range(in_cmds):
        cmd, cmdsize = struct.unpack_from("<II", image, off)
        if cmd == 0x80000034:
            fixoff, fixsize = struct.unpack_from("<II", image, off + 8)
        off += cmdsize
    if fixoff is None:
        raise SystemExit("no chained fixups")
    ranges = []
    for segname, vmaddr, fileoff, filesize in segs:
        if segname in (b"__PAGEZERO", b"__LINKEDIT") or vmaddr < base or filesize == 0:
            continue
        lo = vmaddr - base
        hi = min(lo + filesize, len(image))
        while lo < hi and image[lo] == 0:
            lo += 1
        while hi > lo and image[hi - 1] == 0:
            hi -= 1
        if lo < hi:
            ranges.append((lo, hi))
    fix = (fixoff, fixoff + fixsize)
    ranges = [r for r in ranges if r[1] <= fix[0] or r[0] >= fix[1]]
    return ranges, fix


def macos_split_ranges(ranges, nblocks):
    total = sum(b - a for a, b in ranges)
    if len(ranges) > nblocks:
        raise SystemExit("not enough blocks for ranges")
    counts = [1] * len(ranges)
    left = nblocks - len(ranges)
    if total:
        for i, (a, b) in enumerate(ranges):
            counts[i] = 1 + left * (b - a) // total
    while sum(counts) < nblocks:
        i = max(range(len(ranges)), key=lambda j: (ranges[j][1] - ranges[j][0]) * counts[j])
        counts[i] += 1
    while sum(counts) > nblocks:
        i = max((j for j in range(len(ranges)) if counts[j] > 1),
                key=lambda j: (ranges[j][1] - ranges[j][0]) / counts[j])
        counts[i] -= 1
    blocks = []
    for (a, b), count in zip(ranges, counts):
        units = (b - a) // 4096
        if count <= 1 or units < count:
            blocks.append((a, b))
            continue
        for i in range(count):
            s = a + (units * i // count) * 4096
            e = b if i + 1 == count else a + (units * (i + 1) // count) * 4096
            if e > s:
                blocks.append((s, e))
    return blocks


def filter_arm64(image, a, b):
    """Make the targets of bl and adrp absolute, as `unfilter` in macos.c undoes."""
    out = bytearray(image[a:b])
    for pc in range((a + 3) & ~3, b & ~3, 4):
        w = struct.unpack_from("<I", out, pc - a)[0]
        if w >> 26 == 0x25:
            w = 0x94000000 | ((w + (pc >> 2)) & 0x03FFFFFF)
        elif w & 0x9F000000 == 0x90000000:
            page = ((w >> 29) & 3) | ((w >> 3) & 0x1FFFFC)
            page += pc >> 12
            w = (w & 0x9F00001F) | (page & 3) << 29 | (page & 0x1FFFFC) << 3
        else:
            continue
        struct.pack_into("<I", out, pc - a, w)
    return bytes(out)


def compress_macos(data, algo):
    if algo == "lzma":
        return compress_lzma2_arm64(data)
    if algo == "brotli":
        import brotli
        return min((brotli.compress(data, mode=m, quality=11, lgwin=18) for m in (0, 1)), key=len)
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


MAC_PAGE = 0x4000
PACK_MAGIC = 0x4b434150
PACK_MAX_BLOCKS = 64
PACK_BLOCKS = 8


def strip_macos_data(data):
    if data[:4] != b"\xcf\xfa\xed\xfe":
        raise SystemExit("launcher is not a 64-bit Mach-O")
    ncmds, sizeofcmds = struct.unpack_from("<II", data, 16)
    off = 32
    segs = []
    cmds = []
    first_section = len(data)
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        cmds.append((off, cmd, cmdsize))
        if cmd == 0x19:
            name = data[off + 8:off + 24].split(b"\0", 1)[0]
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from("<QQQQ", data, off + 24)
            segs.append((off, name, vmaddr, vmsize, fileoff, filesize))
            nsects = struct.unpack_from("<I", data, off + 64)[0]
            for i in range(nsects):
                so = struct.unpack_from("<I", data, off + 72 + i * 80 + 48)[0]
                if so and so < first_section:
                    first_section = so
        off += cmdsize
    text = [x for x in segs if x[1] == b"__TEXT"]
    linkedit = [x for x in segs if x[1] == b"__LINKEDIT"]
    if not text or not linkedit:
        raise SystemExit("launcher lacks segments")
    text_end = text[0][4] + text[0][5]
    link_fo = linkedit[0][4]
    if link_fo < text_end:
        raise SystemExit("bad launcher layout")
    if any(data[text_end:link_fo]):
        raise SystemExit("launcher has initialized writable data")
    shift = link_fo - text_end
    new = bytearray(data[:text_end] + data[link_fo:])
    keep = []
    for off, cmd, cmdsize in cmds:
        if cmd == 0x19:
            name = new[off + 8:off + 24].split(b"\0", 1)[0]
            if name == b"__LINKEDIT":
                struct.pack_into("<Q", new, off + 40, link_fo - shift)
            elif name != b"__TEXT" and name != b"__PAGEZERO":
                struct.pack_into("<Q", new, off + 40, 0)
                struct.pack_into("<Q", new, off + 48, 0)
        elif cmd in (0x22, 0x80000022):
            for j in (0, 2, 4, 6, 8):
                pos = off + 8 + j * 4
                v = struct.unpack_from("<I", new, pos)[0]
                if v:
                    struct.pack_into("<I", new, pos, v - shift)
        elif cmd == 0x2:
            for pos in (off + 8, off + 16):
                v = struct.unpack_from("<I", new, pos)[0]
                if v:
                    struct.pack_into("<I", new, pos, v - shift)
        elif cmd == 0xb:
            vals = list(struct.unpack_from("<18I", new, off + 8))
            for idx in (6, 8, 10, 12, 14, 16):
                if vals[idx]:
                    struct.pack_into("<I", new, off + 8 + idx * 4, vals[idx] - shift)
        elif cmd in (0x1e, 0x26, 0x29, 0x2b, 0x2e, 0x80000033, 0x80000034):
            pos = off + 8
            v = struct.unpack_from("<I", new, pos)[0]
            if v:
                struct.pack_into("<I", new, pos, v - shift)
        if cmd in (0x2, 0xb, 0x29):
            continue
        keep.append((off, cmd, cmdsize))
    blob = bytearray()
    linkedit_end = text_end
    for off, cmd, cmdsize in keep:
        cbytes = bytes(new[off:off + cmdsize])
        if cmd in (0x22, 0x80000022):
            vals = struct.unpack_from("<10I", cbytes, 8)
            for j in (0, 2, 4, 6, 8):
                if vals[j + 1]:
                    linkedit_end = max(linkedit_end, vals[j] + vals[j + 1])
        elif cmd in (0x1e, 0x26, 0x2b, 0x2e, 0x80000033, 0x80000034):
            voff, vsize = struct.unpack_from("<II", cbytes, 8)
            if vsize:
                linkedit_end = max(linkedit_end, voff + vsize)
        blob += cbytes
    if linkedit_end < len(new):
        del new[linkedit_end:]
    if 32 + len(blob) > first_section:
        raise SystemExit("launcher load commands do not fit")
    new[32:first_section] = b"\0" * (first_section - 32)
    new[32:32 + len(blob)] = blob
    struct.pack_into("<II", new, 16, len(keep), len(blob))
    return bytes(new)


def sign_macos(path):
    with open(path, "rb") as f:
        data = bytearray(f.read())
    if data[:4] != b"\xcf\xfa\xed\xfe":
        raise SystemExit("launcher is not a 64-bit Mach-O")
    ncmds, sizeofcmds = struct.unpack_from("<II", data, 16)
    off = 32
    text = None
    linkedit = None
    first_section = len(data)
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmd == 0x19:
            name = data[off + 8:off + 24].split(b"\0", 1)[0]
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from("<QQQQ", data, off + 24)
            if name == b"__TEXT":
                text = (off, vmaddr, vmsize, fileoff, filesize)
            elif name == b"__LINKEDIT":
                linkedit = (off, vmaddr, vmsize, fileoff, filesize)
            nsects = struct.unpack_from("<I", data, off + 64)[0]
            for i in range(nsects):
                so = struct.unpack_from(
                    "<I", data, off + 72 + i * 80 + 48)[0]
                if so and so < first_section:
                    first_section = so
        off += cmdsize
    if text is None or linkedit is None:
        raise SystemExit("launcher lacks segments")
    code_limit = len(data)
    if code_limit % 8:
        data += b"\0" * (8 - code_limit % 8)
        code_limit = len(data)
    cmd_off = 32 + sizeofcmds
    if cmd_off + 16 > first_section:
        raise SystemExit("no room for code signature command")
    link_off, _, link_vmsize, link_fileoff, _ = linkedit
    ncode = (code_limit + MAC_PAGE - 1) // MAC_PAGE
    ident = b"typ0"
    hash_offset = ((88 + len(ident) + 1 + 7) & ~7) + 2 * 32
    cd_len = hash_offset + ncode * 32
    sig_len = 36 + cd_len + 12 + 8
    struct.pack_into("<IIII", data, cmd_off, 0x1d, 16, code_limit, sig_len)
    struct.pack_into("<I", data, 16, ncmds + 1)
    struct.pack_into("<I", data, 20, sizeofcmds + 16)
    link_len = code_limit + sig_len - link_fileoff
    struct.pack_into("<Q", data, link_off + 48, link_len)
    if link_len > link_vmsize:
        new_vmsize = (link_len + MAC_PAGE - 1) & ~(MAC_PAGE - 1)
        struct.pack_into("<Q", data, link_off + 32, new_vmsize)
    cd = bytearray(cd_len)
    struct.pack_into(">IIIIIIIII", cd, 0, 0xfade0c02, cd_len, 0x20400, 2,
                     hash_offset, 88, 2, ncode, code_limit)
    cd[36:40] = bytes([32, 2, 0, 14])
    struct.pack_into(">QQQQ", cd, 56, 0, 0, text[4], 1)
    cd[88:88 + len(ident)] = ident
    req = struct.pack(">III", 0xfade0c01, 12, 0)
    ent = struct.pack(">II", 0xfade0b01, 8)
    cd[hash_offset - 64:hash_offset - 32] = hashlib.sha256(req).digest()
    for i in range(ncode):
        chunk = bytes(data[i * MAC_PAGE:min((i + 1) * MAC_PAGE, code_limit)])
        cd[hash_offset + i * 32:hash_offset + (i + 1) * 32] = hashlib.sha256(chunk).digest()
    sig = bytearray(sig_len)
    struct.pack_into(">III", sig, 0, 0xfade0cc0, sig_len, 3)
    struct.pack_into(">II", sig, 12, 0, 36)
    struct.pack_into(">II", sig, 20, 2, 36 + cd_len)
    struct.pack_into(">II", sig, 28, 0x10000, 36 + cd_len + len(req))
    sig[36:36 + cd_len] = cd
    sig[36 + cd_len:36 + cd_len + len(req)] = req
    sig[36 + cd_len + len(req):] = ent
    data += sig
    with open(path, "wb") as f:
        f.write(data)


def pack_macos(inp, out, algo):
    with open(inp, "rb") as f:
        data = f.read()
    if data[:4] != b"\xcf\xfa\xed\xfe":
        raise SystemExit("input is not a 64-bit Mach-O")
    image = macos_memory_image(data)
    n = len(image)
    ranges, fix = macos_pack_ranges(data, image)
    nblocks = min(PACK_MAX_BLOCKS, int(os.environ.get("TYP0_PACK_BLOCKS", PACK_BLOCKS)))
    if nblocks < 3:
        raise SystemExit("too few blocks")
    blocks_raw = [(fix[0], fix[1])]
    blocks_raw += macos_split_ranges(ranges, nblocks - 1)
    entries = []
    for a, b in blocks_raw:
        first = (a, b) == blocks_raw[0]
        comp = compress_macos(image[a:b] if first else filter_arm64(image, a, b), algo)
        entries.append((a, len(comp), b - a, comp))
    # Longest compressed blocks first so the tail is short.
    head, rest = entries[:1], entries[1:]
    rest.sort(key=lambda e: -e[1])
    entries = head + rest
    nblocks = len(entries)
    desc = bytearray(16)
    threads = min(nblocks, max(1, os.cpu_count() or 1))
    struct.pack_into("<IIII", desc, 0, PACK_MAGIC, n, nblocks, threads)
    body = bytearray()
    payload_parts = []
    for _dest, clen, rawlen, comp in entries:
        body += struct.pack("<III", clen, _dest, rawlen)
        payload_parts.append(comp)
    payload_bytes = b"".join(payload_parts)
    with tempfile.TemporaryDirectory() as tmp:
        payload = os.path.join(tmp, "payload")
        with open(payload, "wb") as f:
            f.write(desc)
            f.write(body)
            f.write(payload_bytes)
        launcher = os.path.join(tmp, "launcher")
        cmd = [
            "cc", "-target", "arm64-apple-macosx15.0", "-Oz", "-Wall", "-Wextra",
            "-fno-unwind-tables", "-fno-asynchronous-unwind-tables",
            "-fno-stack-protector", "-fno-builtin",
            "-Wl,-dead_strip", "-Wl,-x", "-Wl,-no_function_starts",
            "-Wl,-no_exported_symbols", "-Wl,-no_source_version",
            "-Wl,-no_adhoc_codesign", "-Wl,-no_fixup_chains", "-Wl,-bind_at_load",
            "-Wl,-sectcreate,__TEXT,__payload," + payload,
            os.path.join(HERE, "macos.c"), "-lcompression", "-o", launcher,
        ]
        cmd.insert(3, "-DPACK_ALGO=COMPRESSION_" + algo.upper())
        subprocess.run(cmd, check=True)
        subprocess.run(["strip", launcher], check=False)
        with open(launcher, "rb") as f:
            slim = strip_macos_data(f.read())
        with open(launcher, "wb") as f:
            f.write(slim)
        sign_macos(launcher)
        out = os.path.abspath(out)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        tmp_out = out + ".tmp"
        shutil.copyfile(launcher, tmp_out)
        os.chmod(tmp_out, 0o755)
        os.replace(tmp_out, out)
    print(f"{os.path.basename(out)}: {os.path.getsize(out)} bytes ({algo}, payload {len(payload_bytes)} bytes)")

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
    mac.add_argument("--algo", choices=["lzma", "lzfse", "brotli"], default="brotli")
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
