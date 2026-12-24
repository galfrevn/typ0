# Install typ0

typ0 is a coding agent for the terminal: one binary of about 210 KB. These steps are for a coding agent installing it for someone.
A person can run the command in step 2.

1. Check the platform with `uname -sm`. There are builds for `Darwin arm64`, `Linux x86_64` and `Linux aarch64`. On anything else, stop and say so.
2. Run the installer. It downloads the latest release from GitHub, checks its SHA-256 and writes `~/.local/bin/typ0`. It does not use sudo.

       curl -fsSL https://typ0.sh/install.sh | sh

3. Check it with `~/.local/bin/typ0 --version`.
4. If the installer said to add `~/.local/bin` to PATH, ask before you edit a shell profile.
5. typ0 needs a Vercel AI Gateway key. Do not ask for the key or type it yourself. Tell the person to run `typ0`, then `/login`, or to set
   `AI_GATEWAY_API_KEY`.

To update, run step 2 again. To remove it, delete `~/.local/bin/typ0`. Settings are in `~/.typ0/`.

Source: https://github.com/galfrevn/typ0
