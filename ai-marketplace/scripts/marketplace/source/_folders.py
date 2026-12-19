"""Resolve consuming directories and their Markdown build variables."""

from pathlib import Path
from typing import Any

from marketplace import parse_yaml


BUILD_CONFIG = ".marketplace-build.yml"


def _is_authoring_directory(name: str) -> bool:
    return name == ".ai-doc-meta" or name.endswith(".eval")


def is_authoring_path(source: Path, path: Path, resolved: Path) -> bool:
    """Exclude authoring files by both logical path and resolved origin."""
    def excluded(candidate: Path) -> bool:
        if not candidate.is_relative_to(source):
            return False
        if candidate.name == BUILD_CONFIG:
            return True
        parts = candidate.relative_to(source).parts
        if any(_is_authoring_directory(part) for part in parts[:-1]):
            return True
        return _is_authoring_directory(candidate.name) and candidate.is_dir()

    return excluded(path) or (path != resolved and excluded(resolved))


def _config(source: Path, path: Path) -> dict[str, Any]:
    try:
        if not path.resolve(strict=True).is_relative_to(source):
            raise ValueError("Config resolves outside the marketplace source.")
        data = parse_yaml(path.read_text(encoding="utf-8"))
    except (OSError, RuntimeError, ValueError) as error:
        raise ValueError(f"Invalid '{path}': {error}") from error
    if not isinstance(data, dict) or not data or data.keys() - {"vars", "source"}:
        raise ValueError(f"'{path}' must be a non-empty mapping of vars or source.")
    variables = data.get("vars", {})
    if not isinstance(variables, dict) or any(
        not isinstance(key, str) or not key.isidentifier() or key == "build"
        for key in variables
    ):
        raise ValueError(f"'{path}': vars must map identifiers other than 'build' to values.")
    return data


def _mount_target(source: Path, marker: Path, target: object) -> Path:
    if (not isinstance(target, str) or not target.strip()
            or "\\" in target or Path(target).is_absolute()):
        raise ValueError(f"'{marker}': expected a relative POSIX source path.")
    if any(child != marker for child in marker.parent.iterdir()):
        raise ValueError(f"'{marker}' must be the only entry in its directory.")
    candidate = marker.parent / target
    try:
        origin = candidate.resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as error:
        raise ValueError(f"'{marker}': invalid source {target!r}: {error}") from error
    if (not origin.is_relative_to(source) or not origin.is_dir()
            or is_authoring_path(source, candidate, origin)):
        raise ValueError(f"'{marker}': invalid source directory {target!r}.")
    return origin


def resolve_folder(
    source: Path, relative: str | Path, *, inputs: set[Path] | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Follow logical components, recording build-only inputs for overlap checks."""
    source = source.resolve()
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Expected a marketplace-relative directory: '{relative}'.")
    folder = source
    variables: dict[str, Any] = {}
    ancestors: list[Path] = []
    for component in (".", *relative.parts):
        folder /= component
        defaults = False
        while True:
            ancestors.append(folder)
            marker = folder / BUILD_CONFIG
            if not marker.exists() and not marker.is_symlink():
                break
            if inputs is not None:
                inputs.add(marker)
            data = _config(source, marker)
            local = data.get("vars", {})
            # At a mount boundary the consumer wins. Descending another
            # logical component resumes normal, deeper-wins inheritance.
            variables = local | variables if defaults else variables | local
            if "source" not in data:
                break
            folder = _mount_target(source, marker, data["source"])
            if any(folder == parent.resolve() for parent in ancestors):
                raise ValueError(f"Source mount cycle at '{marker}'.")
            if inputs is not None:
                inputs.add(folder)
            defaults = True
    return folder, variables
