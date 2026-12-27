# Install typ0

This terminal coding agent ships as one executable under 300 KiB. Install it for the current user without administrator access.

## Check the target

- On macOS or Linux, run `uname -sm`. The standard builds support Apple silicon on macOS 15+ and Linux x86_64 or ARM64 with glibc and libcurl.
- On Alpine, choose the matching musl build. On Android, use ARM64 Termux with curl, CA certificates, Bash, Git and coreutils. Keep the executable in Termux's private home directory.
- On Windows 10 or later, use PowerShell on x64 or ARM64 with the system curl.exe and a terminal that supports VT output.

Alpine, Android and Windows are previews. Before installing a preview, confirm that the latest GitHub release lists the matching executable in `SHA256SUMS`. If it is missing, use the source build instructions in the repository's `tools/` directory or report that the release is unavailable.

## Install and verify

Both installers select a matching executable, verify its SHA-256 against the release manifest and install it in the user's `.local/bin` directory. Use the installer for the current operating system.

On macOS, Linux or Termux, run

```sh
curl -fsSL https://typ0.sh/install.sh | sh
```

Check the result with `~/.local/bin/typ0 --version`.

On Windows, download the [PowerShell installer](/install.ps1) from the same site as this guide. Review it and run `.\install.ps1` from the download folder. Use the installed executable path printed by the installer to check `--version`.

If the installation directory is missing from PATH, ask before changing the user's environment or shell profile. Rerun the installer to update. To uninstall, remove the executable. Leave the user's settings and sessions intact.

## Connect a model

Let the user configure their own credentials. Never ask them to paste a secret into chat. The standard builds offer a provider menu on first launch and support `typ0 login chatgpt`.

On Windows, use AI Gateway or a local OpenAI-compatible streaming server with `--base http://127.0.0.1:PORT/v1 -m MODEL`. Windows asks before interactive tool use. F8 approves one call and Esc declines it. Commands run without a sandbox by default. Android has no command sandbox.

[Source and platform guides](https://github.com/galfrevn/typ0)
