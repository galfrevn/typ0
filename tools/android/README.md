# Android ARM64

Experimental native terminal build for Termux on Android 9 or later. Blood and C compile to a Bionic PIE for API 28. The existing ARM64 launcher packs the full TUI and command set into a single executable. There is no APK, Linux distribution or background service.

## Cross-build

Use the [host build prerequisites](../../README.md#build-from-source), LLVM 23, an Android NDK with the API 28 ARM64 sysroot (tested with r28c), and curl headers. Set `ANDROID_NDK_HOME` to the NDK root. Run from the repository root.

```sh
tools/android/build.sh
tools/android/build.sh ask
```

The first command writes the executable with suffix `-android-arm64` in `build/`. The larger `-raw` PIE is for debugging. The second command uses the existing Python [command profiles](../README.md) to build a smaller `-android-arm64-ask` executable. The builder rejects packed executables of 307,200 bytes or more.

For a standalone NDK sysroot, set `ANDROID_SYSROOT` to the directory containing `usr/include` and `usr/lib`. Set `LD_LLD` to the host linker if needed. Set `CURL_INCLUDE` to the directory containing `curl/curl.h` if the host headers are outside the default search paths. Only the curl headers are taken from that directory.

## Run

Use an ARM64 Termux installation with libcurl, CA certificates, Bash, Git and coreutils. Keep Termux utilities first on `PATH`. The system's minimal `sort` can give an incorrect version warning in `doctor` because it lacks version sorting. Run the [release installer](../install.sh) from a checkout with `sh tools/install.sh` after a release includes the Android target. It selects Android ARM64 before checking for musl, verifies the published SHA-256 and installs to `~/.local/bin`.

For a cross-build, copy the packed executable into the private Termux home directory. Shared Android storage can block execution. From that directory, with just one matching executable, run

```sh
chmod 700 ./*-android-arm64
./*-android-arm64 --version
./*-android-arm64 --help
./*-android-arm64
```

The agent loads Termux libcurl at runtime and uses Termux Bash or the system shell. Keep the normal Termux environment, including `HOME`, `PATH` and `TMPDIR`. Rerun the installer to update a released build.

## Measure on a phone

Copy [the benchmark](../benchmark.py) next to the packed executable in Termux. With Python 3.11 or newer installed, run the following on the device.

```sh
python benchmark.py ./*-android-arm64 > measurements.json
```

The benchmark launches the terminal in a 120 × 35 pseudo-terminal with an empty home and workspace. After one warmup, it records eleven times to the first `/help` marker and reads the main process's `VmRSS` two seconds later. It sends no prompt. The JSON includes the executable hash and size, device model, Android version, page size, raw samples and medians. Check the device details before sharing a report. Run on a physical device since container and emulator measurements do not establish device performance.

## Scope of verification

The packed executable ran against Android 13 Bionic on an ARM64 Linux kernel. Checks covered the TUI, a simulated gateway request, file writes and shell execution. This environment does not reproduce device SELinux policies, Android app seccomp or Termux's complete terminal environment. The launcher and PIE load segments are aligned for 16 KB pages. Hardware startup time, memory and execution on a 16 KB kernel still need device tests.

- Android app seccomp can kill processes that probe Landlock or `openat2`. The Android build reports the command sandbox as unavailable and refuses requests requiring it. File reads walk directory descriptors and reject symlinks.
- The launcher needs `memfd_create` and `execveat`. Device policy may deny execution from memory. An exit code of 127 at startup can indicate this restriction. The raw PIE can help diagnose it.
- Keep this target experimental until the packed binary passes TUI, network, command approval and resource checks on a real device.
