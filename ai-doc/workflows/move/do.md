# MoveDocs Workflow Documentation

## Overview

Moves documentation files while maintaining reference integrity across the codebase.

### Input
- Source path (file or folder)
- Destination path

### Output
- Files moved to new location
- All references updated
- No broken references remain

## Workflow

### Step 1: Identify files to move

Review foundational document:
- [AiDoc terminology](../../Theory/AiDocTerminology.md) - Apply the `.ai-doc-meta/` companion meta convention when pairing documents for the move

Determine all files that need moving:
- For single file: check for its companion `.ai-doc-meta/<name>.meta.md` file (per [AiDocMetaDoc files](../../Theory/AiDocTerminology.md#aidocmetadoc-files)) and pair it with the destination's `.ai-doc-meta/` directory
- For folder: list all contents including `.ai-doc-meta/` subdirectories

### Step 2: Search for references

Before moving, find all references to the source paths:

```
../../scripts/find-doc.py <path fragment>
```

Search tools respect .gitignore by default and skip nested repositories without any signal, so this script SHOULD be used in their place for first pass at least.

Classify the results before editing. Live references are updated; append-only records - session logs, finished plans, IDE state - are left as written. Pass `--exclude <name>` to drop a classified directory from later runs.

Include Markdown links, frontmatter paths and legacy literal references. Interpret their bases using the [reference path rules](../../Theory/References/ReferencePathManagement.md).

### Step 3: Move files

For each identified file, call:

```
../../scripts/move-doc.py <source> <destination>
```

`<source>` and `<destination>` have the same meaning as in `git mv`.

### Step 4: Update references

Update all found references in source files:
- Replace old paths with new paths
- Maintain original reference format
- Rebase document-relative references inside moved files so they still resolve to the same targets. Keep `AI_DOC_PLUGIN/...` references plugin-root-relative.

### Step 5: Verify no broken references

Re-run the Step 2 search. What remains MUST be only the records deliberately left as written.

Run `python3 "<this-workflow-dir>/../../scripts/check_doc" <moved-or-edited-doc> [<moved-or-edited-doc> ...]` from the task's working directory for moved documents and edited Markdown referrers. Review findings for references broken by the move; unrelated pre-existing findings do not require changes in this workflow.

## Key Principles

- Companion `.ai-doc-meta/*.meta.md` files MUST move together with their main AiDocs into the destination's `.ai-doc-meta/` directory
- Verification is mandatory - workflow incomplete without confirming no broken references
