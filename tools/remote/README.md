# Run the agent where the files live

These optional shell launchers use the system SSH, Docker or Kubernetes client.
The agent, project files, tools, model connections and settings live on the
target. You only need the client for the transport you use.

From the repository root with a local build or installation, enable the
[extension launcher](../extensions/) and choose a trusted target.

```sh
export AGENT_EXT_DIR="$PWD/tools/remote"
tools/extensions/agent ssh --cwd /srv/app dev@server
tools/extensions/agent vm --cwd src/project dev-vm
tools/extensions/agent docker --cwd /app running-container
tools/extensions/agent kubectl -n dev -c app --cwd /app my-pod --version
```

The VM adapter uses SSH. Configure ports, keys and jump hosts with your usual
SSH host aliases. Docker and Kubernetes use the current client context.
Check your target, namespace and container before starting an agent.

Every argument after the target goes to the remote executable. The adapters
allocate a terminal when both input and output are terminals. Pipes work too.

```sh
git diff | tools/extensions/agent ssh --cwd /srv/app dev@server ask 'Review this diff'
```

## Choosing a binary

1. Reuse the installed agent from an absolute remote PATH entry or
   `$HOME/.local/bin`. Use `--bin FILE` **before** the target to force a specific upload.
2. Otherwise, copy the executable from `AGENT_BIN` when the detected OS,
   architecture and Linux C library match. The extension launcher sets this variable.
3. For different platforms, set `AGENT_ASSETS` to a local directory of trusted
   binaries with release filenames. The adapters look for the executable
   name followed by `-macos-arm64`, `-linux-x86_64`, `-linux-arm64`,
   `-musl-x86_64` or `-musl-aarch64`. A matching build must exist.
   No release or installer is fetched.

The scripts also work directly from the checkout without a local agent.
For example, stage a previously verified Linux binary on an SSH target.

```sh
tools/remote/agent-ssh --bin /path/to/linux-executable --cwd /work dev@server
```

The target needs a POSIX shell. Uploads also require an executable, writable
`/tmp` and the usual `mktemp`, `cat`, `wc`, `chmod`, `rm` and `rmdir` utilities.
The adapter checks the byte count and removes the private staging directory
on normal exit, including agent errors. A lost connection between transfer and
startup or a forced termination can leave a directory under `/tmp/agent.*`.
Remote sessions, configuration and edits persist as in a normal run.

Use trusted accounts and configure the model on the target. The scripts
do not copy local credentials or provider configuration. SSH agent, X11
and port forwarding are disabled for these calls. Review any environment
forwarding in your SSH settings. Prompts passed as arguments may be visible
in process listings. Keep secrets out of the command line.

## Windows, Android and iOS clients

These are remote sessions. The executable runs on the SSH host. The examples
assume an existing installation under `~/.local/bin` on a Linux host.

**Windows PowerShell with OpenSSH** can launch the remote agent without WSL.
Run from the checkout. Use `-RemoteBin /absolute/path` for a custom installation.

```powershell
.\tools\remote\Connect-Agent.ps1 dev@server -Directory /srv/app
.\tools\remote\Connect-Agent.ps1 dev@server -AgentArgs @('--version')
```

**Android with Termux** can use the shell adapter directly from a checkout
with an SSH client on PATH. It can also upload a binary built for the server
with `--bin FILE`.

```sh
sh tools/remote/agent-ssh --cwd /srv/app dev@server
```

**iPhone and iPad** can use an SSH terminal with a PTY. Connect to the
development machine and run the following in its repository checkout.
Save these lines as a terminal shortcut if your client supports one.

```sh
name=$(sed -n 's/^pub const NAME: str = "\([^"]*\)"$/\1/p' src/main.blood)
cd /srv/app && "$HOME/.local/bin/$name"
```
