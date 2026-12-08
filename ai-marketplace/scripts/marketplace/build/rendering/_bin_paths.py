"""Build-time guidance for bundled plugin `bin/` commands on hosts without PATH injection."""

from collections.abc import Iterable


def format_bin_command_patterns(commands: Iterable[str]) -> tuple[str, ...]:
    """Summarize bundled executable names as sorted `<prefix>-*` patterns (or literal names)."""
    patterns: set[str] = set()
    for command in commands:
        if "-" in command:
            prefix, _ = command.split("-", 1)
            patterns.add(f"{prefix}-*" if prefix else command)
        else:
            patterns.add(command)
    return tuple(sorted(patterns))


def prepend_bin_guidance(body: str, bin_commands: Iterable[str]) -> str:
    """Prepend host-neutral `../../bin/` resolution guidance when a plugin ships executables."""
    patterns = format_bin_command_patterns(bin_commands)
    if not patterns:
        return body
    rendered_patterns = ", ".join(f"`{pattern}`" for pattern in patterns)
    note = (
        f"For bare CLI commands ({rendered_patterns}) in this skill or its linked docs, "
        "resolve `../../bin/<command>` from this `SKILL.md`'s directory and run the "
        "quoted absolute path without changing directories."
    )
    rest = body.lstrip("\n")
    return f"{note}\n\n{rest}" if rest else f"{note}\n"
