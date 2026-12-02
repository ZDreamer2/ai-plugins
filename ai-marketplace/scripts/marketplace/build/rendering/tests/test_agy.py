"""Test Antigravity (AGY) metadata, skill frontmatter and construct scanning."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from marketplace.build import AgyConstructReport
from marketplace.build.rendering import (
    AgyConstruct, agy_plugin_metadata, render_file, render_file_result,
)
from marketplace.source import discover_source


class AgyTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.write("group/folder/ai-plugin.yml", (
            "name: manifest-name\nversion: 2.3.4\ndescription: Plugin\n"
            "author: {name: Authored, email: a@example.com, url: 'https://example.com', extra: ignored}\n"
            "hooks: [ignored]\n"
        ))
        self.path = "group/folder/skills/run/SKILL.md"
        self.write(self.path, "body")
        self.source = discover_source(self.root)

    def write(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8", "surrogateescape"))

    def test_metadata_schema_and_author_filtering(self) -> None:
        before = deepcopy(self.source)
        metadata = agy_plugin_metadata(self.source.plugins[0])
        self.assertEqual(metadata, {
            "$schema": "https://antigravity.google/schemas/v1/plugin.json",
            "name": "manifest-name",
            "version": "2.3.4",
            "description": "Plugin",
            "author": {
                "name": "Authored",
                "email": "a@example.com",
                "url": "https://example.com",
            },
        })
        metadata["author"]["name"] = "mutated"
        self.assertEqual(self.source, before)

        plugin = self.source.plugins[0]
        string_author = agy_plugin_metadata(replace(plugin, manifest={
            **plugin.manifest, "author": "Team Name",
        }))
        self.assertEqual(string_author["author"], "Team Name")

        no_author = agy_plugin_metadata(replace(plugin, manifest={
            **plugin.manifest, "author": {"extra": "only"},
        }))
        self.assertNotIn("author", no_author)

        with self.assertRaisesRegex(ValueError, "Antigravity requires it"):
            agy_plugin_metadata(replace(plugin, manifest={
                **plugin.manifest, "description": "",
            }))

    def test_skill_frontmatter_reduction_and_construct_findings(self) -> None:
        content = (
            "---\nname: run\ndescription: Deep work\n"
            "argument-hint: <target>\ndisable-model-invocation: true\n"
            "user-invocable: true\nlicense: MIT\ncompatibility: python3\n"
            "model: sonnet\n---\n"
            "Use ${AGENT_QUESTION_TOOL}, ${AGENT_SUBAGENT_TOOL}, "
            "${AGENT_SUBAGENT_FOLLOWUP_TOOL}, ${AGENT_SKILL(manifest-name:run)}.\n"
            "Legacy AskUserQuestion and $ARGUMENTS and /manifest-name:run.\n"
        )
        result = render_file_result(content, self.path, "agy", self.source)
        expected = (
            "---\n"
            "name: run\n"
            "description: 'Deep work. Usage: /run <target>.'\n"
            "disable-model-invocation: true\n"
            "license: MIT\n"
            "compatibility: python3\n"
            "---\n"
            "Use ask_question, invoke_subagent, send_message, /run.\n"
            "Legacy AskUserQuestion and $ARGUMENTS and /manifest-name:run.\n"
        )
        self.assertEqual(result.content, expected)
        self.assertEqual(render_file(content, self.path, "agy", self.source), expected)
        self.assertEqual(result.extra_files, {})
        self.assertEqual([(f.category, f.text) for f in result.findings], [
            (AgyConstruct.SKILL_FRONTMATTER, "model: sonnet"),
            (AgyConstruct.HOST_VARIABLE, "$ARGUMENTS"),
            (AgyConstruct.HOST_TOOL, "AskUserQuestion"),
            (AgyConstruct.SKILL_INVOCATION, "/manifest-name:run"),
        ])

        report = AgyConstructReport()
        report.add(self.path, "group/folder", result.findings)
        rendered = report.render()
        self.assertIn("# Unresolved host constructs in the Antigravity tree", rendered)
        self.assertIn("## group/folder — 4 unresolved construct(s) in 1 file(s)", rendered)

    def test_report_only_on_invalid_frontmatter(self) -> None:
        for text, expected in (
            ("Body only", "no frontmatter: Antigravity will not load this skill"),
            ("---\nname: [bad\n---\nBody", "frontmatter is not valid YAML: Antigravity will not load this skill"),
            ("---\nname: run\n---\nBody", "no description: Antigravity has nothing to route this skill on"),
        ):
            with self.subTest(text=text):
                result = render_file_result(text, self.path, "agy", self.source)
                self.assertEqual(result.content, text)
                self.assertEqual([(f.category, f.line, f.text) for f in result.findings], [
                    (AgyConstruct.SKILL_FRONTMATTER, 1, expected),
                ])


if __name__ == "__main__":
    unittest.main()
