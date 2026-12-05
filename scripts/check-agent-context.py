#!/usr/bin/env python3
"""Enforce measured instruction delivery and budgets."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mac.agent_instruction_policy import check

root = Path(__file__).resolve().parents[1]
try:
    errors = check(root)
except (ValueError, OSError, KeyError, TypeError) as exc:
    errors = [str(exc)]
for error in errors:
    print(error, file=sys.stderr)
raise SystemExit(bool(errors))
