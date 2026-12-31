import { builder, themePreview } from "./examples"

interface Guide {
  group: string
  path: string
  label: string
  title: string
  summary: string
  body: string
}

const command = (text: string, language = "shell") => {
  const lines = text.split("\n").map(line => {
    const code = Bun.escapeHTML(line).replace(/https?:\/\/[^ ]+/g, "<span>$&</span>")
    return `<span class="line">${code}</span>`
  })
  return `<pre class="${language}"><code>${lines.join("\n")}</code></pre>`
}


async function reference(name: string) {
  const [menu, cli, palette, style] = await Promise.all(["commands", "cli", "theme", "style"].map(file => Bun.file(`../src/${file}.blood`).text()))
  const list = (key: string): string[] => {
    const values = menu.match(new RegExp("const CMD_" + key + ": [^=]+ = (\\[[\\s\\S]*?\\n\\])"))?.[1]
    if (!values) throw Error("Cannot read command list " + key)
    return JSON.parse(values.replace(/,\s*\]$/, "]"))
  }
  const names = list("NAMES"), descriptions = list("ABOUTS"), groups = list("TAILS")
  const help = cli.match(/r#"usage:\n([\s\S]*?)\n\nexit codes:/)?.[1]
  const colors = palette.match(/const NAMES: str = "([^"]+)"/)?.[1]
  if (!help || !colors || names.length !== descriptions.length || names.length !== groups.length) throw Error("Check the CLI reference inputs")
  const slash = [...new Set(groups)].map(group => {
    const rows = names.map((key, i) => groups[i] === group ?
      `<tr><th scope="row"><code>${Bun.escapeHTML(key)}</code></th><td>${Bun.escapeHTML(descriptions[i])}</td></tr>` : "").join("")
    return `<h2>${group}</h2><table><thead><tr><th>Command</th><th>Action</th></tr></thead><tbody>${rows}</tbody></table>`
  }).join("\n")
  const palettes = colors.split(",")
  return { slash, commands: command(`Usage: ${name} ...\n${help}`, "text"),
    preview: themePreview(palettes, palette, style),
    themes: palettes.map(c => `<code>${Bun.escapeHTML(c)}</code>`).join(", ") }
}

export async function guides(name: string, version: string, site: string, repo: string): Promise<Guide[]> {
  const env = name.toUpperCase(), home = `~/.${name}`, config = `${home}/config.json`
  const { slash, themes, commands, preview } = await reference(name)
  const manual = repo + "/blob/HEAD/GUIDE.md"
  return [
    {
      group: "Getting started", path: "/docs/", label: "Quick start", title: "Terminal coding agent quick start",
      summary: `Install ${name}, connect a model and fix a failing test from your terminal. Review the diff before you commit.`,
      body: `
        <h2 id="install">Install</h2>
        <p>On macOS (Apple silicon) or Linux, run the <a href="/install.sh">installer</a> in your terminal.</p>
        ${command(`curl -fsSL ${site}/install.sh | sh`)}
        <p>The installer verifies the checksum and puts the executable in <code>~/.local/bin</code>. Make sure that directory is on your <code>PATH</code>. See <a href="/docs/installation/">system requirements</a> for supported platforms.</p>
        <h2 id="start">Open a project</h2>
        <p>Start in a repository you trust. Check for any uncommitted changes first.</p>
        ${command(`cd your-project\ngit status --short\n${name}`)}
        <h2 id="model">Choose a model</h2>
        <p>If you already have a provider key in your environment, check the provider shown at startup. Otherwise, pick a provider when prompted.</p>
        <p>Use <code>/connect</code> to switch providers and <code>/model</code> to change models. To run locally, follow the <a href="/ollama/">Ollama</a> or <a href="/lm-studio/">LM Studio</a> guide.</p>
        <h2 id="tests">Fix a failing test</h2>
        <p>Start with a question. Ask “Which command runs the tests for this repository? Show me the file that defines it.” Check the command yourself before running it.</p>
        <p>In a project that uses <code>npm test</code>, enter these lines separately in the agent. Substitute your own test command and failure.</p>
        ${command("/check npm test\nFix the failing login test. Keep the test and the public API unchanged.", "prompt")}
        <p>After an edit, the agent runs the check and can use failures to try a repair. Use <code>Esc</code> to stop the turn. Review the output even if the check passes.</p>
        <h2 id="review">Inspect the patch</h2>
        <p>Open <code>/diff</code> and press Tab to isolate this conversation’s changes. With an empty prompt and nothing running, press Esc twice to undo the last message and its file edits. Use <code>/redo</code> to restore them.</p>
        <p>Press Ctrl+D to exit. Run <code>${name} -c</code> to continue later. See the <a href="${manual}">full command guide</a> for permissions, hooks and session history.</p>`,
    },

    {
      group: "Getting started", path: "/docs/installation/", label: "Installation", title: "Install and update the terminal coding agent",
      summary: `Install ${name} for one user, verify the executable and keep the same settings when you upgrade.`,
      body: `
        <h2>Check your platform</h2>
        <p>Run <code>uname -sm</code>. The standard builds support Apple silicon on macOS 15 or later and Linux x86-64 or ARM64 with glibc and libcurl. Check the <a href="/install.md">preview instructions</a> for Alpine, Android and Windows.</p>
        <h2>Review the installer</h2>
        <p>Read the <a href="/install.sh">shell script</a> first. It selects the binary for your machine and verifies it against the release checksums. Run it as your regular user.</p>
        ${command(`curl -fsSL ${site}/install.sh | sh
~/.local/bin/${name} --version`)}
        <h2>Make the command available</h2>
        <p>If the full path works but the short command fails, add the directory to this shell and check which executable it finds.</p>
        ${command(`export PATH="$HOME/.local/bin:$PATH"
command -v ${name}
${name} doctor`)}
        <p>Keep the export in your shell profile if needed. Continue with <a href="/docs/authentication/">authentication</a>.</p>
        <h2>Upgrade or remove</h2>
        <p>Run <code>${name} upgrade</code> and check <code>${name} --version</code>. To uninstall, remove only the executable you located above. Settings and conversations stay in <code>${home}</code>.</p>`,
    },
    {
      group: "Getting started", path: "/docs/authentication/", label: "Authentication", title: "Sign in or connect a model provider",
      summary: `Connect ${name} through a subscription, a provider API key or a model running on your computer.`,
      body: `
        <h2>Sign in with ChatGPT</h2>
        <p>To use a ChatGPT subscription, start the browser sign-in from your terminal and return after authorizing the connection.</p>
        ${command(`${name} login chatgpt`)}
        <p>Open the agent and check the provider shown in <code>/status</code>. Use <code>/logout</code> to sign out of a provider.</p>
        <h2>Use a provider key</h2>
        <p>Run <code>${name} login</code> to choose a provider. In a session, use <code>/connect</code>. You can also supply a key through a supported environment variable such as <code>OPENAI_API_KEY</code>. Keep the key out of prompts, command history and project files.</p>
        <p>If several accounts are configured, review the <a href="/docs/providers/">provider selection order</a> before sending files.</p>
        <h2>Work locally</h2>
        <p>Start a tool-capable model in <a href="/ollama/">Ollama</a> or <a href="/lm-studio/">LM Studio</a>. Choose that server in <code>/connect</code>. The <a href="/#try">browser demo</a> has a separate connection and requires a Vercel AI Gateway key for model calls.</p>`,
    },
    {
      group: "Usage", path: "/docs/interactive/", label: "Interactive mode", title: "Work interactively in the terminal",
      summary: "Move from a question about a file to a tested edit. Keep control of the commands that run along the way.",
      body: `
        <h2>Start with one file</h2>
        <p>In a trusted checkout, run <code>${name} --mode ask</code>. Type <code>@</code> and pick a file with Tab. For example, in a JavaScript project ask the following.</p>
        ${command(`Read @package.json and explain how to run a single unit test. Leave files unchanged.`, "prompt")}
        <h2>Check the working tree</h2>
        <p>A leading <code>!</code> runs a shell command. Inspect your starting point before asking for an edit.</p>
        ${command(`!git status --short`, "prompt")}
        <p>Ask for a small change. Press Esc to interrupt the turn. Open <code>/monitor</code> to check background jobs or <code>/diff</code> to inspect edits.</p>
        <h2>Keep the project rules nearby</h2>
        <p>Use <code>/init</code> to create project instructions. Review the generated <code>AGENTS.md</code> and include the exact test command and any generated files to avoid editing. See <a href="/docs/keyboard-shortcuts/">keyboard shortcuts</a> for editing a longer prompt.</p>`,
    },
    {
      group: "Usage", path: "/docs/sessions/", label: "Sessions", title: "Resume, fork and export coding sessions",
      summary: "Return to a conversation, explore a different approach or save a readable record of a change.",
      body: `
        <h2>Resume a session</h2>
        <p>Return to the project directory. List saved sessions or reopen the latest one.</p>
        ${command(`${name} sessions
${name} -c`)}
        <p>Use <code>${name} -r</code> to pick a session or pass its ID after <code>-r</code>. In the interface, <code>/resume</code> opens the picker.</p>
        <h2>Branch the conversation</h2>
        <p>Use <code>/rename</code> to give a long investigation a recognizable title. Choose <code>/fork</code> and select an earlier prompt to explore another approach. A conversation fork shares your working directory. Use Git to isolate file changes.</p>
        <h2>Save or start fresh</h2>
        <p><code>/export</code> writes Markdown. Review the file for private content before sharing. <code>/new</code> begins a new session. For a one-off shell request, <code>ask --no-save</code> skips saving the conversation.</p>
        <p>Read about <a href="/docs/privacy/">local session files</a> and <a href="/docs/checkpoints/">undoing edits</a>.</p>`,
    },
    {
      group: "Usage", path: "/docs/context/", label: "Context management", title: "Manage the model context window",
      summary: "Find out what occupies a long conversation and keep the decisions that matter when you summarize it.",
      body: `
        <h2>Inspect context</h2>
        <p>Run <code>/context</code> before adding another large file. If only one function matters, ask for that function and mention its file. Keep full build logs out of the prompt when a failing assertion is enough.</p>
        <h2>Keep specific details</h2>
        <p>Use <code>/compact</code> with a short instruction about what must survive the summary.</p>
        ${command(`/compact Keep the failing test name, the API contract and the two fixes we ruled out.`, "prompt")}
        <p>Ask the agent to restate the plan. Reopen the original source for exact values or code snippets.</p>
        <h2>Switch tasks</h2>
        <p>Start <code>/new</code> for an unrelated task. Put instructions that apply to the entire project in <code>AGENTS.md</code>. Use <a href="/docs/skills/">skills</a> for procedures you only need occasionally.</p>`,
    },
    {
      group: "Configuration", path: "/docs/models/", label: "Models", title: "Select a coding model and reasoning effort",
      summary: "Choose a saved default or use a different model for one command.",
      body: `
        <h2>Find a model ID</h2>
        <p>Run <code>${name} models</code> after connecting a provider. In the interface, open <code>/model</code> and select a model. Check <code>/status</code> before sending a prompt.</p>
        <h2>Override the default</h2>
        <p>Replace <code>MODEL_ID</code> with an ID from the list. A command-line selection takes priority over <code>${env}_MODEL</code> and your saved model.</p>
        ${command(`${name} ask --model MODEL_ID "Where is the test configuration?"`)}
        <h2>Adjust reasoning effort</h2>
        <p>Open <code>/effort</code> or pass <code>--effort</code> with <code>low</code>, <code>medium</code>, <code>high</code> or <code>max</code>. Support depends on the model. Use <code>/effort default</code> to clear the override.</p>
        <p>To change who handles the request, see <a href="/docs/providers/">providers</a>.</p>`,
    },
    {
      group: "Configuration", path: "/docs/providers/", label: "Providers", title: "Configure hosted and local model providers",
      summary: "Check which account the agent uses and connect an OpenAI-compatible server at a custom address.",
      body: `
        <h2>Choose a provider</h2>
        <p><code>/connect</code> opens the provider picker. An explicit model, saved provider settings or a Vercel AI Gateway key can take priority over automatic discovery.</p>
        <h2>Environment variables</h2>
        <p>When no provider is selected, the standard CLI checks these keys in order. The first match wins.</p>
        ${command(`ANTHROPIC_API_KEY
OPENAI_API_KEY
GEMINI_API_KEY
XAI_API_KEY
DEEPSEEK_API_KEY
MISTRAL_API_KEY
OPENROUTER_API_KEY
GROQ_API_KEY`, "text")}
        <p>After that, interactive mode checks for tool-capable models in Ollama and then LM Studio. The Windows preview skips that discovery. See the <a href="${manual}#connect-a-model">connection rules</a>.</p>
        <h2>Use a custom endpoint</h2>
        <p>For a local OpenAI-compatible server, replace the address and name below. Verify the endpoint before providing credentials.</p>
        ${command(`${name} login --url http://127.0.0.1:8000/v1 --name local
${name} models`)}
        <p>Confirm the selected server with <code>/status</code> and try a small request before sending any project context.</p>`,
    },
    {
      group: "Configuration", path: "/docs/permissions/", label: "Permissions", title: "Approval modes, rules and the command sandbox",
      summary: "Control which tools can run, which actions need confirmation and what access commands have on your system.",
      body: `
        <h2>Choose a mode</h2>
        <p>Use <code>/mode</code> or Shift+Tab to switch modes. Start with <code>--mode ask</code> for closer review. Read-only operations can still run. Auto permits more routine work. Full access removes many approval prompts.</p>
        <h2>Set persistent rules</h2>
        <p>Enter one rule at a time. Deny takes precedence over ask, which takes precedence over allow. Open <code>/rules</code> and use Ctrl+X to remove the selected rule.</p>
        ${command(`/rules deny git push
/rules deny .env
/rules ask Edit(migrations/)`, "prompt")}
        <p>Rules apply in all modes. Project rules in <code>.claude/settings.json</code> may deny or require confirmation. They cannot grant permission.</p>
        <h2>Inspect the sandbox</h2>
        <p>Open <code>/sandbox</code> to see what the platform supports. A rule that blocks a command name cannot prevent a script from doing the same work. Windows and Android previews run commands without a sandbox by default. <a href="/docs/hooks/">Hooks</a> run outside it.</p>`,
    },
    {
      group: "Configuration", path: "/docs/themes/", label: "Themes", title: "Preview and select a terminal color theme",
      summary: "Match the interface to your terminal background and check how additions, errors and warnings look.",
      body: `
        <h2>Preview a theme</h2>
        ${preview}
        <p>This sample uses the CLI palettes. The default theme uses your terminal background, shown here on black.</p>
        <p>Open <code>/theme</code>. Move through the choices with the arrow keys. On a tall terminal the menu shows a sample. Press Enter to save the selected theme or Esc to leave the picker.</p>
        <h2>Available palettes</h2>
        <p>${themes}.</p>
        <h2>Check color support</h2>
        <p>The saved choice lives in <code>${config}</code>. If a palette looks different over SSH, compare your terminal’s color support locally and remotely. The <code>NO_COLOR</code> environment variable turns colors off.</p>`,
    },

    {
      group: "Features", path: "/docs/review/", label: "Code review", title: "Review a working tree, commit or branch",
      summary: "Choose the smallest change you want reviewed, inspect the findings and decide what to fix.",
      body: `
        <h2>Choose a scope</h2>
        <p>Run one of these in the interface. With no argument, <code>/review</code> covers work since the default branch and uncommitted changes. Name a commit, range or path to narrow the scope.</p>
        ${command(`/review uncommitted
/review main..HEAD
/review src/api`, "prompt")}
        <h2>Inspect the evidence</h2>
        <p>Reviewers examine the change and additional agents check their findings. Even a small review uses several requests. Use <code>/cost</code> to track spending. For a single question about a small patch, pipe <code>git diff</code> to <code>ask</code> instead.</p>
        <p>Press Esc to stop a review. Use <code>/review fix</code> to work on the findings, then inspect <code>/diff</code> and rerun the relevant tests.</p>
        <h2>Read findings from a script</h2>
        ${command(`${name} review --json HEAD`)}
        <p>Exit code 7 signals an important finding. Handle other failures separately. See <a href="/github-actions/">GitHub Actions</a> for a runner example.</p>`,
    },
    {
      group: "Features", path: "/docs/checkpoints/", label: "Checkpoints", title: "Undo, redo and inspect file changes",
      summary: "Inspect the agent’s edits and choose whether to take back the files alone or the entire last message.",
      body: `
        <h2>Inspect the diff</h2>
        <p>Open <code>/diff</code>. Tab switches from uncommitted changes to edits from this conversation. The conversation view also works without Git. Use the left and right arrows to select a file. Enter mentions it in the prompt.</p>
        <h2>Undo file edits</h2>
        <p>Check <code>/undo list</code> first. Use <code>/undo</code> for the most recent turn’s file changes or <code>/undo 3</code> for three turns. Keep the conversation when you want to discuss a different fix.</p>
        <h2>Take back the message too</h2>
        <p>With the agent idle and the prompt empty, press Esc twice. The last message returns to the prompt and its tracked edits are undone. Use <code>/redo</code> to restore the last undo.</p>
        <p>Check the resulting files, especially if another person edited them. Checkpoints cannot reverse external effects such as publishing a package. Keep a separate Git history.</p>`,
    },
    {
      group: "Features", path: "/docs/checks/", label: "Automated checks", title: "Run automated tests after edits",
      summary: "Give the agent a command with a clear exit status so it can use test failures to correct a patch.",
      body: `
        <h2>Set a check</h2>
        <p>Run the test manually first. Choose a focused command that exits on its own. In a project with an npm test script, enter this in the agent.</p>
        ${command(`/check npm test`, "prompt")}
        <p>Now request an edit. After a turn with changes, a failing check sends its output back to the model for a repair attempt. Use <code>/check</code> without arguments to clear the command.</p>
        <h2>Check a single request</h2>
        ${command(`${name} ask --check "npm test" --max-time 5m "Fix the failing login test"`)}
        <p>Review the exit status and the actual diff. A passing check only covers the cases the command exercised.</p>
        <h2>Diagnose a stuck check</h2>
        <p>Check for watch mode, interactive prompts and missing services. Make sure the command runs from the directory where you launched the agent. See <a href="/docs/permissions/">permissions</a> if it needs additional access.</p>`,
    },
    {
      group: "Integrations", path: "/ollama/", label: "Ollama", title: "Use Ollama as your local coding model",
      summary: `Connect ${name} to a local Ollama model that can call tools. Check which model is running before you share project files.`,
      body: `
        <h2>Check the local server</h2>
        <p>Start <a href="https://ollama.com/download">Ollama</a> and choose a downloaded model with tool support. Automatic detection in the terminal interface requires Ollama 0.30 or later.</p>
        ${command("ollama --version\nollama list\ncurl http://127.0.0.1:11434/api/tags")}
        <p>The <a href="https://docs.ollama.com/api/tags">tags endpoint</a> lists installed models. If the connection fails, start the Ollama app or run <code>ollama serve</code> in a separate terminal. An empty list means you need to download a model first.</p>
        <h2>Choose Ollama explicitly</h2>
        <p>Run <code>${name}</code> in your project, type <code>/connect</code> and choose Ollama. Use <code>/model</code> to select the local model. Check the provider line before sending a prompt. No hosted API key is needed for local inference.</p>
        <h2>Verify that tools work</h2>
        <p>In a repository with a README, ask “Read README.md and quote the first installation step. Leave the files unchanged.” Look for a file read and compare the answer with the file.</p>
        <p>If the server responds but the agent cannot read files, check the model’s tool support. If a hosted provider appears instead, review the <a href="${manual}#connect-a-model">provider selection order</a>. The Windows preview skips local discovery.</p>`,
    },
    {
      group: "Integrations", path: "/lm-studio/", label: "LM Studio", title: "Connect LM Studio to your terminal",
      summary: `Start the LM Studio server, check its model IDs and use a local model with ${name} to inspect a repository.`,
      body: `
        <h2>Load a model and start the server</h2>
        <p>Load a model that supports tool calls in LM Studio. In the Developer tab, turn on <strong>Start Server</strong>. With the LM Studio CLI installed, you can also <a href="https://lmstudio.ai/docs/developer/core/server">start the server</a> from a shell.</p>
        ${command("lms server start\ncurl http://127.0.0.1:1234/v1/models")}
        <p>Check the model ID in the response. The default connection uses port 1234. If you changed the port, compare the address shown in the Developer tab with the URL above.</p>
        <h2>Pick the right server</h2>
        <p>Start <code>${name}</code> and choose LM Studio in <code>/connect</code>. Use <code>/model</code> to select the model ID. When both local servers are running and no provider is configured, the interface checks Ollama first.</p>
        <h2>Check the result in LM Studio</h2>
        <p>Ask “List the top-level folders and explain where the tests live. Leave files unchanged.” Watch the server logs for the request and the terminal for a tool call. A model that only prints a proposed command may need a different tool configuration.</p>
        <p>Run <code>${name} doctor</code> to diagnose the local setup. See the <a href="${manual}#connect-a-model">connection guide</a> if another provider keeps taking precedence.</p>`,
    },
    {
      group: "Integrations", path: "/github-actions/", label: "GitHub Actions", title: "AI code review in GitHub Actions",
      summary: `Install ${name} on a GitHub runner, verify the executable and run a bounded review of a trusted change.`,
      body: `
        <h2>Install the CLI on a runner</h2>
        <p>Add these steps to a trusted Linux job after checkout. This example pins the <a href="${repo}/tree/2cde5d516ad3280aa3c4cf46829676e938e3aee7/tools/setup">setup action</a> to a commit and selects the CLI release separately.</p>
        ${command(`- uses: galfrevn/${name}/tools/setup@2cde5d516ad3280aa3c4cf46829676e938e3aee7
  id: agent
  with:
    version: '${version}'
- name: Check installation
  run: ${name} --version`, "yaml")}
        <p>The action verifies the release checksum and adds the executable to PATH. It does not set up a model. The installation check needs no model credentials.</p>
        <h2>Review a trusted commit</h2>
        <p>Fetch at least two commits for this example. In a trusted job with read-only repository permissions, expose your provider secret only to the review step. Keep secrets out of workflows that run untrusted pull request code.</p>
        ${command(`- name: Review the last change
  env:
    OPENAI_API_KEY: \${{ secrets.OPENAI_API_KEY }}
  run: |
    git diff HEAD^ HEAD | ${name} ask --max-steps 3 --max-time 90s \\
      "Identify a concrete regression in this diff. Include the file and line."`, "yaml")}
        <h2>Decide what should fail the job</h2>
        <p>The example prints an answer in the job log. For a dedicated review with findings as a status code, use <code>${name} review HEAD</code>. Exit code 7 signals an important finding. Other errors need separate handling. See the <a href="${manual}#review">review reference</a> for scope and model usage.</p>`,
    },

    {
      group: "Integrations", path: "/docs/mcp/", label: "MCP servers", title: "Connect tools through the Model Context Protocol",
      summary: "Attach a local command or a Streamable HTTP server to provide additional tools to your coding session.",
      body: `
        <h2>Choose the configuration file</h2>
        <p>Use <code>${home}/mcp.json</code> for personal servers or <code>.mcp.json</code> in the launch directory for a project. The project entry takes precedence when names match and requires trust before it starts.</p>
        <h2>Connect a local tool</h2>
        <p>Replace the example path with an installed MCP executable you trust. Put arguments in a separate array. The server communicates over standard input and output.</p>
        ${command(`{
  "mcpServers": {
    "notes": {
      "command": "/absolute/path/to/notes-server",
      "args": []
    }
  }
}`, "json")}
        <h2>Connect over HTTP</h2>
        <p>For Streamable HTTP, use a <code>url</code> entry instead of <code>command</code>. Keep credentials out of shared configuration.</p>
        ${command(`{
  "mcpServers": {
    "docs": { "url": "https://docs.example.org/mcp" }
  }
}`, "json")}
        <p>Restart in the project directory and request a read-only lookup from the configured server. Review the proposed call before approval. To connect an editor to the agent itself, see <a href="/docs/acp/">ACP</a>.</p>`,
    },
    {
      group: "Integrations", path: "/docs/acp/", label: "ACP editors", title: "Connect an editor with Agent Client Protocol",
      summary: `Configure an ACP client to launch ${name} and exchange prompts, edits and permission requests with the editor.`,
      body: `
        <h2>Verify the executable</h2>
        <p>Connect a model from the terminal first. A graphical editor may have a different PATH, so check the absolute path it should launch.</p>
        ${command(`command -v ${name}
${name} --version`)}
        <h2>Set up the editor</h2>
        <p>In the client’s custom ACP agent settings, set the executable to the path above, the argument list to <code>["acp"]</code> and the working directory to the project root. The equivalent command is below.</p>
        ${command(`${name} acp`)}
        <p>The client starts and manages the process. It waits for protocol messages on standard input. A blank terminal when you launch it by hand is expected.</p>
        <h2>Test the connection</h2>
        <p>Start a new editor session and ask which file defines the test command. Verify the workspace path, provider and any permission prompts. If the executable is missing, check the editor’s environment and restart it. See the <a href="${repo}/blob/HEAD/src/acp.blood">protocol implementation</a> for session methods.</p>`,
    },
    {
      group: "Integrations", path: "/docs/skills/", label: "Skills", title: "Write a reusable project skill",
      summary: "Turn a repeatable procedure into a named skill with instructions the agent can load when needed.",
      body: `
        <h2>Create a skill</h2>
        <p>Save the following as <code>.agents/skills/test-plan/SKILL.md</code> in your repository. Choose a short name and describe when the agent should use it.</p>
        ${command(`---
name: test-plan
description: Plan regression tests for a proposed patch.
---

Read the changed functions and their nearest tests.
List a normal case, an edge case and a failure case.
For each, name the test file and the expected result.
Leave files unchanged.`, "text")}
        <h2>Try it</h2>
        <p>Start a session in the repository. Ask “Use the test-plan skill for the staged changes.” Compare the proposed test files against the actual project layout. Make the description more specific if the wrong skill is selected.</p>
        <h2>Share or keep it local</h2>
        <p>The agent looks for <code>.agents/skills</code> and <code>.claude/skills</code> from the working directory up to the repository root. Personal skills can live in <code>~/.agents/skills</code>, <code>${home}/skills</code> or <code>~/.claude/skills</code>.</p>`,
    },
    {
      group: "Integrations", path: "/docs/hooks/", label: "Hooks", title: "Run hooks before and after tool calls",
      summary: "Add a local check before a tool runs, inspect its result or respond when a turn ends.",
      body: `
        <h2>Choose an event</h2>
        <p><code>PreToolUse</code> runs before a tool, <code>PostToolUse</code> after success and <code>PostToolUseFailure</code> after failure. <code>Stop</code> runs at the end of a main-agent turn.</p>
        <h2>Register a hook</h2>
        <p>Hooks run as your user outside the sandbox. Review the executable first. Only add a trusted script to your own <code>${config}</code>. Merge this example into the existing settings and replace the example path.</p>
        ${command(`{
  "hooks": {
    "PreToolUse": [{
      "matcher": "Bash",
      "hooks": [{
        "type": "command",
        "command": "~/bin/check-command"
      }]
    }]
  }
}`, "json")}
        <h2>Handle input and failures</h2>
        <p>The hook reads JSON on standard input with <code>tool_name</code>, <code>tool_input</code> and <code>cwd</code>. After a call it also receives <code>tool_response</code>. In a pre-tool hook, exit 2 blocks the call. Print the reason so the agent can respond.</p>
        <p>Each hook has a 60-second default timeout. Project files cannot register hooks. See <a href="${manual}#hooks">more examples</a>.</p>`,
    },

    {
      group: "Reference", path: "/docs/cli/", label: "CLI commands", title: "CLI commands, flags and exit codes",
      summary: `Use ${name} from a shell, pipe data into a question and handle the result in a script.`,
      body: `
        <h2>Send a request</h2>
        <p>Run the executable alone for an interactive session. Use <code>ask</code> for one task. Piped text joins the prompt as data. Without a prompt, the input itself becomes the prompt.</p>
        <p>Build a command to review your unstaged changes. The example only updates the text below. Running it in a shell sends the diff to your selected model.</p>
        ${builder(`git diff | ${name} ask`, "What could break here?", [
          ["History", [["Skip", "--no-save"], ["Save", ""]]],
          ["Max steps", ["2", "3", "5", "10"].map(n => [n, "--max-steps " + n])],
          ["Output", [["Text", ""], ["JSON", "--json"], ["JSON lines", "--json-stream"]]],
        ])}
        <p><code>--json</code> returns one object. <code>--json-stream</code> returns events as JSON lines. Supply a JSON Schema file with <code>--schema</code> if your script requires specific fields.</p>
        <h2>Commands and options</h2>
        <p>Run <code>${name} --help</code> to check the options installed on your machine. Review staged changes before using <code>commit</code> and check the destination before using <code>pr</code>.</p>
        ${commands}
        <h2>Exit codes</h2>
        <p>Zero means success. Codes 1 and 2 indicate failure and incorrect usage. Codes 3, 4 and 5 mean the step, cost or time limit was reached. Code 6 signals a schema mismatch, 7 an important review finding and 130 an interruption.</p>`,
    },
    {
      group: "Reference", path: "/docs/slash-commands/", label: "Slash commands", title: "Slash command reference for the interactive terminal",
      summary: "Type / to open the command picker. Use /help for commands and keyboard shortcuts in your installed version.",
      body: `${slash}
        <h2>Aliases</h2>
        <p><code>/connect</code> opens <code>/login</code>. Use <code>/models</code> for <code>/model</code> and <code>/continue</code> for <code>/resume</code>. Both <code>/q</code> and <code>/exit</code> are aliases for <code>/quit</code>.</p>`,
    },
    {
      group: "Reference", path: "/docs/keyboard-shortcuts/", label: "Keyboard shortcuts", title: "Keyboard shortcuts and prompt editing",
      summary: "Edit a prompt, inspect a turn and recover a message without leaving the keyboard.",
      body: `
        <h2>Write a prompt</h2>
        <p><code>Enter</code> sends the prompt. <code>Shift+Enter</code> or <code>Ctrl+J</code> starts a new line. Use <code>Ctrl+G</code> to open the editor and <code>Ctrl+V</code> to paste a picture.</p>
        <p>Type <code>@</code> for files, <code>/</code> for commands or <code>!</code> for the shell. Press <code>Tab</code> to complete a selection. Use the up and down arrows for history or <code>Ctrl+R</code> to search previous prompts.</p>
        <h2>Inspect a turn</h2>
        <p><code>Shift+Tab</code> cycles permission modes. <code>Ctrl+O</code> opens the last turn in full. With the prompt empty, <code>Ctrl+T</code> toggles the available reasoning display. Some providers only return a summary.</p>
        <h2>Stop or undo</h2>
        <p>Press <code>Esc</code> to cancel. When idle with an empty prompt, press <code>Esc Esc</code> to take back the last message and its tracked edits. <code>Ctrl+C</code> cancels or quits and <code>Ctrl+D</code> exits. See <a href="/docs/checkpoints/">checkpoints</a> before undoing work.</p>`,
    },
    {
      group: "Help", path: "/docs/troubleshooting/", label: "Troubleshooting", title: "Diagnose installation, provider and tool errors",
      summary: "Start by checking the executable and the active configuration. Then narrow the failure to a provider, a tool or a project.",
      body: `
        <h2>Command not found</h2>
        ${command(`command -v ${name}
~/.local/bin/${name} --version`)}
        <p>If only the full path works, fix the <a href="/docs/installation/">shell PATH</a>. If both commands fail, check your operating system and architecture against the release assets.</p>
        <h2>The wrong model answers</h2>
        <p>Run the diagnostics below. Review the output before sharing it. In the interface check <code>/status</code>, then choose the provider in <code>/connect</code> and a model in <code>/model</code>.</p>
        ${command(`${name} doctor --json`)}
        <p>For a local model, verify the server separately with the <a href="/ollama/">Ollama</a> or <a href="/lm-studio/">LM Studio</a> checks.</p>
        <h2>A tool is blocked</h2>
        <p>Inspect <code>/rules</code>, <code>/mode</code> and <code>/sandbox</code>. Confirm the path and working directory. A rule that requires approval can block an unattended command. Reproduce the smallest failing operation in an interactive session.</p>
        <h2>Report a reproducible problem</h2>
        <p>Include the version, operating system, terminal and a minimal example in a <a href="${repo}/issues">bug report</a>. Remove keys, private paths and project content first.</p>`,
    },
    {
      group: "Help", path: "/docs/privacy/", label: "Data and privacy", title: "Where project data and session history go",
      summary: "Check which model receives context, what stays on disk and which integrations may use the network.",
      body: `
        <h2>Model requests</h2>
        <p>The selected provider receives the prompt and relevant context, which may include instructions, file contents, tool results and previous messages. Check <code>/status</code> before working in a private checkout. A local model can handle inference on your machine, while shell commands and external tools can still make network requests.</p>
        <h2>Local files</h2>
        <p>Settings live in <code>${config}</code>. Saved conversations use JSON Lines under <code>${home}/sessions/</code>. Checkpoint data under <code>${home}/undo/</code> can include file contents before and after edits. Treat these directories as private.</p>
        <p>For a single shell request, <code>ask --no-save</code> skips conversation storage. It does not change the provider’s data handling or prevent tools from writing files.</p>
        <h2>Before sharing a session</h2>
        <p>Check exported Markdown and diagnostics for prompts, tokens and tool output. Review <a href="/docs/mcp/">MCP servers</a> and <a href="/docs/hooks/">hooks</a> separately. The browser demo works with a sample project in memory.</p>`,
    },
    {
      group: "Help", path: "/docs/costs/", label: "Usage and costs", title: "Track model usage and limit spending",
      summary: "Inspect session costs, set a confirmation threshold or bound a one-off command by requests, time and estimated cost.",
      body: `
        <h2>Set an interactive threshold</h2>
        <p><code>/cost</code> shows session spending. <code>/cost 5</code> asks for confirmation at five US dollars, including reviews and subagents. The setting carries over to later interactive sessions. Use <code>/cost off</code> to remove it.</p>
        <h2>Bound a shell request</h2>
        <p>Choose limits for one request and copy the generated command. The example runs only when you paste it into a shell and press Enter.</p>
        ${builder(`${name} ask`, "Find the test entry point", [
          ["Max steps", ["3", "1", "5", "10"].map(n => [n, "--max-steps " + n])],
          ["Cost (USD)", ["0.10", "0.25", "0.50", "1.00"].map(n => ["$" + n, "--max-cost " + n])],
          ["Time limit", ["90s", "30s", "2m", "5m"].map(n => [n, "--max-time " + n])],
        ])}
        <p>The limits apply to model requests, estimated dollar cost and elapsed time. Check the <a href="/docs/cli/#exit-codes">exit code</a> to see which limit stopped a task.</p>
        <h2>Interpret the estimate</h2>
        <p>The CLI uses reported costs when available and otherwise estimates from gateway prices. A request in progress can take spending over the limit. Check your provider’s billing records for actual charges. Use <code>/context</code> to inspect large inputs before another turn.</p>`,
    },
    {
      group: "Help", path: "/faq/", label: "FAQ", title: "Frequently asked questions",
      summary: `What ${name} costs, when it sends code to a provider, how to control edits and which tools work with it.`,
      body: `
        <h2 id="what">What is ${name}?</h2>
        <p>${name} is an open-source AI coding agent for the terminal. It can search a repository, edit files, run checks and show the resulting diff. You choose the model. <a href="/docs/">Get started</a>.</p>
        <h2 id="cost">Is it free?</h2>
        <p>The CLI is free under the <a href="${repo}/blob/HEAD/LICENSE">Apache 2.0 license</a>. Hosted providers may charge for inference. Use <code>/cost 5</code> to ask for confirmation at five dollars. A request in progress can take the total over that amount.</p>
        <h2 id="keys">Do I need an API key?</h2>
        <p>You can run a local model through <a href="/ollama/">Ollama</a> or <a href="/lm-studio/">LM Studio</a> without a hosted API key. To connect a ChatGPT subscription, run <code>${name} login chatgpt</code> and follow the browser sign-in.</p>
        <h2 id="browser">Can I try it without installing anything?</h2>
        <p>The <a href="/#try">browser terminal</a> lets you explore a sample project with <code>!ls</code> and <code>!cat README.md</code>. Asking the model to edit files there requires a Vercel AI Gateway key.</p>
        <h2 id="privacy">Does my code leave my computer?</h2>
        <p>Hosted models receive prompt context, which can include file contents and tool output. A local model can run inference offline once downloaded. Commands, remote tools and other integrations may still use the network. Check the active provider and <code>/sandbox</code> before working with sensitive code.</p>
        <h2 id="access">Can I control what the agent changes?</h2>
        <p>Start with <code>${name} --mode ask</code> and inspect <code>/rules</code>. For example, <code>/rules deny git push</code> blocks pushes. Keep your work under version control. Windows and Android previews run commands without a sandbox by default.</p>
        <h2 id="tools">Can I connect my editor or an MCP server?</h2>
        <p>Configure an ACP client to launch <code>${name} acp</code>. To give the agent additional tools, configure trusted MCP servers in <code>.mcp.json</code>. See the <a href="${repo}#integrations">integration guide</a>.</p>`,
    },
    {
      group: "Compare", path: "/compare/claude-code/", label: "Claude Code", title: `${name} vs Claude Code`,
      summary: `Trying ${name} as a Claude Code alternative? Check how project instructions load before moving a repository with CLAUDE.md files.`,
      body: `
        <h2>Which instructions apply?</h2>
        <p>Claude Code uses <code>CLAUDE.md</code> for project memory. Its <a href="https://code.claude.com/docs/en/memory">memory documentation</a> explains imports, scoped rules and when it also reads <code>AGENTS.md</code>.</p>
        <p>${name} looks from the repository root down to the directory where you launch it. In each directory it reads <code>AGENTS.md</code> if present, falling back to <code>CLAUDE.md</code> only when that file is absent. If both files exist, put shared instructions in the one you expect it to read.</p>
        <h2>Try it in a monorepo</h2>
        <p>Suppose the root contains <code>AGENTS.md</code> with the package manager and a service contains only <code>CLAUDE.md</code> with its test command. Launch inside that service.</p>
        ${command(`cd packages/api\n${name} --mode ask`)}
        <p>Ask “Which package manager and test command apply here? Quote the relevant project rules before making any changes.” Compare the answer with both files. Check imported instructions and permission rules separately before relying on them.</p>
        <p>See the <a href="${repo}/blob/HEAD/src/prompt.blood">instruction loader</a> and the <a href="${manual}#rules">permission rules</a>.</p>`,
    },
    {
      group: "Compare", path: "/compare/codex/", label: "Codex CLI", title: `${name} vs Codex CLI`,
      summary: `Compare Codex CLI and ${name} for scripted tasks. Translate a non-interactive command, check permissions and choose how to consume the output.`,
      body: `
        <h2>Run the same question from a shell</h2>
        <p>Codex uses <a href="https://developers.openai.com/codex/noninteractive/">codex exec</a> for non-interactive work. The corresponding command in ${name} is <code>ask</code>. Try both from the same checkout with a question whose answer you can verify.</p>
        ${command(`codex exec "Which script runs unit tests? Cite the file."\n${name} ask "Which script runs unit tests? Cite the file."`)}
        <h2>Choose an output format</h2>
        <p>Codex <code>exec --json</code> streams events as JSON lines. In ${name}, <code>ask --json-stream</code> emits events and <code>ask --json</code> returns a single object. Check the fields your script reads before swapping commands.</p>
        ${command(`git diff --cached | ${name} ask --json --max-steps 2 "Summarize the staged changes."`)}
        <h2>Check the execution boundary</h2>
        <p>Codex exec defaults to a read-only sandbox. Check <code>/sandbox</code> and <code>/rules</code> in ${name} before automating a job. A step limit bounds requests, not file access. Use a disposable checkout when evaluating changes.</p>
        <p>For a runner example, see <a href="/github-actions/">GitHub Actions</a>. For authentication options, read the <a href="/faq/#keys">account FAQ</a>.</p>`,
    },
    {
      group: "Compare", path: "/compare/opencode/", label: "OpenCode", title: `${name} vs OpenCode`,
      summary: `Compare how OpenCode and ${name} choose providers and switch models, including what to check when you want local inference.`,
      body: `
        <h2>Switch models in the terminal</h2>
        <p>In OpenCode, use <code>/connect</code> to add a provider, then <code>/models</code> to select a model. The <a href="https://opencode.ai/docs/providers/">OpenCode provider guide</a> covers configuration for local servers and hosted accounts.</p>
        <p>In ${name}, use <code>/connect</code> and then <code>/model</code> (singular). The interface saves your choice. Use <code>${name} models</code> from the shell to list available models.</p>
        <h2>What if the wrong provider appears?</h2>
        <p>Check the command-line model, <code>${name.toUpperCase()}_MODEL</code> and saved settings first. Provider credentials in the environment can also take priority over local discovery. Explicitly select your intended server before submitting code.</p>
        <h2>Compare on one model</h2>
        <p>Start <a href="/ollama/">Ollama</a> or <a href="/lm-studio/">LM Studio</a>. Point both agents at the same model and open a fresh session in the same repository. Ask each to trace a command from its CLI entry point to the function that implements it.</p>
        <p>Check the paths and symbols against the source. Compare tool calls and the context sent to the model. Record the model ID with your results so you can repeat the comparison.</p>`,
    },
    {
      group: "Compare", path: "/compare/pi/", label: "Pi", title: `${name} vs Pi coding agent`,
      summary: `Compare how Pi and ${name} handle repeatable workflows. Decide whether a skill, a shell command or an extension fits your task.`,
      body: `
        <h2>Where does the customization live?</h2>
        <p><a href="https://github.com/earendil-works/pi">Pi</a> supports extensions, skills, prompt templates and themes. Pi packages bundle these resources for sharing. Keep that runtime in mind if your workflow depends on a Pi extension.</p>
        <p>In ${name}, put project skills in <code>.agents/skills/</code>. Use hooks for tool events or the <a href="${repo}/tree/HEAD/tools/extensions">shell extension launcher</a> for reusable prompts and programs. A Pi extension that calls Pi APIs will need adaptation.</p>
        <h2>Try a reusable review prompt</h2>
        <p>For a prompt that only needs a patch, start with a shell pipeline. Stage a small change, inspect the staged diff and run the command.</p>
        ${command(`git diff --cached | ${name} ask "Find missing error handling. Cite the changed line and a failing input."`)}
        <p>If the prompt works, save it as Markdown for the launcher. If you need a check after each edit, use <code>/check</code> with your project’s test command instead. See the <a href="${manual}#hooks">hook examples</a> for actions that depend on tool events.</p>`,
    },
  ]
}
