"""Adapt Antigravity (AGY) skills and metadata from explicit source facts, without writes."""

from copy import deepcopy
import re
from typing import Any

from marketplace import dump_yaml, parse_yaml
from marketplace.source import SourcePlugin

from ._bin_paths import prepend_bin_guidance
from ._constructs import AgyConstruct, AgyConstructFinding
from ._result import FileRendering

_PHP_TRIM = " \t\n\r\0\v"
_PLUGIN_SCHEMA = "https://antigravity.google/schemas/v1/plugin.json"
_AUTHOR_KEYS = ("name", "email", "url")
_SUPPORTED_SKILL_KEYS = ("disable-model-invocation", "license", "compatibility")


def agy_plugin_metadata(plugin: SourcePlugin) -> dict[str, Any]:
    description = plugin.manifest.get("description")
    if not isinstance(description, str) or description == "":
        raise ValueError(
            f"Plugin '{plugin.root}' must define a description in "
            "ai-plugin.yml: Antigravity requires it."
        )
    result: dict[str, Any] = {
        "$schema": _PLUGIN_SCHEMA,
        "name": deepcopy(plugin.manifest["name"]),
        "version": deepcopy(plugin.manifest["version"]),
        "description": deepcopy(description),
    }
    author = plugin.manifest.get("author")
    if isinstance(author, str) and author != "":
        result["author"] = author
    elif isinstance(author, dict):
        filtered = {
            key: author[key]
            for key in _AUTHOR_KEYS
            if isinstance(author.get(key), str) and author[key] != ""
        }
        if filtered:
            result["author"] = filtered
    return result


def _finding(line: int, text: str) -> AgyConstructFinding:
    return AgyConstructFinding(AgyConstruct.SKILL_FRONTMATTER, line, text)


def _report_only(content: str, reason: str) -> FileRendering:
    return FileRendering(content, findings=[_finding(1, reason)])


def _key_source(lines: list[str], key: str) -> tuple[int, str]:
    pattern = re.compile(r"^" + re.escape(key) + r"\s*:", re.ASCII)
    for index, line in enumerate(lines):
        if pattern.search(line):
            return index + 2, line.strip(_PHP_TRIM)
    return 1, key


def render_agy_skill(
    content: str, path_in_plugin: str,
    *, bin_commands: tuple[str, ...] = (),
) -> FileRendering:
    if not content.startswith("---\n"):
        return _report_only(content, "no frontmatter: Antigravity will not load this skill")
    close = content.find("\n---\n", 3)
    if close < 0:
        return _report_only(content, "no frontmatter: Antigravity will not load this skill")
    frontmatter, body = content[4:close + 1], content[close + 5:]
    try:
        parsed = parse_yaml(frontmatter)
    except ValueError:
        return _report_only(
            content, "frontmatter is not valid YAML: Antigravity will not load this skill",
        )
    data = parsed if isinstance(parsed, dict) else {}
    description = data.get("description")
    if not isinstance(description, str) or description == "":
        return _report_only(
            content, "no description: Antigravity has nothing to route this skill on",
        )

    lines = frontmatter.split("\n")
    kept: dict[str, Any] = {}
    if data.get("name") is not None:
        kept["name"] = data["name"]
    hint = data.get("argument-hint")
    if hint is not None:
        if not isinstance(hint, str) or hint == "":
            hint = _key_source(lines, "argument-hint")[1][
                len("argument-hint") + 1:
            ].strip(_PHP_TRIM)
        if hint != "":
            if not re.search(r"[.!?]$", description):
                description += "."
            skill = (
                data["name"]
                if isinstance(data.get("name"), str) and data["name"] != ""
                else path_in_plugin.split("/")[1]
            )
            description += f" Usage: /{skill} {hint}."
    kept["description"] = description
    for key in _SUPPORTED_SKILL_KEYS:
        if key in data and data[key] is not None:
            kept[key] = data[key]

    result = FileRendering("")
    handled = {"name", "description", "argument-hint", *_SUPPORTED_SKILL_KEYS}
    for key, value in data.items():
        if key in handled:
            continue
        if key == "user-invocable" and value is True:
            continue
        if value is None and key != "user-invocable":
            continue
        line, text = _key_source(lines, str(key))
        result.findings.append(_finding(line, text))
    result.content = (
        "---\n" + dump_yaml(kept, inline=4, indent=2) + "---\n"
        + prepend_bin_guidance(body, bin_commands)
    )
    return result
