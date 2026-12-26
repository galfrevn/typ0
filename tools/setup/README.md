# Install in a GitHub Actions job

The composite action installs a native release into a unique runner temporary directory and adds its bin directory to the job PATH. It exposes the absolute executable path as `binary`. It leaves the runner's real home directory untouched. It does not set up a model.

From a trusted checkout containing this action, add the following steps.

```yaml
- uses: ./tools/setup
  id: agent
  with:
    version: '0.2.1'
- name: Check installation
  env:
    AGENT_BIN: ${{ steps.agent.outputs.binary }}
  run: '"$AGENT_BIN" --version'
```

For use from another repository, reference the `tools/setup` subdirectory at a reviewed commit SHA. Choose a version already published for the runner. Without a version the action requests the version from the checkout that supplies the action. The installer verifies the release checksums. You can also specify `sha256` with an independent lowercase SHA-256 digest of the target executable. Use a different digest for each platform.

Requires Bash, curl, SHA-256 tools and a [supported native runner](../../README.md#install). Use minimal workflow permissions and keep model credentials out of jobs that execute untrusted changes.
