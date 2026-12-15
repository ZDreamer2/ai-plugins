"""Tests for migrate_meta public API and CLI.

From the ai-doc plugin root:
    python3 -B -S -m unittest discover -s scripts/migrate_meta/tests -t scripts -v
"""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from migrate_meta import MigrationError, migrate


SCRIPTS_ROOT = Path(__file__).resolve().parents[2]
MIGRATE_SCRIPT = SCRIPTS_ROOT / "migrate_meta" / "__main__.py"
CHECK_DOC_SCRIPT = SCRIPTS_ROOT / "check_doc" / "__main__.py"


class MigrateMetaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith("GIT_"):
                del self.env[key]
        self.env.update(
            {
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "PYTHONDONTWRITEBYTECODE": "1",
            }
        )
        self.init_repo(self.repo)

    def git(self, *args: str, repo: Path | None = None) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=repo or self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def init_repo(self, repo: Path) -> None:
        self.git("init", "--quiet", repo=repo)
        self.git("config", "user.name", "Test", repo=repo)
        self.git("config", "user.email", "test@example.invalid", repo=repo)

    def write(
        self, name: str, content: str = "", *, repo: Path | None = None
    ) -> Path:
        path = (repo or self.repo) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        return path

    def read(self, name: str, *, repo: Path | None = None) -> str:
        path = (repo or self.repo) / name
        with path.open("r", encoding="utf-8", newline="") as handle:
            return handle.read()

    def commit(self, repo: Path | None = None) -> None:
        self.git("add", "--all", repo=repo)
        self.git("commit", "--quiet", "-m", "fixture", repo=repo)

    def run_cli(
        self, *args: str, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", "-S", str(MIGRATE_SCRIPT), *args],
            cwd=cwd or self.repo,
            env=self.env,
            capture_output=True,
            text=True,
        )

    def run_check_doc(self, *docs: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", "-S", str(CHECK_DOC_SCRIPT), *map(str, docs)],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
        )

    def test_git_aware_companion_moves_and_check_doc_validation(self) -> None:
        self.write("docs/guide.md", "# Guide\n")
        self.write(
            "docs/guide.meta.md",
            "# guide.meta.md\n\nTarget: [Guide](guide.md)\n"
            "Format: [Fmt](AI_DOC_PLUGIN/Formats/BaseDoc/BaseDoc.format.md)\n"
            "Spec: [Spec](spec.format.md#rules)\n",
        )
        self.write("docs/spec.format.md", "# Spec\n")
        self.write(
            "docs/spec.format.meta.md",
            "# spec.format.meta.md\n\nTarget: [Spec](spec.format.md)\n",
        )
        self.commit()

        result = self.run_cli(str(self.repo))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(result.stderr, "")
        self.assertIn("2 metas moved", result.stdout)

        self.assertFalse((self.repo / "docs/guide.meta.md").exists())
        self.assertTrue((self.repo / "docs/.ai-doc-meta/guide.meta.md").is_file())
        self.assertTrue(
            (self.repo / "docs/.ai-doc-meta/spec.format.meta.md").is_file()
        )

        # Verify Git tracked the moves as renames in the index (RM = renamed + link edits).
        status = self.git("status", "--porcelain")
        self.assertIn("RM docs/guide.meta.md -> docs/.ai-doc-meta/guide.meta.md", status)
        self.assertIn(
            "RM docs/spec.format.meta.md -> docs/.ai-doc-meta/spec.format.meta.md",
            status,
        )

        guide_meta = self.read("docs/.ai-doc-meta/guide.meta.md")
        self.assertIn("[Guide](../guide.md)", guide_meta)
        self.assertIn(
            "[Fmt](AI_DOC_PLUGIN/Formats/BaseDoc/BaseDoc.format.md)", guide_meta
        )
        self.assertIn("[Spec](../spec.format.md#rules)", guide_meta)

        check = self.run_check_doc(
            self.repo / "docs/guide.md",
            self.repo / "docs/.ai-doc-meta/guide.meta.md",
            self.repo / "docs/spec.format.md",
            self.repo / "docs/.ai-doc-meta/spec.format.meta.md",
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_untracked_and_non_git_moves(self) -> None:
        self.write("tracked.md", "# Tracked\n")
        self.write("tracked.meta.md", "[Tracked](tracked.md)\n")
        self.commit()
        self.write("draft.md", "# Draft\n")
        self.write("draft.meta.md", "[Draft](draft.md)\n")

        result = self.run_cli(str(self.repo))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("draft.meta.md -> .ai-doc-meta/draft.meta.md [untracked]", result.stdout)
        self.assertTrue((self.repo / ".ai-doc-meta/draft.meta.md").is_file())
        self.assertEqual(
            self.read(".ai-doc-meta/draft.meta.md"), "[Draft](../draft.md)\n"
        )

        plain_dir = self.root / "plain"
        plain_dir.mkdir()
        self.write("a.md", "# A\n", repo=plain_dir)
        self.write("a.meta.md", "[A](a.md)\n", repo=plain_dir)
        report = migrate(plain_dir)
        self.assertIsNone(report.repo_root)
        self.assertEqual(len(report.moved_metas), 1)
        self.assertFalse(report.moved_metas[0].via_git)
        self.assertEqual(
            self.read(".ai-doc-meta/a.meta.md", repo=plain_dir), "[A](../a.md)\n"
        )

    def test_meta_dir_rename_and_uniform_nested_meta_layout(self) -> None:
        self.write(
            "docs/search.md",
            "See [Eval](.meta/search.eval/Eval.md).\n",
        )
        self.write(
            "docs/dir-ref.md",
            "See [Dir](.meta/search.eval/).\n",
        )
        self.write("docs/search.meta.md", "[Search](search.md)\n")
        self.write(
            "docs/.meta/search.eval/Eval.md",
            "---\nedit-only-context: ../../search.meta.md\n---\n"
            "[Search](../../search.md) [SelfMeta](Eval.meta.md)\n",
        )
        self.write(
            "docs/.meta/search.eval/Eval.meta.md",
            "[Eval](Eval.md)\n[Search](../../search.md)\n"
            "[SearchMeta](../../search.meta.md)\n"
            "[Fmt](AI_DOC_PLUGIN/Formats/BaseDoc/BaseDoc.format.md)\n",
        )
        # Direct child inside .meta/ with its own companion meta.
        self.write("docs/.meta/notes.md", "# Notes\n")
        self.write("docs/.meta/notes.meta.md", "[Notes](notes.md)\n")
        self.commit()
        # Also include an untracked file inside the tracked .meta/ directory.
        self.write("docs/.meta/search.eval/scratch.txt", "temp\n")

        report = migrate(self.repo)
        self.assertEqual(len(report.renamed_dirs), 1)
        self.assertEqual(len(report.moved_metas), 3)
        self.assertFalse((self.repo / "docs/.meta").exists())
        self.assertTrue((self.repo / "docs/.ai-doc-meta/search.eval/Eval.md").is_file())
        self.assertTrue(
            (self.repo / "docs/.ai-doc-meta/search.eval/scratch.txt").is_file()
        )
        self.assertTrue(
            (self.repo / "docs/.ai-doc-meta/search.eval/.ai-doc-meta/Eval.meta.md").is_file()
        )
        self.assertTrue(
            (self.repo / "docs/.ai-doc-meta/.ai-doc-meta/notes.meta.md").is_file()
        )

        self.assertEqual(
            self.read("docs/search.md"),
            "See [Eval](.ai-doc-meta/search.eval/Eval.md).\n",
        )
        self.assertEqual(
            self.read("docs/dir-ref.md"),
            "See [Dir](.ai-doc-meta/search.eval/).\n",
        )
        self.assertEqual(
            self.read("docs/.ai-doc-meta/search.eval/Eval.md"),
            "---\nedit-only-context: ../search.meta.md\n---\n"
            "[Search](../../search.md) [SelfMeta](.ai-doc-meta/Eval.meta.md)\n",
        )
        self.assertEqual(
            self.read("docs/.ai-doc-meta/search.eval/.ai-doc-meta/Eval.meta.md"),
            "[Eval](../Eval.md)\n[Search](../../../search.md)\n"
            "[SearchMeta](../../search.meta.md)\n"
            "[Fmt](AI_DOC_PLUGIN/Formats/BaseDoc/BaseDoc.format.md)\n",
        )
        self.assertEqual(
            self.read("docs/.ai-doc-meta/.ai-doc-meta/notes.meta.md"),
            "[Notes](../notes.md)\n",
        )

        check = self.run_check_doc(
            self.repo / "docs/search.md",
            self.repo / "docs/.ai-doc-meta/search.meta.md",
            self.repo / "docs/.ai-doc-meta/search.eval/Eval.md",
            self.repo / "docs/.ai-doc-meta/search.eval/.ai-doc-meta/Eval.meta.md",
            self.repo / "docs/.ai-doc-meta/notes.md",
            self.repo / "docs/.ai-doc-meta/.ai-doc-meta/notes.meta.md",
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_merge_meta_dir_into_existing_ai_doc_meta(self) -> None:
        self.write("docs/existing.md", "# Existing\n")
        self.write("docs/.ai-doc-meta/existing.meta.md", "[Existing](../existing.md)\n")
        # Same filename inside .meta/ must land in .ai-doc-meta/.ai-doc-meta/ without colliding.
        self.write("docs/.meta/existing.md", "# Nested\n")
        self.write("docs/.meta/existing.meta.md", "[Nested](existing.md)\n")
        self.write("docs/.meta/sub/extra.md", "# Extra\n")
        self.commit()

        report = migrate(self.repo)
        self.assertEqual(len(report.renamed_dirs), 1)
        self.assertEqual(len(report.moved_metas), 1)
        self.assertFalse((self.repo / "docs/.meta").exists())
        self.assertEqual(
            self.read("docs/.ai-doc-meta/existing.meta.md"),
            "[Existing](../existing.md)\n",
        )
        self.assertEqual(
            self.read("docs/.ai-doc-meta/.ai-doc-meta/existing.meta.md"),
            "[Nested](../existing.md)\n",
        )
        self.assertTrue((self.repo / "docs/.ai-doc-meta/sub/extra.md").is_file())

    def test_markdown_link_rebasing_same_dir_cross_dir_and_syntax_preservation(self) -> None:
        self.write("a/doc.md", "# Doc\nSee [Meta](doc.meta.md) and [Placeholder](ghost.meta.md).\n")
        self.write("a/sibling.md", "# Sibling\n")
        self.write("a/sibling.meta.md", "[Sibling](sibling.md)\n")
        self.write("a/sub/child.md", "# Child\n")
        self.write("a/sub/child.meta.md", "[Child](child.md)\n")
        self.write("b/other.md", "# Other\n")
        self.write("b/other.meta.md", "[Other](other.md)\n")
        self.write("a/space name.md", "# Space\n")
        self.write("a/file(one).md", "# Parens\n")
        self.write("a/Отчет.md", "# Report\n")
        self.write("a/pic.png", "png")

        meta_content = (
            "[Doc](doc.md \"Title\")\r\n"
            "[SameMeta](sibling.meta.md#sec)\r\n"
            "[CrossMeta](../b/other.meta.md?raw=1#top)\r\n"
            "[ChildMeta](sub/child.meta.md)\r\n"
            "[Planned](planned.md)\r\n"
            "[Space](<space name.md> 'Quoted')\r\n"
            "[Encoded](space%20name.md)\r\n"
            "[Parens](file(one).md)\r\n"
            "[Cyrillic](Отчет.md)\r\n"
            "![Image](pic.png)\r\n"
            "[External](https://example.invalid/doc.md)\r\n"
            "[Anchor](#section)\r\n"
            "[Plugin](AI_DOC_PLUGIN/Theory/AiDocTerminology.md)\r\n"
            "`[InlineCode](doc.md)`\r\n"
            "<!-- [Comment](doc.md) -->\r\n"
            "```md\r\n"
            "[Fenced](doc.md)\r\n"
            "```\r\n"
            "~~~\r\n"
            "[TildeFenced](doc.md)\r\n"
            "~~~\r\n"
        )
        self.write("a/doc.meta.md", meta_content)
        self.commit()

        migrate(self.repo)

        # Non-moved doc updates real meta link but ignores non-existent placeholder.
        self.assertEqual(
            self.read("a/doc.md"),
            "# Doc\nSee [Meta](.ai-doc-meta/doc.meta.md) and [Placeholder](ghost.meta.md).\n",
        )

        migrated = self.read("a/.ai-doc-meta/doc.meta.md")
        expected = (
            "[Doc](../doc.md \"Title\")\r\n"
            "[SameMeta](sibling.meta.md#sec)\r\n"
            "[CrossMeta](../../b/.ai-doc-meta/other.meta.md?raw=1#top)\r\n"
            "[ChildMeta](../sub/.ai-doc-meta/child.meta.md)\r\n"
            "[Planned](../planned.md)\r\n"
            "[Space](<../space name.md> 'Quoted')\r\n"
            "[Encoded](../space%20name.md)\r\n"
            "[Parens](../file(one).md)\r\n"
            "[Cyrillic](../Отчет.md)\r\n"
            "![Image](../pic.png)\r\n"
            "[External](https://example.invalid/doc.md)\r\n"
            "[Anchor](#section)\r\n"
            "[Plugin](AI_DOC_PLUGIN/Theory/AiDocTerminology.md)\r\n"
            "`[InlineCode](doc.md)`\r\n"
            "<!-- [Comment](doc.md) -->\r\n"
            "```md\r\n"
            "[Fenced](doc.md)\r\n"
            "```\r\n"
            "~~~\r\n"
            "[TildeFenced](doc.md)\r\n"
            "~~~\r\n"
        )
        self.assertEqual(migrated, expected)

    def test_edit_only_context_frontmatter_variants(self) -> None:
        self.write("domain/Entity.md", "# Entity\n")
        self.write("domain/Entity.meta.md", "[Entity](Entity.md)\n")
        self.write("domain/docs/same.md", "# Same\n")
        self.write("domain/docs/same.meta.md", "[Same](same.md)\n")

        self.write(
            "domain/docs/unquoted.md",
            "---\nname: sample\nedit-only-context: ../Entity.meta.md # comment\n"
            "nested:\n  edit-only-context: ../Entity.meta.md\n---\nBody\n",
        )
        self.write(
            "domain/docs/single.md",
            "---\r\n'edit-only-context': 'same.meta.md'\r\n---\r\nBody\r\n",
        )
        self.write(
            "domain/docs/double.md",
            '---\n"edit-only-context": "../Entity.meta.md"\n---\nBody\n',
        )
        self.write(
            "domain/docs/block_list.md",
            "---\nedit-only-context:\n  - ../Entity.meta.md\n  - same.meta.md\n"
            "  - AI_DOC_PLUGIN/Formats/BaseDoc/BaseDoc.format.md\n---\nBody\n",
        )
        self.write(
            "domain/docs/untouched.md",
            "---\nedit-only-context: AI_DOC_PLUGIN/Formats/BaseDoc/BaseDoc.format.md\n---\nBody\n",
        )
        self.write(
            "domain/docs/placeholder.md",
            "---\nedit-only-context: [Format path]\n---\nBody\n",
        )
        self.commit()

        migrate(self.repo)

        self.assertEqual(
            self.read("domain/docs/unquoted.md"),
            "---\nname: sample\nedit-only-context: ../.ai-doc-meta/Entity.meta.md # comment\n"
            "nested:\n  edit-only-context: ../Entity.meta.md\n---\nBody\n",
        )
        self.assertEqual(
            self.read("domain/docs/single.md"),
            "---\r\n'edit-only-context': '.ai-doc-meta/same.meta.md'\r\n---\r\nBody\r\n",
        )
        self.assertEqual(
            self.read("domain/docs/double.md"),
            '---\n"edit-only-context": "../.ai-doc-meta/Entity.meta.md"\n---\nBody\n',
        )
        self.assertEqual(
            self.read("domain/docs/block_list.md"),
            "---\nedit-only-context:\n  - ../.ai-doc-meta/Entity.meta.md\n"
            "  - .ai-doc-meta/same.meta.md\n"
            "  - AI_DOC_PLUGIN/Formats/BaseDoc/BaseDoc.format.md\n---\nBody\n",
        )
        self.assertEqual(
            self.read("domain/docs/untouched.md"),
            "---\nedit-only-context: AI_DOC_PLUGIN/Formats/BaseDoc/BaseDoc.format.md\n---\nBody\n",
        )
        self.assertEqual(
            self.read("domain/docs/placeholder.md"),
            "---\nedit-only-context: [Format path]\n---\nBody\n",
        )

    def test_excludes_nested_repos_and_dot_directories(self) -> None:
        # Dot-directories like .pi/ are active and must be migrated.
        self.write(".pi/README.md", "# Pi\n")
        self.write(".pi/README.meta.md", "[Pi](README.md)\n")
        # Excluded path and excluded bare name.
        self.write("plans/Finished/old.md", "# Old\n")
        self.write("plans/Finished/old.meta.md", "[Old](old.md)\n")
        self.write("plans/Active/cur.md", "# Cur\n")
        self.write("plans/Active/cur.meta.md", "[Cur](cur.md)\n")
        self.write("sub/archive/kept.md", "# Kept\n")
        self.write("sub/archive/kept.meta.md", "[Kept](kept.md)\n")
        # Nested Git repository (directory .git) and submodule-style (.git file).
        nested = self.repo / "nested_repo"
        nested.mkdir()
        self.init_repo(nested)
        self.write("doc.md", "# Nested\n", repo=nested)
        self.write("doc.meta.md", "[Nested](doc.md)\n", repo=nested)
        self.commit(repo=nested)

        submodule = self.repo / "sub_repo"
        submodule.mkdir()
        (submodule / ".git").write_text("gitdir: ../.git/modules/sub_repo\n", encoding="utf-8")
        self.write("sub_repo/s.md", "# Sub\n")
        self.write("sub_repo/s.meta.md", "[Sub](s.md)\n")

        self.write(".gitignore", "nested_repo/\nsub_repo/\n")
        self.commit()

        result = self.run_cli(
            "--exclude", "plans/Finished",
            "--exclude", "archive",
            str(self.repo),
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        self.assertTrue((self.repo / ".pi/.ai-doc-meta/README.meta.md").is_file())
        self.assertTrue((self.repo / "plans/Active/.ai-doc-meta/cur.meta.md").is_file())
        # Excluded directories untouched.
        self.assertTrue((self.repo / "plans/Finished/old.meta.md").is_file())
        self.assertFalse((self.repo / "plans/Finished/.ai-doc-meta").exists())
        self.assertTrue((self.repo / "sub/archive/kept.meta.md").is_file())
        # Nested repos untouched and reported.
        self.assertTrue((self.repo / "nested_repo/doc.meta.md").is_file())
        self.assertTrue((self.repo / "sub_repo/s.meta.md").is_file())
        self.assertIn("Skipped nested git repositories (2):", result.stdout)
        self.assertIn("nested_repo", result.stdout)
        self.assertIn("sub_repo", result.stdout)

    def test_dry_run_makes_no_filesystem_or_git_changes(self) -> None:
        self.write("doc.md", "# Doc\n")
        self.write("doc.meta.md", "[Doc](doc.md)\n")
        self.write("dir/.meta/x.md", "# X\n")
        self.write("ref.md", "---\nedit-only-context: doc.meta.md\n---\n")
        (self.repo / "link.meta.md").symlink_to("doc.meta.md")
        self.commit()

        index_before = (self.repo / ".git/index").read_bytes()
        result = self.run_cli("--dry-run", str(self.repo))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Mode: dry-run (no files modified)", result.stdout)
        self.assertIn("dir/.meta -> dir/.ai-doc-meta", result.stdout)
        self.assertIn("doc.meta.md -> .ai-doc-meta/doc.meta.md", result.stdout)
        self.assertIn("ref.md (1 edit-only-context)", result.stdout)
        self.assertIn("Skipped symlinks (1):", result.stdout)
        self.assertIn("link.meta.md", result.stdout)

        # Nothing on disk or in Git index changed.
        self.assertTrue((self.repo / "doc.meta.md").is_file())
        self.assertFalse((self.repo / ".ai-doc-meta").exists())
        self.assertTrue((self.repo / "dir/.meta/x.md").is_dir() or (self.repo / "dir/.meta/x.md").is_file())
        self.assertEqual(self.read("doc.meta.md"), "[Doc](doc.md)\n")
        self.assertEqual(
            self.read("ref.md"), "---\nedit-only-context: doc.meta.md\n---\n"
        )
        self.assertEqual(index_before, (self.repo / ".git/index").read_bytes())

    def test_symlinks_are_skipped_and_reported(self) -> None:
        self.write("real/doc.md", "# Doc\n")
        self.write("real/doc.meta.md", "[Doc](doc.md)\n")
        (self.repo / "alias").mkdir()
        (self.repo / "alias/doc.meta.md").symlink_to("../real/doc.meta.md")
        (self.repo / "alias/.meta").symlink_to("../real")
        # Symlinked directory outside should never be traversed.
        outside = self.root / "outside"
        outside.mkdir()
        self.write("ext.md", "# Ext\n", repo=outside)
        self.write("ext.meta.md", "[Ext](ext.md)\n", repo=outside)
        (self.repo / "linked_dir").symlink_to(outside)
        self.commit()

        report = migrate(self.repo)
        self.assertEqual(len(report.moved_metas), 1)
        self.assertEqual(
            report.skipped_symlinks,
            (
                self.repo / "alias/.meta",
                self.repo / "alias/doc.meta.md",
            ),
        )
        self.assertTrue((self.repo / "alias/doc.meta.md").is_symlink())
        self.assertTrue((self.repo / "alias/.meta").is_symlink())
        self.assertTrue((outside / "ext.meta.md").is_file())
        self.assertFalse((outside / ".ai-doc-meta").exists())

    def test_idempotency_on_already_migrated_repo(self) -> None:
        self.write("doc.md", "# Doc\n")
        self.write("doc.meta.md", "[Doc](doc.md)\n")
        self.write("sub/.meta/eval/Eval.md", "# Eval\n")
        self.write("sub/.meta/eval/Eval.meta.md", "[Eval](Eval.md)\n")
        self.commit()

        first = migrate(self.repo)
        self.assertEqual(len(first.renamed_dirs), 1)
        self.assertEqual(len(first.moved_metas), 2)

        second = self.run_cli(str(self.repo))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("Nothing to migrate.", second.stdout)
        self.assertIn(
            "Summary: 0 dirs renamed, 0 metas moved, 0 files updated, 0 symlinks skipped",
            second.stdout,
        )
        self.assertFalse((self.repo / ".ai-doc-meta/.ai-doc-meta").exists())
        self.assertFalse(
            (self.repo / "sub/.ai-doc-meta/eval/.ai-doc-meta/.ai-doc-meta").exists()
        )

    def test_subtree_migration_and_literal_pathspecs(self) -> None:
        self.write("a/Doc[1].md", "# One\n")
        self.write("a/Doc[1].meta.md", "[One](Doc[1].md)\n")
        self.write("b/other.md", "# Other\n")
        self.write("b/other.meta.md", "[Other](other.md)\n")
        self.commit()

        report = migrate(self.repo / "a")
        self.assertEqual(report.repo_root, self.repo)
        self.assertEqual(len(report.moved_metas), 1)
        self.assertTrue((self.repo / "a/.ai-doc-meta/Doc[1].meta.md").is_file())
        self.assertTrue((self.repo / "b/other.meta.md").is_file())

    def test_destination_conflict_fails_before_any_mutation(self) -> None:
        self.write("a.md", "# A\n")
        self.write("a.meta.md", "[A](a.md)\n")
        self.write("conflict.md", "# Conflict\n")
        self.write("conflict.meta.md", "[Conflict](conflict.md)\n")
        self.write(".ai-doc-meta/conflict.meta.md", "[Conflict](../conflict.md)\n")
        self.commit()

        index_before = (self.repo / ".git/index").read_bytes()
        with self.assertRaises(MigrationError):
            migrate(self.repo)

        # Neither a.meta.md nor conflict.meta.md should have been moved.
        self.assertTrue((self.repo / "a.meta.md").is_file())
        self.assertFalse((self.repo / ".ai-doc-meta/a.meta.md").exists())
        self.assertEqual(index_before, (self.repo / ".git/index").read_bytes())

    def test_file_blocking_meta_dir_fails_cleanly(self) -> None:
        self.write("doc.md", "# Doc\n")
        self.write("doc.meta.md", "[Doc](doc.md)\n")
        self.write(".ai-doc-meta", "not a directory\n")
        self.commit()

        result = self.run_cli(str(self.repo))
        self.assertEqual(result.returncode, 1)
        self.assertIn("error:", result.stderr)
        self.assertTrue((self.repo / "doc.meta.md").is_file())

    def test_missing_root_returns_error(self) -> None:
        result = self.run_cli(str(self.repo / "does-not-exist"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("error:", result.stderr)


if __name__ == "__main__":
    unittest.main()
