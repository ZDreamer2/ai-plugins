#!/usr/bin/env python3
"""Run migrate_meta directly as a package directory or with python3 -m migrate_meta."""

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from migrate_meta import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main())
