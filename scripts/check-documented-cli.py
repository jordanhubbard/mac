#!/usr/bin/env python3
"""Validate current documentation's command paths and option names."""

import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))
from mac.cli import build_parser
from mac.documented_cli import check

errors = check(root, build_parser())
for error in errors:
    print(error, file=sys.stderr)
raise SystemExit(bool(errors))
