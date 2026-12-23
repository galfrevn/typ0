#!/usr/bin/env python3
"""Pack typ0 into one runnable file.

usage: pack.py macos --in build/typ0 --out build/typ0-packed [--algo lzma|lzfse]
"""
import argparse
import ctypes
import os
import shutil
import struct
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LZMA = 0x306
LZFSE = 0x801


def compress_macos(data, algo):
    lib = ctypes.CDLL("libcompression.dylib")
    lib.compression_encode_scratch_buffer_size.argtypes = [ctypes.c_int]
    lib.compression_encode_scratch_buffer_size.restype = ctypes.c_size_t
    lib.compression_encode_buffer.argtypes = [
        ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_int
    ]
    lib.compression_encode_buffer.restype = ctypes.c_size_t
    alg = LZFSE if algo == "lzfse" else LZMA
    src = ctypes.create_string_buffer(data, len(data))
    cap = len(data) + 65536
    dst = ctypes.create_string_buffer(cap)
    scratch_size = lib.compression_encode_scratch_buffer_size(alg)
    scratch = ctypes.create_string_buffer(scratch_size) if scratch_size else None
    n = lib.compression_encode_buffer(dst, cap, src, len(data), scratch, alg)
    if not n:
        raise SystemExit("compression failed")
    return dst.raw[:n]


def pack_macos(inp, out, algo):
    with open(inp, "rb") as f:
        data = f.read()
    if data[:4] != b"\xcf\xfa\xed\xfe":
        raise SystemExit("input is not a 64-bit Mach-O")
    comp = compress_macos(data, algo)
    with tempfile.TemporaryDirectory() as tmp:
        payload = os.path.join(tmp, "payload")
        with open(payload, "wb") as f:
            f.write(struct.pack("<Q", len(data)) + comp)
        launcher = os.path.join(tmp, "launcher")
        cmd = [
            "cc", "-target", "arm64-apple-macosx15.0", "-Oz", "-Wall", "-Wextra",
            "-Wl,-dead_strip", "-Wl,-x", "-Wl,-sectcreate,__TEXT,__payload," + payload,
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
    print(f"{os.path.basename(out)}: {os.path.getsize(out)} bytes ({algo}, payload {len(comp)} bytes)")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    mac = sub.add_parser("macos")
    mac.add_argument("--in", dest="inp", required=True)
    mac.add_argument("--out", dest="out", required=True)
    mac.add_argument("--algo", choices=["lzma", "lzfse"], default="lzma")
    args = ap.parse_args()
    if args.cmd == "macos":
        pack_macos(args.inp, args.out, args.algo)


if __name__ == "__main__":
    main()
