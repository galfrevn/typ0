# Portable state and offline execution

Build the [local image](../container/) once. Use a recent Docker Engine with `bind-recursive=disabled`, a local Unix socket and a non-root shell account. The launcher never pulls an image.

```sh
state="$HOME/.agent-home-example"
tools/portable/agent-portable --project "$PWD" --state "$state" --offline -- --version
tools/portable/agent-portable --project "$PWD" --state "$state" --read-only
```

The default is `--offline`. Docker uses `--network none`, so you can use shell commands like `!ls`, inspect sessions and work with local files. Model requests cannot reach a provider. Pass native arguments after `--`. Interactive terminals get a TTY and pipes keep separate output streams.

The launcher prints both mounts and the network to stderr. It mounts only the selected project at `/project` and a dedicated state directory at `/home/agent`. The project is writable unless you pass `--read-only`. Container processes run under your numeric UID and primary GID with a temporary `/tmp`. The host's home setting stays unchanged. Provider environment variables and proxy settings are left out of the container.

Choose a new state directory outside every Git checkout. Its parent must exist. The launcher creates the directory with mode 700 or accepts an empty private directory you own. Keep the hidden marker when moving it. Use one directory per project because the agent always sees the worktree at the same path. Protect the state like credentials. It can contain saved keys, commands and transcripts. The project mount includes hidden files, so only select a tree you intend to share.

## Local model on a private network

Pass `--network NAME` for an existing Docker network marked internal. Use a network dedicated to trusted peers. A peer with other connections could still relay traffic. Use the model container's numeric private address and replace the example model ID.

```sh
tools/portable/agent-portable --project "$PWD" --state "$state" --network models -- \
  login --url http://172.28.0.2:11434/v1 --name private
tools/portable/agent-portable --project "$PWD" --state "$state" --network models -- \
  ask --model private/MODEL "Explain the project"
```

For an external provider, explicitly pass `--online` to use Docker's default bridge. Enter credentials inside the agent. Reuse the same state for future sessions. Network modes are mutually exclusive.

The executable also works as an [optional extension](../extensions/). Put the absolute path of this directory in `AGENT_EXT_DIR` and use `agent portable` with the same arguments.
