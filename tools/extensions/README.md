# External commands

[agent](agent) is an optional POSIX shell launcher. The native executable runs independently and never loads the launcher or scans these directories.

From a trusted source checkout, try the [remote adapters](../remote/) without connecting to a host.

```sh
export AGENT_EXT_DIR="$HOME/.agents/extensions:$PWD/tools/remote"
tools/extensions/agent ext list
tools/extensions/agent ext search ssh
tools/extensions/agent ext run ssh --help
```

The launcher reads the executable name from the checkout, looks for a local build and then checks the installed command. For a standalone copy, set `AGENT_BIN` to the absolute path of the native executable. Setting it also skips the source lookup.

## Write a command

Choose a name starting with a lowercase ASCII letter, followed by lowercase letters, digits or hyphens. Native commands and `ext` are reserved. The local registry is simply a directory. By default it lives at `$HOME/.agents/extensions`.

To install a prompt, review the Markdown first, then copy it into your directory. For example, save the following as `review.md`.

```md
Review the supplied diff. Identify concrete regressions and give the affected
file and line for each. Leave the working tree unchanged.
```

```sh
mkdir -p -m 700 "$HOME/.agents/extensions"
install -m 600 review.md "$HOME/.agents/extensions/review.md"
git diff | tools/extensions/agent review "Focus on error handling"
```

The launcher passes the text to `ask`, then appends the other arguments as prompt text. A pipeline supplies data to the same request. Markdown commands inherit the agent's model, permissions and handling of file mentions. They are shell commands only. Inside the TUI, use the existing skills mechanism.

For a program, save an executable named `agent-<name>` in the same directory. For example, this `agent-summary` runs a bounded request and returns JSON.

```sh
#!/bin/sh
exec "$AGENT_BIN" ask --mode ask --max-time 30s --no-save --json -- \
    "Explain the purpose of the supplied code." "$@"
```

```sh
install -m 700 agent-summary "$HOME/.agents/extensions/agent-summary"
git diff | tools/extensions/agent ext run summary
```

Executables receive the remaining arguments unchanged, an absolute `AGENT_BIN`, the caller's environment, working directory and standard streams. Their exit status becomes the launcher's. Any language can use the [headless protocol](../sdk/).

## Lookup and trust

- Use `agent ext run NAME` for scripts. Missing extensions fail with status 2. In shorthand form, `agent NAME` falls through to the native CLI when no match exists, so it can become a prompt. Use `agent -- NAME` to force a prompt.
- `AGENT_EXT_DIR` accepts colon-separated absolute directories. The first match wins. Within a directory, executables take precedence over prompts. Listing shows all candidates without running them.
- Only add directories you control. The launcher follows symlinks. Installed programs run with your account's privileges outside the model's sandbox. The launcher never searches the current project or the shell's PATH for extensions. Review and copy individual files from shared repositories before using them.
- For a local model, select a configured provider with `agent ask -m ollama/MODEL "Explain this folder"`. This selects a model and leaves the network policy unchanged. For portable state, mount a private volume at the container user's home. Leave the host's HOME unchanged because the native sandbox uses it to locate personal files.
