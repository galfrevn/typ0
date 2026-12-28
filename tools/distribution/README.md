# Package a release offline

Use Python 3.9+ from a trusted checkout of the same release tag. Prepare one directory with the original macOS arm64 and Linux x86_64 and arm64 executables and their release `SHA256SUMS`. Verify the release's provenance first. A checksum file from the same directory detects corruption but cannot authenticate its publisher.

```sh
out=$(python3 tools/distribution/build.py build/ports)
cd "$out"
shasum -a 256 -c SHA256SUMS
```

The generator checks all three executables before writing into `build/distribution/<version>/`. It rejects missing or duplicate checksums, symlinks and binaries of at least 307,200 bytes. Other release assets are ignored. It neither runs the binaries nor contacts registries. Package metadata and license files add archive overhead. The executable installed by each archive is byte-for-byte identical to the corresponding release.

## Local packages

Select the archive matching the host. The following examples use Apple silicon. On Linux choose the matching Linux archive and ensure glibc and libcurl are installed.

```sh
name=$(basename ./*.rb .rb)
npx --offline --yes --ignore-scripts --package "$PWD"/"$name"-darwin-arm64-*.tgz "$name" --version
uvx --offline --from "$PWD"/"$name"-*macosx*.whl "$name" --version
```

For Bun, run `bun add --ignore-scripts /absolute/path/to/archive.tgz` in a disposable project, then `bunx --no-install "$name" --version`. The [npm packages](https://docs.npmjs.com/cli/v11/configuring-npm/package-json/) and [Python wheels](https://packaging.python.org/en/latest/specifications/binary-distribution-format/) install the executable directly. The Linux wheels use generic platform tags and require glibc. Use local files or a compatible private index.

Both [Debian archives](https://manpages.debian.org/bookworm/dpkg-dev/deb.5.en.html) include libcurl and libc6 dependencies. Inspect the matching archive with `dpkg-deb --info` and install it using `apt install ./<filename>.deb` on a supported host.

## Recipes

The generated [Homebrew formula](https://docs.brew.sh/Formula-Cookbook), [Arch PKGBUILD](https://man.archlinux.org/man/PKGBUILD.5.en) and [Nix flake](https://nix.dev/concepts/flakes.html) reference versioned upstream release URLs with SHA-256 hashes fixed to the verified inputs. Building those recipes needs access to the original release assets or a populated package cache. For Nix, keep a lockfile with the recipe to pin nixpkgs.

**NixOS requires extra setup.** The packed Linux executable starts a program that expects the glibc interpreter at its standard Linux path and loads libcurl dynamically. The flake preserves that executable unchanged. On a host where you manage the system configuration, the following [nix-ld module](https://github.com/NixOS/nixpkgs/blob/master/nixos/modules/programs/nix-ld.nix) settings supply both. Merge the library into any existing list. These settings affect the whole host.

```nix
programs.nix-ld.enable = true;
programs.nix-ld.libraries = [ pkgs.curl ];
```

After activating the configuration and opening a fresh login session, use `nix run "path:$out" -- --version` from the shell where you set `out`.

These files are local artifacts. Publishing to a registry, tap or package repository is a separate step.

## CI artifacts

A manual run of the CI workflow also builds the local archives and a Dev Container Feature from the same workflow’s binaries. The files stay in the workflow artifacts for seven days. A manual build can differ from a tagged release. Use release-backed recipes only when the matching binary hashes are published.
