# README.meta.md

Specification for creating and editing [README.md](../README.md). Defines purpose, usage patterns, and constraints.

## README.md goals and principles

- Guides an agent migrating an external repository from the legacy `.meta/` directory and sibling `*.meta.md` layout to the `.ai-doc-meta/` convention using the adjacent `migrate_meta` tool.
- Stays standalone beside the script rather than wiring into the `/ai-doc` hub skill, so routine `/ai-doc` sessions pay no context cost for a one-time repository migration.
- Coordinates script execution with the manual reconciliation and verification the script cannot perform mechanically, leaving CLI flag details and rewriting mechanics to the script itself.
- Works from any installed copy of `ai-doc` without assuming a specific host or target project layout.

## AiDocFormat

[WorkflowDoc format](../../../Formats/WorkflowDoc/WorkflowDoc.format.md)

## MUST read before editing README.md

- [StartSimple methodology](../../../Theory/StartSimple.md) - Keeps the migration workflow limited to proven coordination steps and real mechanical gaps rather than speculative edge cases.
- [AiDoc terminology](../../../Theory/AiDocTerminology.md) - Defines the `.ai-doc-meta/` placement convention that the migration targets.
- `ai-doc/scripts/migrate_meta/__init__.py` and `ai-doc/scripts/migrate_meta/_migrate.py` - Own the script's CLI contract, default exclusions, nested-repository handling, and symlink behavior so the guide stays aligned without duplicating mechanics.

## MAY read for additional context before editing README.md

- [Reference path management](../../../Theory/References/ReferencePathManagement.md) - Relevant when clarifying how document-relative links, `AI_DOC_PLUGIN/...`, or cross-boundary references behave after relocation.
- [Marketplace Markdown authoring syntax](../../../../ai-marketplace/docs/AuthoringSyntax.md) - Relevant when changing bundled script command invocations or agent-executed path-resolution wording.
- `ai-doc/scripts/check_doc/_check.py` - Relevant when aligning post-migration validation steps with what `check_doc` inspects and does not inspect.

## README.md typical use context

### 💡 Distinct usage patterns for README.md

#### Direct reference for migrating a repository to .ai-doc-meta/

Usage has not yet been observed. Intended use is a developer pointing an agent directly at this file inside an installed `ai-doc` plugin (or the `ai-doc` source tree) to migrate a codebase.

### Role README.md serves during use

- End-to-end procedure for migrating a repository with `migrate_meta`, reconciling non-mechanical references, and verifying the result with `check_doc`.
