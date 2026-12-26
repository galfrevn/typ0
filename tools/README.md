# Run, embed or extend the agent

The standard CLI stays a single executable. All the entry points below are optional. Nothing in the native startup path scans for extensions, starts a service or loads a language runtime.

| Use case | Entry point |
| --- | --- |
| Run the terminal in Termux | [Android ARM64 preview](android/) |
| Run an interactive agent in Windows Terminal or pipe a diff in PowerShell | [Windows x64 and ARM64 preview](windows/) |
| Work on a remote checkout | [SSH, VM, Docker and Kubernetes adapters](remote/) |
| Keep state on a removable volume or isolate networking | [Portable launcher](portable/) |
| Add a command or a Markdown prompt | [Local extension directory](extensions/) |
| Integrate an editor or script | [ACP, C, Python and Node](sdk/) |
| Embed the TUI and supply virtual files, shell and transport | [WebAssembly and JavaScript host](../site/embed/) |
| Install in CI | [GitHub composite action](setup/) |
| Prepare an image or local Dev Container Feature | [Container builds](container/) |
| Prepare offline packages | [npm, Python wheels, Debian, Homebrew, Arch and Nix](distribution/) |

## Choose a smaller executable

Use the [normal build prerequisites](../README.md#build-from-source) with LLVM 23. For command subsets also install Python 3. Run commands from the repository root.

```sh
tools/build.sh
tools/profile.py ask
tools/profile.py acp
tools/profile.py fleet
tools/profile.py ask acp fleet
```

The first command builds the full CLI. The others build standalone binaries with just the selected entry points. Any combination of the three groups works. The script prints the final path. For example, the following checks a build without starting a model.

```sh
name=$(awk -F'"' '/^pub const NAME: str/ {print $2}' src/main.blood)
"build/$name-ask" --help
"build/$name-fleet" race --help
```

| Group | Commands | Intended use |
| --- | --- | --- |
| `ask` | `ask` | Pipes, JSON and SDK calls |
| `acp` | `acp` | Editor clients |
| `fleet` | `each`, `race` | Batch jobs and repairs |

Subsets retain the native tools, permissions and provider settings. Configure a provider through the full CLI or the environment first. Unselected commands exit with status 2. The command selector is a size optimization, never a permissions boundary.

The builder works in a temporary copy. A constant from that copy's C layer lets the compiler check standard library signatures before LLVM removes unused entry points. Reduced macOS builds omit the interactive startup trace. The default binary is left alone. Keep a profile only if its packed executable fits the 300,000-byte limit.

## Alpine Linux

Build from a supported macOS or glibc Linux checkout. Docker supplies musl startup objects and headers from Alpine 3.22. Set `LD_LLD` to an absolute path to ld.lld if it is outside LLVM and the Rust toolchain.

```sh
tools/musl.sh aarch64
tools/musl.sh x86_64
tools/musl.sh aarch64 ask
```

Outputs in `build/` use the suffixes `-musl-aarch64` and `-musl-x86_64`, followed by any selected groups in alphabetical order. Use the packed executable. The larger `-raw` file is for debugging. The ARM64 build requests a generic CPU for older boards. Install libcurl and certificates on the target. Use Git and Bash for project workflows. Only use the installer for a release whose checksum manifest includes the matching musl asset.

**Experimental.** The ARM64 build ran the TUI and a headless task with a loopback gateway in Docker. On this Docker host, `doctor` reported that the kernel sandbox was unavailable. Two sandbox smoke cases (`strict` and `git-settings`) stopped at approval. Test on the target kernel and check `doctor` before relying on sandboxed commands. The packed x86-64 executable needs a native Linux runner to verify startup. Emulation here exited with 127, while the raw build printed its version. Both targets must start and pass headless and interactive checks on their own architecture in CI before release.

## Native previews

Cross-build on macOS or Linux with Blood and LLVM 23. The [native workflow](../.github/workflows/ports.yml) runs manually or as part of a [tagged release](../.github/workflows/release.yml). It builds three standalone executables and measures startup and memory on both Windows architectures. Release packaging requires every executable to fit below 300,000 bytes.

| Target | Build from the repository root | Verification |
| --- | --- | --- |
| [Android ARM64](android/) | `tools/android/build.sh` with `ANDROID_NDK_HOME` set | Android 13 Bionic in Docker, TUI, file write, shell and approval checks |
| Android ARM64, headless | `tools/android/build.sh ask` | Same environment, local streaming server and tools |
| [Windows x64](windows/) | `tools/windows/build.sh x64` | Native CI for startup, memory, HTTP streaming and AppContainer commands. Wine for interactive prompts, saved sessions, tools and streaming with local and simulated models |
| Windows ARM64 | `tools/windows/build.sh arm64` | Native CI for startup, memory, HTTP streaming and AppContainer commands |

### Installation

Check the release's `SHA256SUMS` before using an installer. If the matching asset is missing, build from source. Once published, run `sh tools/install.sh` in Termux or `.\tools\install.ps1` in PowerShell from a checkout. Both installers select the architecture, verify the executable and install under the current user's `.local/bin`. Rerun the installer to update.

Android uses Termux libcurl and cannot enforce the Linux command sandbox. On Windows the terminal and `ask` share one PE and use asynchronous WinHTTP. Press F8 to allow a tool once or Esc to decline. Shell commands use `cmd.exe` and run as your account by default. The optional [AppContainer launcher](windows/sandbox.ps1) requires a dedicated local NTFS checkout. It applies to command processes. The agent's own file and network tools remain outside that container.

Windows can issue up to eight independent task requests together. It applies tool calls in task order. Use `-c` to continue a conversation in the same project on the same server, or `--no-session` to skip saving. Windows supports text files and one local stdio MCP server. ACP, Fleet, image and PDF input, and HTTP MCP remain unavailable.

### Measure a native build

Run `python tools/benchmark.py PATH_TO_EXECUTABLE` on the target with 64-bit Python on Windows or Python 3.11+ in Termux. The [benchmark](benchmark.py) discards one warmup and reports eleven samples, their medians, the executable's size and its SHA-256. It sends no prompts. The Windows workflow rejects a median working set of 8,000,000 bytes or more. A successful Android cross-build still needs [device verification](android/#measure-on-a-phone).

## Porting notes

- Linux uses the system libcurl. The packed launcher needs Linux system calls including `memfd_create` and `execveat`. An ARM64 CPU alone does not imply Android compatibility.
- Windows PowerShell, Termux and iOS can be SSH clients. The optional JSPI terminal uses a virtual project on compatible runtimes. Neither route installs a native agent on those operating systems.
- The browser module requires host functions for input, storage, network and processes. A WASI runtime by itself cannot run this build.
- For a new native target, check the Blood target, [system interface](../csrc/sys.h), [packing format](pack/), startup, tool execution and sandbox before adding it to the installer. Share a device report with the machine, revision, exact commands, first-frame timing and idle RSS. The [measurement procedure](../site/README.md#benchmarks) describes the existing macOS comparison.
