"""Intent: Migrate repositories from .meta/ and sibling *.meta.md to .ai-doc-meta/.

Usage:
    python3 scripts/migrate_meta [--dry-run] [--exclude PATH ...] [ROOT]

    from migrate_meta import MigrationReport, migrate
    report = migrate(Path("/path/to/repo"), dry_run=True)

The package's public API exposes main() for CLI execution, migrate() for
programmatic use, and MigrationReport / MigrationError for results and failures.
"""

from ._migrate import (
    DEFAULT_EXCLUDES,
    FileUpdate,
    MigrationError,
    MigrationReport,
    PathMove,
    main,
    migrate,
)

__all__ = [
    "DEFAULT_EXCLUDES",
    "FileUpdate",
    "MigrationError",
    "MigrationReport",
    "PathMove",
    "main",
    "migrate",
]
