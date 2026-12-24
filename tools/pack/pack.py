#!/usr/bin/env python3
"""Pack typ0 into one runnable file.

usage: pack.py macos --in build/typ0 --out build/typ0-packed
       pack.py linux --in build/typ0-linux --out build/typ0-linux-packed --arch x86_64|arm64
"""
import argparse
import hashlib
import lzma
import os
import shutil
import struct
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def macos_layout(data):
    """Sections, segments (offsets from the start of the image) and the entry point."""
    ncmds = struct.unpack_from("<I", data, 16)[0]
    off = 32
    segs, secs, entry, fixups = {}, {}, None, None
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmd == 0x19:
            name = data[off + 8:off + 24].split(b"\0", 1)[0]
            segs[name] = struct.unpack_from("<QQQQ", data, off + 24)
            for i in range(struct.unpack_from("<I", data, off + 64)[0]):
                so = off + 72 + i * 80
                secs[data[so:so + 16].split(b"\0", 1)[0], name] = struct.unpack_from("<QQ", data, so + 32)
        elif cmd == 0x80000028:
            entry = struct.unpack_from("<Q", data, off + 8)[0]
        elif cmd == 0x80000034:
            fixups = struct.unpack_from("<II", data, off + 8)
        off += cmdsize
    base = segs[b"__TEXT"][0]
    segs = {k: (v[0] - base, *v[1:]) for k, v in segs.items()}
    return segs, {k: (a - base, n) for k, (a, n) in secs.items()}, entry, data[fixups[0]:fixups[0] + fixups[1]]


def macos_fixups(image, blob):
    """The imported names, and all pointers to fix as (offset, is an import, its number or the offset that it points to)."""
    _, starts, imports, symbols, count, fmt, _ = struct.unpack_from("<7I", blob)
    if fmt != 1:
        raise SystemExit("unknown import format")
    names, places = [], []
    for i in range(count):
        at = symbols + (struct.unpack_from("<I", blob, imports + 4 * i)[0] >> 9)
        names.append(blob[at:blob.index(b"\0", at)])
    for seg in range(struct.unpack_from("<I", blob, starts)[0]):
        info = struct.unpack_from("<I", blob, starts + 4 + 4 * seg)[0]
        if not info:
            continue
        _, page_size, fmt, seg_off, _, pages = struct.unpack_from("<IHHQIH", blob, starts + info)
        if fmt != 6:
            raise SystemExit("unknown pointer format")
        for page in range(pages):
            start = struct.unpack_from("<H", blob, starts + info + 22 + 2 * page)[0]
            at = seg_off + page * page_size + start
            step = start != 0xFFFF
            while step:
                value = struct.unpack_from("<Q", image, at)[0]
                if value >> (24 if value >> 63 else 36) & (0x7FFFFFF if value >> 63 else 0xFF):
                    raise SystemExit("a pointer with an addend or a tag")
                places.append((at, value >> 63, value & (0xFFFFFF if value >> 63 else 0xFFFFFFFFF)))
                step = value >> 51 & 0xFFF
                at += step * 4
    return names, places


def macos_image(data):
    """The program as it lies in memory, ready for macos.c, and where its parts are: see `struct pack` there."""
    segs, secs, entry, blob = macos_layout(data)
    parts = [v for k, v in segs.items() if k not in (b"__PAGEZERO", b"__LINKEDIT")]
    size = max(at + vmsize for at, vmsize, _, _ in parts)
    image = bytearray(size)
    for at, _, fileoff, n in parts:
        image[at:at + n] = data[fileoff:fileoff + n]
    writable = min(at for at, _, _, _ in parts if at)
    names, places = macos_fixups(image, blob)
    # Nobody reads the load commands and the unwind tables.
    code = secs[b"__text", b"__TEXT"]
    for at, n in ((0, code[0]), secs.get((b"__unwind_info", b"__TEXT"), (0, 0))):
        image[at:at + n] = bytes(n)
    # The descriptor of a thread variable gets its address instead of its offset.
    if (b"__thread_vars", b"__DATA") in secs:
        at, n = secs[b"__thread_vars", b"__DATA"]
        block = secs.get((b"__thread_data", b"__DATA")) or secs[b"__thread_bss", b"__DATA"]
        places += [(v + 16, 0, block[0] + struct.unpack_from("<Q", image, v + 16)[0]) for v in range(at, at + n, 24)]
    places.sort()
    for (at, is_import, value), after in zip(places, places[1:] + places[-1:]):
        struct.pack_into("<Q", image, at, is_import << 63 | (after[0] - at) << 32 | value)
    # The names of the imports lie behind the data, where the program expects zeros. macos.c clears them.
    ours = {b"__tlv_bootstrap": b"\1", b"_sigaction": b"\2"}
    names = b"".join(ours.get(name, name[1:]) + b"\0" for name in names)
    at = len(image.rstrip(b"\0"))
    if at + len(names) > size:
        raise SystemExit("no room for the names")
    image[at:at + len(names)] = names
    stubs, inits = secs[b"__stubs", b"__TEXT"], secs.get((b"__init_offsets", b"__TEXT"), (0, 0))
    return image, (size, writable, sum(stubs), entry, *inits, places[0][0], at, at + len(names)), sum(code)


def macos_blocks(image, head, code_end, pages):
    """The ranges to pack: the data, the constants with the page that they share with the code, and the code, cut at `pages`."""
    writable, names_end = head[1], head[-1]
    constants = code_end & ~(MAC_PAGE - 1)
    cuts = [0] + [p * MAC_PAGE for p in pages if 0 < p * MAC_PAGE < constants] + [constants]
    return [(writable, names_end), (constants, len(image[:writable].rstrip(b"\0")))] + list(zip(cuts, cuts[1:]))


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


def compress_macos(data):
    import brotli
    return min((brotli.compress(data, mode=m, quality=11, lgwin=w) for m in (0, 1) for w in (18, 19)), key=len)


MAC_PAGE = 0x4000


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


def pack_macos(inp, out, pages):
    with open(inp, "rb") as f:
        data = f.read()
    if data[:4] != b"\xcf\xfa\xed\xfe":
        raise SystemExit("input is not a 64-bit Mach-O")
    image, head, code_end = macos_image(data)
    ranges = macos_blocks(image, head, code_end, pages)
    code_len = head[2]
    image[:code_len] = filter_arm64(image, 0, code_len)
    blocks = [compress_macos(bytes(image[a:b])) for a, b in ranges]
    # As `struct pack` in macos.c. One more block marks the end of the last one.
    table = struct.pack("<10I", *head, len(blocks))
    at = len(table) + 12 * (len(blocks) + 1)
    for (a, b), block in zip(ranges + [(0, 0)], blocks + [b""]):
        table += struct.pack("<3I", a, b - a, at)
        at += len(block)
    with tempfile.TemporaryDirectory() as tmp:
        payload = os.path.join(tmp, "payload")
        with open(payload, "wb") as f:
            f.write(table + b"".join(blocks))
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
    return os.path.getsize(out)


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
    """Store offsets as big-endian targets; bcj_x86 in linux.c undoes it."""
    b = bytearray(data)
    n = len(b)
    limit = n + 0x10000
    swap = lambda v: int.from_bytes(v.to_bytes(4, "little"), "big")
    i = 0
    while i + 7 < n:
        if b[i] & 0xFE == 0xE8:
            k = 1
        elif b[i] == 0x0F and b[i + 1] & 0xF0 == 0x80:
            k = 2
        elif b[i] & 0xF0 == 0x40 and b[i + 2] & 0xC7 == 5 and b[i + 1] in (0x8D, 0x8B, 0x89, 0x3B):
            k = 3
        else:
            i += 1
            continue
        end = i + k + 4
        v = int.from_bytes(b[i + k:end], "little")
        if (v + end) & 0xFFFFFFFF < limit:
            v = swap((v + end) & 0xFFFFFFFF)
        else:
            while swap(v) < limit:
                v = (swap(v) - end) & 0xFFFFFFFF
        b[i + k:end] = v.to_bytes(4, "little")
        i = end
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
    mac.add_argument("--pages", default="", help="where to cut the code, as printed by hot.sh")
    lin = sub.add_parser("linux")
    lin.add_argument("--in", dest="inp", required=True)
    lin.add_argument("--out", required=True)
    lin.add_argument("--arch", choices=["x86_64", "arm64"], required=True)
    args = ap.parse_args()
    if args.cmd == "macos":
        print(f"{pack_macos(args.inp, args.out, [int(p) for p in args.pages.split(',') if p])} bytes")
    elif args.cmd == "linux":
        pack_linux(args.inp, args.out, args.arch)


if __name__ == "__main__":
    main()
