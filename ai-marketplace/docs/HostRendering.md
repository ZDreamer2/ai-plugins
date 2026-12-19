# Host Rendering for zd-plugins

The build renders shared plugin sources for Claude Code, Codex, Pi and Antigravity (AGY). Use this reference when deciding how content behaves in each host; [authoring syntax](AuthoringSyntax.md) owns the rules for writing it. Development lifecycle and testing procedures belong to the consuming marketplace's guidance.

## Generated metadata

`ai-plugin.yml` is the only hand-written plugin manifest. The build resolves its identity once and generates:

| Host | Per-plugin metadata | Root registry |
|------|---------------------|---------------|
| Claude Code | `.claude-plugin/plugin.json`: the resolved manifest, including additional source keys | `.claude-plugin/marketplace.json` |
| Codex | `.codex-plugin/plugin.json`: `name`, `version`, `description`, `author`, plus `"skills": "./skills/"` when that folder exists | `.agents/plugins/marketplace.json` |
| Pi | `package.json`: package identity and explicit skill/extension entry points; `.pi-plugin/plugin.json`: resolved name and version for bundled scripts | None; each plugin is an independent package |
| Antigravity (AGY) | `plugin.json`: `$schema`, `name`, `version`, `description` and filtered `author` (`name`, `email`, `url`) | None; each plugin is self-contained |

Marketplace branding comes from optional source-root `.marketplace/identity.json`: `name`, `owner`, `description`, `display_name` and `pi_package_prefix`. Claude uses the configured name, owner and description; Codex uses the name and `interface.displayName`; Pi prepends the package prefix to the resolved plugin name. The independent Pi validator reads the same source configuration. Missing configuration preserves zd-plugins defaults; present configuration requires all five fields and is validated before output replacement. See the [maintainer guide](../../@common/docs/Maintaining.md) for accepted values.

Automatic plugin versions use the UTC timestamp of the latest Git commit touching the plugin, `@common` or any mounted source directory, including nested mounts. The build formats it as `YY.MM.DDHHMMSS` with each numeric component normalized to an integer string, preserving internal time zeros. Explicit versions are unchanged. Claude installer stamps use fixed-width `YY.MM.DDHHMM` in UTC.

Additional manifest keys such as `hooks`, `mcpServers` and `lsp` pass through to Claude metadata unchanged. Codex and Pi metadata carry only their fixed generated fields; Pi packages do not activate Claude hook configuration.

A Pi package with one skill has this shape:

```json
{
  "name": "@zdreamer2/pi-plugin-<plugin-name>",
  "version": "<resolved version>",
  "description": "<manifest description>",
  "keywords": ["pi-package"],
  "pi": {
    "skills": ["./skills/<skill>"]
  }
}
```

`pi.skills` explicitly lists published skill directories under `skills/`. If present, extension entry points at `extensions/*/index.js`, `index.mjs` or `index.ts` are listed in `pi.extensions`. Workflows, scripts and materialized `@common` resources retain their source layout.

## Skill frontmatter and identity

| Source field | Claude Code | Codex | Pi | Antigravity (AGY) |
|--------------|-------------|-------|----|-------------------|
| `name` | Kept | Kept; invocation uses `$plugin:skill` | Rewritten to the namespaced name below | Kept; invocation uses `/skill` |
| `description` | Kept | Kept; argument hint appended | Kept unchanged | Kept; argument hint appended |
| `argument-hint` | Usage hint | Folded into description as `Usage: $plugin:skill <hint>.` | Dropped | Folded into description as `Usage: /skill <hint>.` |
| `disable-model-invocation` | Controls automatic invocation | `true` generates `agents/openai.yaml` with `policy.allow_implicit_invocation: false` | Kept | Kept |
| `user-invocable` | Controls direct invocation | Dropped | Dropped | Dropped |
| Other fields | Kept | Dropped; non-default unsupported values reported | Keeps `license`, `compatibility`, `metadata`, `allowed-tools`; drops other fields | Keeps `license`, `compatibility`; drops and reports other non-default fields |

Descriptions are the routing signal Codex and Pi use before loading a skill. Codex folds the hint into that signal; Pi does not. Do not hand-write the generated Codex `agents/openai.yaml`: the build fails on a collision.

Pi uses the resolved manifest name as the namespace. A same-named hub skill keeps that name (`crm` -> `/skill:crm`); other skills receive the plugin prefix (`forge` + `load` -> `/skill:forge-load`). A plugin directory name that differs from its manifest name is not an alias.

Before writing any tree, the build rejects invalid, duplicate or overlength Pi skill names. Names use lowercase letters, numbers and single hyphens, with a 64-character limit. It also rejects missing or malformed frontmatter, a source name differing from the skill directory, empty instructions, missing descriptions and descriptions over 1024 characters.

## Document and script paths

Claude and Codex load installed caches; project-local Pi loads generated package roots. Document-relative links work in each location, including inside a plugin's bundled `@common` folder. Ordinary document links and agent-executed script paths pass through the builder unchanged.

The agent reads linked context explicitly when needed and resolves script paths from the containing document to quoted absolute paths, retaining the task's working directory. This supports reuse of sufficient, current context on repeated skill use without depending on source-checkout paths or another plugin's installation.

When a plugin ships executables under `bin/`, Claude Code exposes that directory on `PATH` natively, while Codex and Antigravity (AGY) do not. For Codex and Antigravity, the builder automatically prepends a short command-path instruction to each rendered `SKILL.md` naming the plugin's bundled CLI command prefixes (`<prefix>-*` for hyphenated executables, literal names otherwise) so the agent resolves `../../bin/<command>` relative to `SKILL.md` instead of searching `PATH`. Plugins without `bin/` executables and non-skill Markdown files are unchanged.

## Agent placeholders

Tools and skill invocations have different host names. These markers own the whole operation or invocation, not just its prefix. The extra `$` keeps the examples literal in this rendered reference:

| Marker shown literally | Claude output | Codex output | Pi output | Antigravity (AGY) output |
|-----------------------|---------------|--------------|-----------|--------------------------|
| `$${AGENT_SUBAGENT_TOOL}` | `Agent` | `spawn_agent` | `subagent` | `invoke_subagent` |
| `$${AGENT_FORK}` | the Agent tool with `subagent_type: fork` | `spawn_agent` with `fork_turns: "all"` | `subagent` with `context: "fork"` and `model: "inherit"` | `invoke_subagent` with `TypeName: "self"` (fresh context) |
| `$${AGENT_SUBAGENT_FOLLOWUP_TOOL}` | `SendMessage` | `followup_task` | `subagent` with `steer` for a running child or `resume` for a completed child | `send_message` |
| `$${AGENT_QUESTION_TOOL}` | `AskUserQuestion` | `request_user_input_async` | `ask_user_question` | `ask_question` |
| `$${AGENT_SKILL(example)}` | `/example` | `$example:example` | `/skill:example` | `/example` |
| `$${AGENT_SKILL(example:run)}` | `/example:run` | `$example:run` | `/skill:example-run` | `/run` |

The fork marker also renders a gloss explaining inherited parent context. It owns a whole phrase because hosts express the fork through different arguments; substituting a tool name alone would not specify the operation.

The vocabulary covers only constructs with deliberate supported renderings. `TaskCreate`, model aliases and fixed-kind workers such as `subagent_type: claude` remain literal. A fixed-kind worker is not a context-inheriting fork.

Agent placeholders are resolved after Markdown composition, including in text inserted by templates. The builder then adapts skill frontmatter and produces the host's companions and reports.

## Markdown composition

Markdown uses native Jinja includes and conditionals by default. The build strips build-only frontmatter and renders the body for the selected host. `build-template: false` leaves the document's Jinja syntax literal; it does not disable agent placeholders or host conversion. See the [authoring syntax](AuthoringSyntax.md#markdown-templates) for source rules.

All four hosts receive a mounted folder's files at the consuming path. The build evaluates Markdown with that path's variables and `build.host`; using an undefined variable fails rendering. The `.marketplace-build.yml` files stay in source. Pi preflight checks mounted skills under the consuming plugin, and Pi validation rejects published build configs.

The loader resolves each include relative to the declaring file's logical path and rebases static Markdown links from each fragment directly to the final output. Including a file does not add it to the distribution. An external fragment's relative targets are checked against the files the consuming plugin publishes.

## Runtime and host-specific behavior

Hook configuration retains `${CLAUDE_PLUGIN_ROOT}` literally: the host supplies the installed plugin root when executing the hook. Configuration files are copied without Markdown rendering. Host variables belong where the host expands them, rather than in document references or agent-executed commands.

Claude skill text can use `$ARGUMENTS` for invocation arguments, `$ARGUMENTS[N]` or `$N` for indexed arguments, and `${CLAUDE_SESSION_ID}` for the session identifier. Codex and Pi do not substitute these values in skill text. Pi does not emulate `${CLAUDE_PLUGIN_ROOT}`. Host-specific MCP naming and configuration belong to the target integration rather than the generic skill format.

## Construct reports

The build writes `codex-report.md`, `pi-report.md` and `agy-report.md` beside the generated trees. They list constructs left literal, grouped by plugin or shared origin, with file and line:

- Codex: host variables, tool names, skill invocation wording, `AI_DOC_PLUGIN` references and dropped frontmatter.
- Pi: host-specific invocations, tools, variables and roots, and cross-plugin references.
- Antigravity (AGY): host variables, non-AGY tool names, qualified cross-host skill invocations, `AI_DOC_PLUGIN` references and dropped frontmatter.

Reports scan skills, supporting documents, examples and meta documents. Their lexical finding counts are not counts of broken skills: they are adaptation backlogs, not build gates. Reports remain outside published build repositories; CI keeps them in the pipeline artifact.

Output inspection and host acceptance follow the consuming marketplace's testing procedures.
