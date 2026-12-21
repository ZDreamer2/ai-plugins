"""Discover logical source facts without resolving Git identity."""

from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import posixpath
from typing import Any, Iterable

from ._folders import BUILD_CONFIG, _is_authoring_directory, is_authoring_path, resolve_resources
from ._manifest import read_manifest


@dataclass(frozen=True)
class SourcePlugin:
    """A logical plugin root and its original source data and entry points."""

    root: str
    directory: Path
    manifest: dict[str, Any]
    skills: tuple[str, ...]
    extensions: tuple[str, ...]
    bin_commands: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceInventory:
    """Canonical marketplace location with plugins in manifest-path order."""

    directory: Path
    plugins: tuple[SourcePlugin, ...]


_VCS_DIRS = {
    ".svn", "_svn", "CVS", "_darcs", ".arch-params", ".monotone", ".bzr",
    ".git", ".hg",
}


def discover_source(
    source_dir: str | Path, excluded_dirs: Iterable[str | Path] = (),
) -> SourceInventory:
    """Discover manifests with exclusions resolved relative to source_dir.

    Callers choose output exclusions. Discovery skips hidden, VCS and authoring
    directories and directory symlinks, but permits a source-root manifest.
    Exclusions also omit skill and extension entry points under those paths.
    """
    directory = Path(source_dir).resolve(strict=True)
    if not directory.is_dir():
        raise ValueError(
            f"Source marketplace '{directory}' must be a directory."
        )
    exclusions = {
        (path if path.is_absolute() else directory / path).resolve()
        for path in map(Path, excluded_dirs)
    }
    entry_exclusions = {
        path for path in exclusions if path not in directory.parents
    }

    manifest_exclusions = {
        path for path in exclusions if path == directory or directory in path.parents
    }

    def excluded_entry(path: Path, targets: set[Path] = entry_exclusions) -> bool:
        origin = path.resolve()
        return is_authoring_path(directory, path, origin) or any(
            origin == excluded or excluded in origin.parents for excluded in targets
        )

    manifests: list[Path] = []
    restricted: set[Path] = set()

    def walk_error(error: OSError) -> None:
        raise error

    for current, dirs, files in os.walk(
        directory, followlinks=False, onerror=walk_error,
    ):
        current_path = Path(current)
        if current_path in exclusions:
            dirs[:] = []
            continue
        dirs[:] = [
            name for name in dirs
            if not name.startswith(".") and name not in _VCS_DIRS
            and not _is_authoring_directory(name)
            and not (current_path / name).is_symlink()
            and (current_path / name) not in exclusions
        ]
        # A parent can select a deep path without a marker at every level.
        if BUILD_CONFIG in files or current_path.parent in restricted:
            _, allowed = resolve_resources(directory, current_path.relative_to(directory))
            if allowed is not None:
                restricted.add(current_path)
                dirs[:] = [name for name in dirs if name in allowed]
        manifest = current_path / "ai-plugin.yml"
        if ("ai-plugin.yml" in files and manifest.is_file()
                and not excluded_entry(manifest, manifest_exclusions)):
            manifests.append(manifest)

    plugins = []
    for manifest in sorted(manifests):
        plugin_dir = manifest.parent
        root = plugin_dir.relative_to(directory)

        def entries(group: str, names: tuple[str, ...]) -> Iterable[str]:
            parent, allowed = resolve_resources(directory, root / group)
            if not parent.is_dir() or excluded_entry(parent):
                return
            for child in parent.iterdir():
                if allowed is not None and child.name not in allowed:
                    continue
                if child.name.startswith(".") or not child.is_dir() or excluded_entry(child):
                    continue
                logical = root / group / child.name
                folder, resources = resolve_resources(directory, logical)
                for name in names:
                    if resources is not None and name not in resources:
                        continue
                    path = folder / name
                    if path.is_file() and not excluded_entry(path):
                        yield f"{group}/{child.name}/{name}"

        skills = tuple(sorted(
            path.rpartition("/")[0] for path in entries("skills", ("SKILL.md",))
        ))
        extensions = tuple(sorted(entries("extensions", ("index.js", "index.mjs", "index.ts"))))
        bin_dir, commands = resolve_resources(directory, root / "bin")
        bin_commands = tuple(sorted(
            path.name
            for path in (
                bin_dir.iterdir()
                if bin_dir.is_dir() and not excluded_entry(bin_dir)
                else ()
            )
            if (commands is None or path.name in commands)
            and not path.name.startswith(".") and path.is_file()
            and os.access(path, os.X_OK) and not excluded_entry(path)
        ))
        plugins.append(SourcePlugin(
            root=root.as_posix(),
            directory=plugin_dir,
            manifest=read_manifest(manifest),
            skills=skills,
            extensions=extensions,
            bin_commands=bin_commands,
        ))
    return SourceInventory(directory, tuple(plugins))


def plugin_name(plugin: SourcePlugin) -> Any:
    """Manifest identity with the missing/null directory fallback applied."""
    name = plugin.manifest.get("name")
    return plugin.directory.name if name is None else name


def plugin_root_of(
    inventory: SourceInventory, logical_path: str,
) -> str | None:
    """Find the nearest manifest ancestor using the consuming logical path.

    A plugin's materialized @common belongs to that plugin, even when its
    source points to marketplace-root shared content. Do not resolve symlinks.
    """
    path = posixpath.normpath(logical_path)
    if path.startswith("/") or path == ".." or path.startswith("../"):
        return None
    parent = PurePosixPath(path)
    while True:
        root = parent.as_posix()
        if (inventory.directory / root / "ai-plugin.yml").is_file():
            return root
        if parent == parent.parent:
            return None
        parent = parent.parent


def source_skill_name(plugin: SourcePlugin, path_in_plugin: str) -> str:
    path = PurePosixPath(path_in_plugin)
    if path.name != "SKILL.md" or path.parent.as_posix() not in plugin.skills:
        raise ValueError(
            f"'{path_in_plugin}' is not an inventoried skill "
            f"of '{plugin.root}'."
        )
    return path.parent.name


def pi_skill_name(plugin: SourcePlugin, path_in_plugin: str) -> str:
    name = plugin_name(plugin)
    skill = source_skill_name(plugin, path_in_plugin)
    return name if name == skill else f"{name}-{skill}"


def pi_skill_for_invocation(
    inventory: SourceInventory, invocation: str,
) -> str | None:
    plugin_identity, skill = (
        invocation.split(":", 1) if ":" in invocation
        else (invocation, invocation)
    )
    for plugin in inventory.plugins:
        if (
            plugin_name(plugin) == plugin_identity
            and f"skills/{skill}" in plugin.skills
        ):
            return pi_skill_name(plugin, f"skills/{skill}/SKILL.md")
    return None


def _scanner_skill_names(
    inventory: SourceInventory, resolved: bool,
) -> tuple[str, ...]:
    names: dict[str, None] = {}
    for plugin in inventory.plugins:
        namespace = plugin_name(plugin) if resolved else plugin.directory.name
        for skill_dir in plugin.skills:
            skill = PurePosixPath(skill_dir).name
            names[skill] = None
            names[f"{namespace}:{skill}"] = None
    return tuple(names)


def codex_skill_names(inventory: SourceInventory) -> tuple[str, ...]:
    return _scanner_skill_names(inventory, resolved=False)


def pi_source_skill_names(inventory: SourceInventory) -> tuple[str, ...]:
    return tuple(dict.fromkeys(
        _scanner_skill_names(inventory, resolved=False)
        + _scanner_skill_names(inventory, resolved=True)
    ))
