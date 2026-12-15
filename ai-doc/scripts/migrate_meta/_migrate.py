"""Plan and execute migration from .meta/ and sibling *.meta.md to .ai-doc-meta/."""

import argparse
from collections.abc import Iterable
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess
import sys

from ._markdown import rewrite_markdown_document


OLD_META_DIR = ".meta"
NEW_META_DIR = ".ai-doc-meta"
META_SUFFIX = ".meta.md"
DEFAULT_EXCLUDES: tuple[str, ...] = (
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "vendor",
    "__pycache__",
)


class MigrationError(RuntimeError):
    """Raised when migration cannot proceed safely (conflicts or I/O/Git failure)."""


@dataclass(frozen=True)
class PathMove:
    """A planned or executed directory rename or meta file relocation."""

    source: Path
    destination: Path
    via_git: bool


@dataclass(frozen=True)
class FileUpdate:
    """A Markdown file whose links and/or edit-only-context frontmatter change."""

    old_path: Path
    new_path: Path
    link_updates: int
    frontmatter_updates: int


@dataclass(frozen=True)
class MigrationReport:
    """Complete summary of a planned (dry-run) or executed migration."""

    root: Path
    repo_root: Path | None
    dry_run: bool
    renamed_dirs: tuple[PathMove, ...]
    moved_metas: tuple[PathMove, ...]
    updated_files: tuple[FileUpdate, ...]
    skipped_symlinks: tuple[Path, ...]
    skipped_nested_repos: tuple[Path, ...]


@dataclass
class _PlannedMigration:
    report: MigrationReport
    rewritten_contents: dict[Path, str]
    dir_renames_deepest_first: list[tuple[Path, Path, bool]]
    meta_relocations: list[tuple[Path, Path, bool]]
    meta_direct_targets: dict[Path, Path]
    tracked_files: set[str]


def find_repo_root(start: Path) -> Path | None:
    """Return the nearest Git repository root containing start, if any."""
    for directory in [start, *start.parents]:
        if (directory / ".git").exists():
            return directory
    return None


def _run_git(
    repo_root: Path, args: list[str], ok_codes: tuple[int, ...] = (0,)
) -> str:
    result = subprocess.run(
        ["git", "--no-pager", "--literal-pathspecs", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if result.returncode not in ok_codes:
        detail = result.stderr.strip() or f"git {' '.join(args)} failed"
        raise MigrationError(detail)
    return result.stdout


def _load_tracked_files(repo_root: Path, root: Path) -> set[str]:
    if root == repo_root:
        output = _run_git(repo_root, ["ls-files", "-z"])
    else:
        rel_root = root.relative_to(repo_root).as_posix()
        output = _run_git(repo_root, ["ls-files", "-z", "--", rel_root])
    if not output:
        return set()
    return {entry for entry in output.split("\0") if entry}


def _parse_excludes(
    root: Path, excludes: Iterable[str]
) -> tuple[set[str], set[Path]]:
    exclude_names = set(DEFAULT_EXCLUDES)
    exclude_paths: set[Path] = set()
    for raw in excludes:
        cleaned = raw.rstrip("/\\")
        if not cleaned:
            continue
        candidate = Path(cleaned)
        if candidate.is_absolute():
            exclude_paths.add(Path(os.path.normpath(candidate)))
        elif "/" in cleaned or (os.sep != "/" and os.sep in cleaned):
            exclude_paths.add(Path(os.path.normpath(root / cleaned)))
        else:
            exclude_names.add(cleaned)
    return exclude_names, exclude_paths


def _is_sibling_meta(path: Path) -> bool:
    name = path.name
    return (
        name.endswith(META_SUFFIX)
        and len(name) > len(META_SUFFIX)
        and path.parent.name != NEW_META_DIR
    )


def _remap_renamed_dirs(path: Path, renamed_dirs: set[Path]) -> Path:
    """Replace any ancestor (or self) in renamed_dirs from .meta to .ai-doc-meta."""
    if not renamed_dirs:
        return path
    parts = list(path.parts)
    # Build prefixes from root down and match against original paths in renamed_dirs.
    prefix = Path(parts[0])
    new_parts = [parts[0]]
    for part in parts[1:]:
        prefix = prefix / part
        if prefix in renamed_dirs:
            new_parts.append(NEW_META_DIR)
        else:
            new_parts.append(part)
    return Path(*new_parts)


def _dir_has_tracked(
    repo_root: Path | None, directory: Path, tracked_files: set[str]
) -> bool:
    if repo_root is None or not tracked_files:
        return False
    prefix = directory.relative_to(repo_root).as_posix() + "/"
    return any(entry.startswith(prefix) for entry in tracked_files)


def _file_is_tracked(
    repo_root: Path | None, path: Path, tracked_files: set[str]
) -> bool:
    if repo_root is None or not tracked_files:
        return False
    return path.relative_to(repo_root).as_posix() in tracked_files


def _plan_migration(
    root: Path, excludes: Iterable[str], dry_run: bool
) -> _PlannedMigration:
    if not root.exists():
        raise MigrationError(f"path does not exist: {root}")
    if not root.is_dir():
        raise MigrationError(f"not a directory: {root}")

    repo_root = find_repo_root(root)
    tracked_files = (
        _load_tracked_files(repo_root, root) if repo_root is not None else set()
    )
    exclude_names, exclude_paths = _parse_excludes(root, excludes)

    renamed_dirs: list[Path] = []
    sibling_metas: list[Path] = []
    markdown_files: list[Path] = []
    skipped_symlinks: list[Path] = []
    skipped_nested_repos: list[Path] = []

    def on_walk_error(error: OSError) -> None:
        raise MigrationError(f"cannot read directory {error.filename}: {error.strerror}")

    for dirpath, dirnames, filenames in os.walk(
        root, topdown=True, followlinks=False, onerror=on_walk_error
    ):
        current = Path(dirpath)
        dirnames.sort()
        kept_dirs: list[str] = []
        for name in dirnames:
            if name in exclude_names:
                continue
            subdir = current / name
            if subdir in exclude_paths:
                continue
            if subdir.is_symlink():
                if name == OLD_META_DIR:
                    skipped_symlinks.append(subdir)
                continue
            if (subdir / ".git").exists():
                skipped_nested_repos.append(subdir)
                continue
            kept_dirs.append(name)
        dirnames[:] = kept_dirs

        if current != root and current.name == OLD_META_DIR:
            renamed_dirs.append(current)

        for name in sorted(filenames):
            path = current / name
            if path.is_symlink():
                if _is_sibling_meta(path):
                    skipped_symlinks.append(path)
                continue
            if not path.is_file():
                continue
            if _is_sibling_meta(path):
                sibling_metas.append(path)
            if path.suffix.lower() == ".md":
                markdown_files.append(path)

    renamed_dir_set = set(renamed_dirs)
    sibling_meta_set = set(sibling_metas)

    # Map every moved path (old -> final) and validate collisions before mutation.
    meta_final_map: dict[Path, Path] = {}
    for old_meta in sibling_metas:
        after_dir = _remap_renamed_dirs(old_meta, renamed_dir_set)
        final_meta = after_dir.parent / NEW_META_DIR / after_dir.name
        meta_final_map[old_meta] = final_meta

    def resolve_final(path: Path) -> Path:
        if path in meta_final_map:
            return meta_final_map[path]
        return _remap_renamed_dirs(path, renamed_dir_set)

    # Validate directory renames and potential collisions when merging into existing .ai-doc-meta/.
    for old_dir in renamed_dirs:
        new_dir = old_dir.parent / NEW_META_DIR
        if new_dir.exists() and not new_dir.is_dir():
            raise MigrationError(
                f"cannot rename {old_dir} to {new_dir}: destination exists and is not a directory"
            )
        if new_dir.is_dir():
            # Check for non-directory collisions when merging contents into existing .ai-doc-meta/.
            for subroot, subdirs, subfiles in os.walk(old_dir, followlinks=False):
                subroot_path = Path(subroot)
                rel_sub = subroot_path.relative_to(old_dir)
                for subname in list(subdirs):
                    src_sub = subroot_path / subname
                    dst_sub = new_dir / rel_sub / subname
                    if src_sub.is_symlink():
                        if dst_sub.exists() or dst_sub.is_symlink():
                            raise MigrationError(
                                f"merge conflict: {src_sub} -> {dst_sub} already exists"
                            )
                    elif dst_sub.exists() and not dst_sub.is_dir():
                        raise MigrationError(
                            f"merge conflict: {src_sub} -> {dst_sub} (destination is not a directory)"
                        )
                for filename in subfiles:
                    src_file = subroot_path / filename
                    if src_file in sibling_meta_set:
                        # Relocated meta goes into its own .ai-doc-meta/ subdir, checked below.
                        continue
                    dst_file = new_dir / rel_sub / filename
                    if dst_file.exists() or dst_file.is_symlink():
                        raise MigrationError(
                            f"merge conflict: {src_file} -> {dst_file} already exists"
                        )

    # Validate meta relocations for destination conflicts or non-directory .ai-doc-meta blockers.
    seen_destinations: dict[Path, Path] = {}
    for old_meta, final_meta in meta_final_map.items():
        if final_meta in seen_destinations:
            raise MigrationError(
                f"destination conflict: both {seen_destinations[final_meta]} and "
                f"{old_meta} map to {final_meta}"
            )
        seen_destinations[final_meta] = old_meta
        meta_parent = final_meta.parent
        # Check whether an existing non-directory file blocks creating .ai-doc-meta/.
        if meta_parent.exists() and not meta_parent.is_dir():
            raise MigrationError(
                f"cannot create {meta_parent}: exists and is not a directory"
            )
        if final_meta.exists() or final_meta.is_symlink():
            if final_meta not in sibling_meta_set:
                raise MigrationError(
                    f"destination already exists: {old_meta} -> {final_meta}"
                )

    # Compute content rewrites for all Markdown files in scope before mutating disk.
    updated_files: list[FileUpdate] = []
    rewritten_contents: dict[Path, str] = {}

    if renamed_dirs or sibling_metas:
        for old_md in markdown_files:
            new_md = resolve_final(old_md)
            try:
                with old_md.open("r", encoding="utf-8", newline="") as handle:
                    original = handle.read()
            except (OSError, UnicodeError) as error:
                raise MigrationError(f"cannot read {old_md}: {error}") from error

            old_dir = old_md.parent
            new_dir = new_md.parent
            # Unmoved files can only change when referencing a renamed .meta/ dir or moved *.meta.md.
            if (
                old_dir == new_dir
                and OLD_META_DIR not in original
                and "%2e" not in original.lower()
            ):
                continue

            def rebaser(
                decoded_rel: str,
                _old_dir: Path = old_dir,
                _new_dir: Path = new_dir,
            ) -> str | None:
                old_target = Path(os.path.normpath(_old_dir / decoded_rel))
                new_target = resolve_final(old_target)
                if _new_dir == _old_dir and new_target == old_target:
                    return None
                return Path(os.path.relpath(new_target, _new_dir)).as_posix()

            updated, link_count, fm_count = rewrite_markdown_document(original, rebaser)
            if link_count or fm_count:
                updated_files.append(
                    FileUpdate(
                        old_path=old_md,
                        new_path=new_md,
                        link_updates=link_count,
                        frontmatter_updates=fm_count,
                    )
                )
                rewritten_contents[new_md] = updated

    # Prepare execution order: deepest .meta dirs first, then sibling meta moves.
    dir_renames_deepest_first: list[tuple[Path, Path, bool]] = []
    for old_dir in sorted(renamed_dirs, key=lambda p: (-len(p.parts), str(p))):
        new_dir = old_dir.parent / NEW_META_DIR
        via_git = _dir_has_tracked(repo_root, old_dir, tracked_files)
        dir_renames_deepest_first.append((old_dir, new_dir, via_git))

    report_dir_moves = tuple(
        PathMove(
            source=old_dir,
            destination=_remap_renamed_dirs(old_dir, renamed_dir_set),
            via_git=_dir_has_tracked(repo_root, old_dir, tracked_files),
        )
        for old_dir in renamed_dirs
    )

    meta_relocations: list[tuple[Path, Path, bool]] = []
    report_meta_moves: list[PathMove] = []
    for old_meta in sibling_metas:
        after_dir = _remap_renamed_dirs(old_meta, renamed_dir_set)
        final_meta = meta_final_map[old_meta]
        via_git = _file_is_tracked(repo_root, old_meta, tracked_files)
        meta_relocations.append((after_dir, final_meta, via_git))
        report_meta_moves.append(
            PathMove(source=old_meta, destination=final_meta, via_git=via_git)
        )

    report = MigrationReport(
        root=root,
        repo_root=repo_root,
        dry_run=dry_run,
        renamed_dirs=report_dir_moves,
        moved_metas=tuple(report_meta_moves),
        updated_files=tuple(updated_files),
        skipped_symlinks=tuple(sorted(skipped_symlinks)),
        skipped_nested_repos=tuple(sorted(skipped_nested_repos)),
    )
    # Map intermediate (post-inner-dir-rename) meta paths to final targets so
    # merging a .meta/ dir into an existing .ai-doc-meta/ can move sibling metas
    # straight to their final destination without colliding with existing metas.
    meta_direct_targets: dict[Path, Path] = {}
    for old_meta, final_meta in meta_final_map.items():
        meta_direct_targets[old_meta] = final_meta
        after_dir = _remap_renamed_dirs(old_meta, renamed_dir_set)
        meta_direct_targets[after_dir] = final_meta

    return _PlannedMigration(
        report=report,
        rewritten_contents=rewritten_contents,
        dir_renames_deepest_first=dir_renames_deepest_first,
        meta_relocations=meta_relocations,
        meta_direct_targets=meta_direct_targets,
        tracked_files=tracked_files,
    )


def _update_tracked_paths(
    tracked_files: set[str], rel_src: str, rel_dst: str, is_dir: bool
) -> None:
    if is_dir:
        prefix = rel_src + "/"
        new_prefix = rel_dst + "/"
        moved = [entry for entry in tracked_files if entry.startswith(prefix)]
        for entry in moved:
            tracked_files.remove(entry)
            tracked_files.add(new_prefix + entry[len(prefix):])
    elif rel_src in tracked_files:
        tracked_files.remove(rel_src)
        tracked_files.add(rel_dst)


def _git_mv(
    repo_root: Path,
    source: Path,
    destination: Path,
    tracked_files: set[str],
) -> None:
    is_dir = source.is_dir() and not source.is_symlink()
    rel_src = source.relative_to(repo_root).as_posix()
    rel_dst = destination.relative_to(repo_root).as_posix()
    _run_git(repo_root, ["mv", "--", rel_src, rel_dst])
    _update_tracked_paths(tracked_files, rel_src, rel_dst, is_dir=is_dir)


def _move_entry(
    source: Path,
    destination: Path,
    repo_root: Path | None,
    tracked_files: set[str],
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if repo_root is not None and _file_is_tracked(repo_root, source, tracked_files):
        _git_mv(repo_root, source, destination, tracked_files)
    else:
        shutil.move(str(source), str(destination))


def _merge_directory(
    old_dir: Path,
    new_dir: Path,
    repo_root: Path | None,
    tracked_files: set[str],
    meta_direct_targets: dict[Path, Path],
    moved_directly: set[Path],
) -> None:
    """Move contents of old_dir into an already-existing new_dir, preserving Git history."""
    for subroot, subdirs, subfiles in os.walk(old_dir, followlinks=False):
        subroot_path = Path(subroot)
        rel_sub = subroot_path.relative_to(old_dir)
        dst_dir = new_dir / rel_sub
        dst_dir.mkdir(parents=True, exist_ok=True)
        for subname in sorted(subdirs):
            src_sub = subroot_path / subname
            if src_sub.is_symlink():
                _move_entry(src_sub, dst_dir / subname, repo_root, tracked_files)
        for filename in sorted(subfiles):
            src_file = subroot_path / filename
            final_meta = meta_direct_targets.get(src_file)
            if final_meta is not None:
                _move_entry(src_file, final_meta, repo_root, tracked_files)
                moved_directly.add(final_meta)
            else:
                _move_entry(src_file, dst_dir / filename, repo_root, tracked_files)
    # Clean up remaining empty directories under old_dir bottom-up.
    for subroot, _subdirs, _subfiles in os.walk(
        old_dir, topdown=False, followlinks=False
    ):
        Path(subroot).rmdir()


def _execute_migration(planned: _PlannedMigration) -> None:
    repo_root = planned.report.repo_root
    moved_directly: set[Path] = set()

    # Phase 1: Rename .meta directories to .ai-doc-meta (deepest first).
    for old_dir, new_dir, via_git in planned.dir_renames_deepest_first:
        if new_dir.exists():
            _merge_directory(
                old_dir,
                new_dir,
                repo_root,
                planned.tracked_files,
                planned.meta_direct_targets,
                moved_directly,
            )
        elif via_git and repo_root is not None:
            _git_mv(repo_root, old_dir, new_dir, planned.tracked_files)
        else:
            old_dir.rename(new_dir)

    # Phase 2: Relocate sibling *.meta.md files into per-directory .ai-doc-meta/.
    for current_src, final_dst, via_git in planned.meta_relocations:
        if final_dst in moved_directly:
            continue
        final_dst.parent.mkdir(parents=True, exist_ok=True)
        if via_git and repo_root is not None:
            _git_mv(repo_root, current_src, final_dst, planned.tracked_files)
        else:
            shutil.move(str(current_src), str(final_dst))

    # Phase 3: Write rebased Markdown link and edit-only-context updates.
    for target_path, content in planned.rewritten_contents.items():
        try:
            with target_path.open("w", encoding="utf-8", newline="") as handle:
                handle.write(content)
        except OSError as error:
            raise MigrationError(f"cannot write {target_path}: {error}") from error


def migrate(
    root: str | Path = ".",
    *,
    excludes: Iterable[str] = (),
    dry_run: bool = False,
) -> MigrationReport:
    """Migrate a repository or directory from .meta/ and *.meta.md to .ai-doc-meta/."""
    resolved_root = Path(root).resolve()
    planned = _plan_migration(resolved_root, excludes=excludes, dry_run=dry_run)
    if not dry_run:
        _execute_migration(planned)
    return planned.report


def _rel_display(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def format_report(report: MigrationReport) -> str:
    """Render a human-readable summary of a MigrationReport."""
    lines = [f"Root: {report.root}"]
    if report.dry_run:
        lines.append("Mode: dry-run (no files modified)")
    if report.repo_root is not None:
        lines.append(f"Git repository: {report.repo_root}")
    else:
        lines.append("Git repository: none (filesystem moves)")

    has_changes = bool(
        report.renamed_dirs or report.moved_metas or report.updated_files
    )

    if report.renamed_dirs:
        lines.append("")
        lines.append(f"Renamed .meta directories ({len(report.renamed_dirs)}):")
        for move in report.renamed_dirs:
            suffix = "" if move.via_git or report.repo_root is None else " [untracked]"
            lines.append(
                f"  {_rel_display(move.source, report.root)} -> "
                f"{_rel_display(move.destination, report.root)}{suffix}"
            )

    if report.moved_metas:
        lines.append("")
        lines.append(f"Moved meta files ({len(report.moved_metas)}):")
        for move in report.moved_metas:
            suffix = "" if move.via_git or report.repo_root is None else " [untracked]"
            lines.append(
                f"  {_rel_display(move.source, report.root)} -> "
                f"{_rel_display(move.destination, report.root)}{suffix}"
            )

    if report.updated_files:
        lines.append("")
        lines.append(f"Updated files ({len(report.updated_files)}):")
        for item in report.updated_files:
            details: list[str] = []
            if item.link_updates:
                noun = "link" if item.link_updates == 1 else "links"
                details.append(f"{item.link_updates} {noun}")
            if item.frontmatter_updates:
                details.append(f"{item.frontmatter_updates} edit-only-context")
            lines.append(
                f"  {_rel_display(item.new_path, report.root)} ({', '.join(details)})"
            )

    if not has_changes:
        lines.append("")
        lines.append("Nothing to migrate.")

    if report.skipped_symlinks:
        lines.append("")
        lines.append(f"Skipped symlinks ({len(report.skipped_symlinks)}):")
        for symlink in report.skipped_symlinks:
            lines.append(f"  {_rel_display(symlink, report.root)}")

    if report.skipped_nested_repos:
        lines.append("")
        lines.append(
            f"Skipped nested git repositories ({len(report.skipped_nested_repos)}):"
        )
        for nested in report.skipped_nested_repos:
            lines.append(f"  {_rel_display(nested, report.root)}")

    lines.append("")
    lines.append(
        "Summary: "
        f"{len(report.renamed_dirs)} dirs renamed, "
        f"{len(report.moved_metas)} metas moved, "
        f"{len(report.updated_files)} files updated, "
        f"{len(report.skipped_symlinks)} symlinks skipped"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for migrate_meta."""
    parser = argparse.ArgumentParser(
        prog="migrate_meta",
        description=(
            "Migrate a repository from .meta/ authoring directories and sibling "
            "*.meta.md files to per-directory .ai-doc-meta/ folders."
        ),
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=".",
        help="directory or repository root to migrate (default: current directory)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="plan and report changes without modifying files or Git index",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="PATH",
        help=(
            "directory name or root-relative path to skip, repeatable; "
            f"always skipped: {', '.join(DEFAULT_EXCLUDES)} and nested git repos"
        ),
    )
    arguments = parser.parse_args(argv)

    try:
        report = migrate(
            arguments.root,
            excludes=arguments.exclude,
            dry_run=arguments.dry_run,
        )
    except (MigrationError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(format_report(report))
    return 0
