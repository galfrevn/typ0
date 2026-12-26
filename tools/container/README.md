# Run in a container

The Docker context only needs a packed musl executable for each target. From the repository root, run the following on a Linux or Apple silicon machine with Docker, the normal build tools and ld.lld.

```sh
tools/musl.sh
tools/container/prepare.sh
docker build -t terminal-agent:local build/container
docker run --rm terminal-agent:local --version
docker run --rm -it -v "$PWD:/project" terminal-agent:local
```

The last command gives the agent access to the working directory. The image runs as UID 1000 with a home at `/home/agent`. Use the [portable launcher](../portable/) for persistent state. The executable is under 300 KiB. The image also includes Alpine, certificates, libcurl, Bash and Git.

To stage both platforms, run `tools/musl.sh aarch64` and `tools/musl.sh x86_64` before preparing the context. Use native Linux builders for the final image tests. An emulator may be able to start a raw ELF and fail when the packed launcher calls `execveat`. To export an OCI archive on a multi-platform builder, run

```sh
docker buildx build --platform linux/arm64,linux/amd64 \
  --output type=oci,dest=build/agent.oci.tar build/container
```

## Local Dev Container Feature

The same preparation command creates a local Feature in `build/container`. For Debian or Ubuntu, set `AGENT_ASSETS` to the absolute path to a trusted directory of Linux release assets before running `tools/container/prepare.sh`. For Alpine, use the musl assets. Only stage artifacts you have verified. The installer needs the matching architecture and a package manager to install libcurl and certificates.

Reference the directory from a local `.devcontainer/devcontainer.json` in the project root.

```json
{
  "image": "debian:bookworm-slim",
  "features": { "../build/container": {} }
}
```

The Feature installs the executable in `/usr/local/bin`. It does not copy credentials or configure a model.
