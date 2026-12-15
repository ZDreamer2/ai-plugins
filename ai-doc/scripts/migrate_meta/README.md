# Migrate AiDoc Meta Files to .ai-doc-meta/

## Overview

Migrate a repository from legacy `.meta/` directories and sibling `*.meta.md` files to the [AiDoc `.ai-doc-meta/` convention](../../Theory/AiDocTerminology.md#aidocmetadoc-files) using the adjacent `migrate_meta` tool and manual reconciliation.

### Input

- Target repository or workspace root
- Paths to keep untouched (such as append-only archives or installed plugin vendor trees)

### Output

- Uncommitted changes relocating `.meta/` directories and companion `*.meta.md` files into `.ai-doc-meta/`, with rebased links, reconciled references, and verified results

## Workflow

### Step 1: Preview the migration with a dry run

From the target repository root, run the adjacent migration script in dry-run mode (resolving `<this-doc-dir>` to the directory containing this document):

```bash
python3 -B -S "<this-doc-dir>/__main__.py" --dry-run [--exclude <path> ...] .
```

Pass `--exclude` for installed agent/plugin vendor directories (such as `.agents`, `.claude`, `.codex`, `.pi`) and any append-only archives to keep untouched.

Review the dry-run report before changing files:

- Nested Git repositories are skipped automatically; determine which belong to the workspace and migrate each separately.
- Symlinks are skipped automatically; note any `*.meta.md` symlinks for manual handling.

### Step 2: Run the migration

Run the script without `--dry-run` on the target root and each nested Git repository to migrate, keeping the required `--exclude` paths:

```bash
python3 -B -S "<this-doc-dir>/__main__.py" [--exclude <path> ...] <repo-root>
```

### Step 3: Reconcile non-mechanical references

The script rewrites relative Markdown links and `edit-only-context` frontmatter only for paths moved within the same run. Inspect and update what it cannot cover automatically:

- Cross-repository links targeting `*.meta.md` files moved in another repository.
- Skipped `*.meta.md` symlinks.
- Live references in prose, scripts, tests, or packaging filters describing `.meta/` or sibling `*.meta.md` placement.
- Any `edit-only-context` pointers or links targeting `.meta/` or `*.meta.md` paths relocated prior to this run.

### Step 4: Verify the migrated repository

- Run `python3 -B -S "<this-doc-dir>/../check_doc"` on the migrated `.ai-doc-meta/*.meta.md` files and edited Markdown documents, fixing link errors introduced by the relocation.
- Scan active repository trees to confirm no sibling `*.meta.md` files, legacy `.meta/` directories, or unmigrated `edit-only-context` pointers remain.
- Run relevant project tests or linters when scripts, filters, or tests changed.
- Leave changes uncommitted and summarize what was migrated, reconciled manually, or left unresolved.
