"""Test automatic bundled `bin/` command-path guidance across hosts."""

from pathlib import Path
import tempfile
import unittest

from marketplace.build.rendering import render_file_result
from marketplace.build.rendering._bin_paths import (
    format_bin_command_patterns, prepend_bin_guidance,
)
from marketplace.source import discover_source


class BinPathsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, path: str, text: str, *, executable: bool = False) -> Path:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8", "surrogateescape"))
        if executable:
            target.chmod(0o755)
        return target

    def test_pattern_formatting_collapses_hyphenated_commands_to_prefix_globs(self) -> None:
        self.assertEqual(format_bin_command_patterns(()), ())
        self.assertEqual(
            format_bin_command_patterns(("bico-ai-feedback-submit",)),
            ("bico-*",),
        )
        self.assertEqual(
            format_bin_command_patterns((
                "forge-workspace-commit",
                "forge-driver-start",
                "bico-ai-feedback-submit",
                "forge-driver-start",
            )),
            ("bico-*", "forge-*"),
        )
        self.assertEqual(
            format_bin_command_patterns(("beta", "alpha", "bico-a", "bico-b")),
            ("alpha", "beta", "bico-*"),
        )

    def test_prepend_bin_guidance_whitespace_handling(self) -> None:
        self.assertEqual(prepend_bin_guidance("\n## Goal\n", ()), "\n## Goal\n")
        rendered = prepend_bin_guidance("\n\n## Goal\n", ("forge-a", "forge-b"))
        self.assertEqual(
            rendered,
            "For bare CLI commands (`forge-*`) in this skill or its linked docs, "
            "resolve `../../bin/<command>` from this `SKILL.md`'s directory and run the "
            "quoted absolute path without changing directories.\n\n## Goal\n",
        )
        empty_body = prepend_bin_guidance("\n", ("tool",))
        self.assertTrue(empty_body.endswith(".\n"))
        self.assertNotIn("\n\n", empty_body)

    def test_host_injection_applies_only_to_codex_and_agy_skills_with_bin(self) -> None:
        self.write("with-bin/ai-plugin.yml", "name: forge\nversion: 1.0.0\ndescription: Forge\n")
        self.write("with-bin/bin/forge-commit", "#!/bin/sh\n", executable=True)
        self.write("with-bin/bin/forge-push", "#!/bin/sh\n", executable=True)
        shared = self.write("@common/bin/bico-feedback", "#!/bin/sh\n", executable=True)
        (self.root / "with-bin/bin/bico-feedback").symlink_to(shared)
        skill_text = "---\nname: forge\ndescription: Run forge\n---\n\n## Goal\nRun `forge-commit`.\n"
        workflow_text = "# Commit\nRun `forge-commit`.\n"
        self.write("with-bin/skills/forge/SKILL.md", skill_text)
        self.write("with-bin/workflows/commit.md", workflow_text)

        self.write("no-bin/ai-plugin.yml", "name: plain\nversion: 1.0.0\ndescription: Plain\n")
        plain_skill = "---\nname: plain\ndescription: Plain skill\n---\n\n## Goal\nJust text.\n"
        self.write("no-bin/skills/plain/SKILL.md", plain_skill)

        source = discover_source(self.root)

        for host in ("codex", "agy"):
            with self.subTest(host=host):
                result = render_file_result(
                    skill_text, "with-bin/skills/forge/SKILL.md", host, source,
                )
                self.assertEqual(result.findings, [])
                self.assertIn(
                    "For bare CLI commands (`bico-*`, `forge-*`) in this skill or its linked docs, "
                    "resolve `../../bin/<command>` from this `SKILL.md`'s directory and run the "
                    "quoted absolute path without changing directories.",
                    result.content,
                )
                self.assertTrue(result.content.endswith("\n\n## Goal\nRun `forge-commit`.\n"))

                workflow = render_file_result(
                    workflow_text, "with-bin/workflows/commit.md", host, source,
                )
                self.assertEqual(workflow.content, workflow_text)

                plain = render_file_result(
                    plain_skill, "no-bin/skills/plain/SKILL.md", host, source,
                )
                self.assertNotIn("../../bin/", plain.content)

        for host in ("claude", "pi"):
            with self.subTest(host=host):
                result = render_file_result(
                    skill_text, "with-bin/skills/forge/SKILL.md", host, source,
                )
                self.assertNotIn("../../bin/", result.content)


if __name__ == "__main__":
    unittest.main()
