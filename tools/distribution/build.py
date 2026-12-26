#!/usr/bin/env python3
"""Package trusted release assets offline. Never execute or unpack the inputs."""
import argparse
import base64
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import tempfile
import zipfile

root = Path(__file__).resolve().parents[2]
source = (root / "src/main.blood").read_text()
name = re.search(r'^pub const NAME: str = "([a-z][a-z0-9]*)"$', source, re.M)[1]
version = re.search(r'^pub const VERSION: str = "(\d+\.\d+\.\d+)"$', source, re.M)[1]
repo = f"https://github.com/galfrevn/{name}"
url = f"{repo}/releases/download/v{version}/{name}-"
license_text = (root / "LICENSE").read_bytes()
notices = (root / "THIRD_PARTY.md").read_bytes()
targets = {
    "linux-x86_64": ("linux", "x64", "linux_x86_64", "amd64", "x86_64-linux"),
    "linux-arm64": ("linux", "arm64", "linux_aarch64", "arm64", "aarch64-linux"),
    "macos-arm64": ("darwin", "arm64", "macosx_15_0_arm64", None, "aarch64-darwin"),
}


def read_assets(folder):
    sums = (folder / "SHA256SUMS").read_text().splitlines()
    data, hashes = {}, {}
    for target in targets:
        asset = f"{name}-{target}"
        path = folder / asset
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size < 307_200:
            raise SystemExit(f"Expected a regular release asset of less than 300 KiB: {asset}")
        data[target] = path.read_bytes()
        hashes[target] = hashlib.sha256(data[target]).hexdigest()
        matched = [line.split()[0] for line in sums if line.split()[1:] == [asset]]
        if matched != [hashes[target]]:
            raise SystemExit(f"Expected exactly one matching checksum for {asset}")
    return data, hashes


def tar(files, executable=None):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for path, payload in files.items():
            info = tarfile.TarInfo(path)
            info.mode = 0o755 if path == executable else 0o644
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    return gzip.compress(raw.getvalue(), mtime=0)


def npm(folder, binary, os_name, cpu):
    package = f"{name}-{os_name}-{cpu}"
    manifest = dict(name=package, version=version, license="Apache-2.0", os=[os_name],
                    cpu=[cpu], bin={name: f"bin/{name}"}, repository=f"git+{repo}.git")
    if os_name == "linux":
        manifest["libc"] = ["glibc"]
    exe = f"package/bin/{name}"
    payload = tar({"package/package.json": json.dumps(manifest).encode(), exe: binary,
                   "package/LICENSE": license_text, "package/THIRD_PARTY.md": notices}, exe)
    (folder / f"{package}-{version}.tgz").write_bytes(payload)


def wheel(folder, binary, platform):
    dist, tag = f"{name}-{version}", f"py3-none-{platform}"
    info, exe = f"{dist}.dist-info", f"{dist}.data/scripts/{name}"
    meta = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\nLicense: Apache-2.0\n"
    spec = f"Wheel-Version: 1.0\nRoot-Is-Purelib: false\nTag: {tag}\n"
    files = {exe: binary, f"{info}/METADATA": meta.encode(), f"{info}/WHEEL": spec.encode(),
             f"{info}/LICENSE": license_text, f"{info}/THIRD_PARTY.md": notices}
    record = []
    for path, payload in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).decode().rstrip("=")
        record.append(f"{path},sha256={digest},{len(payload)}\n")
    files[f"{info}/RECORD"] = ("".join(record) + f"{info}/RECORD,,\n").encode()
    with zipfile.ZipFile(folder / f"{dist}-{tag}.whl", "w") as archive:
        for path, payload in files.items():
            entry = zipfile.ZipInfo(path)
            entry.create_system = 3
            entry.external_attr = (0o100755 if path == exe else 0o100644) << 16
            archive.writestr(entry, payload, compress_type=zipfile.ZIP_DEFLATED)


def deb(folder, binary, arch):
    control = f"""Package: {name}
Version: {version}-1
Architecture: {arch}
Maintainer: galfrevn <work@galfrevn.com>
Depends: libc6, libcurl4 | libcurl4t64
Homepage: {repo}
Description: Terminal coding agent
"""
    exe = f"./usr/bin/{name}"
    docs = f"./usr/share/doc/{name}"
    files = {exe: binary, f"{docs}/copyright": license_text, f"{docs}/THIRD_PARTY.md": notices}
    members = {"debian-binary": b"2.0\n", "control.tar.gz": tar({"./control": control.encode()}),
               "data.tar.gz": tar(files, exe)}
    with (folder / f"{name}_{version}-1_{arch}.deb").open("wb") as archive:
        archive.write(b"!<arch>\n")
        for key, payload in members.items():
            archive.write(f"{key:16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(payload):<10}`\n".encode())
            archive.write(payload)
            if len(payload) % 2:
                archive.write(b"\n")


def recipes(folder, hashes):
    (folder / f"{name}.rb").write_text(f'''class {name.capitalize()} < Formula
  desc "Terminal coding agent"
  homepage "{repo}"
  version "{version}"
  license "Apache-2.0"

  on_macos do
    depends_on arch: :arm64
    depends_on macos: :sequoia
    url "{url}macos-arm64", using: :nounzip
    sha256 "{hashes['macos-arm64']}"
  end

  on_linux do
    on_arm do
      url "{url}linux-arm64", using: :nounzip
      sha256 "{hashes['linux-arm64']}"
    end
    on_intel do
      url "{url}linux-x86_64", using: :nounzip
      sha256 "{hashes['linux-x86_64']}"
    end
  end

  def install
    bin.install Dir["{name}-*"].fetch(0) => "{name}"
  end
end
''')
    (folder / "PKGBUILD").write_text(f'''pkgname={name}-bin
pkgver={version}
pkgrel=1
pkgdesc='Terminal coding agent'
url='{repo}'
license=('Apache-2.0')
arch=('x86_64' 'aarch64')
depends=('glibc' 'curl')
provides=("{name}=$pkgver")
conflicts=('{name}')
options=('!strip' '!debug')
source_x86_64=('{name}-{version}-x86_64::{url}linux-x86_64')
source_aarch64=('{name}-{version}-aarch64::{url}linux-arm64')
sha256sums_x86_64=('{hashes["linux-x86_64"]}')
sha256sums_aarch64=('{hashes["linux-arm64"]}')

package() {{
    install -Dm755 "$srcdir/{name}-$pkgver-$CARCH" "$pkgdir/usr/bin/{name}"
}}
''')
    systems = "".join(f'    {tags[4]} = {{ url = "{url}{target}"; sha256 = "{hashes[target]}"; }};\n'
                      for target, tags in targets.items())
    (folder / "flake.nix").write_text(f'''{{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  outputs = {{ self, nixpkgs }}:
    let sources = {{
{systems}    }};
    in {{ packages = builtins.mapAttrs (system: source:
      let pkgs = nixpkgs.legacyPackages.${{system}};
      in {{ default = pkgs.runCommand "{name}-{version}" {{
        src = pkgs.fetchurl source;
        meta.mainProgram = "{name}";
      }} ''
        install -Dm755 "$src" "$out/bin/{name}"
      '';
      }}) sources;
    }};
}}
''')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path, help="trusted release directory including SHA256SUMS")
    data, hashes = read_assets(parser.parse_args().assets)
    out = root / "build/distribution" / version
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as work:
        folder = Path(work)
        for target, (os_name, cpu, platform, arch, _) in targets.items():
            npm(folder, data[target], os_name, cpu)
            wheel(folder, data[target], platform)
            if arch:
                deb(folder, data[target], arch)
        recipes(folder, hashes)
        sums = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                       for p in sorted(folder.iterdir()))
        (folder / "SHA256SUMS").write_text(sums)
        for path in folder.iterdir():
            path.replace(out / path.name)
    print(out)


if __name__ == "__main__":
    main()
