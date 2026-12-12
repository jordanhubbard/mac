"""Executable preservation of the v324 item-consensus input-contract audit."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "tools/v324-item-consensus-input-audit"


def load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, AUDIT / filename)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def valid_rows() -> list[dict]:
    return [
        {"item": item, "rater": rater, "choice": "accepted" if item <= 27 else "rejected"}
        for item in range(1, 39)
        for rater in range(1, 4)
    ]


@pytest.mark.parametrize("bad_item", [True, 1.9])
def test_frozen_validator_accepts_malformed_but_coercible_item_ids(bad_item):
    validator = load("frozen_validator", "frozen_validator.py")
    rows = valid_rows()
    rows[0]["item"] = bad_item

    assert validator.validate(rows)["result"] == "PASS"


@pytest.mark.parametrize(
    ("field", "value"),
    [("item", True), ("item", 1.9), ("rater", "1")],
)
def test_hardened_validator_rejects_non_integer_identifiers(field, value):
    validator = load("hardened_validator", "hardened_validator.py")
    rows = valid_rows()
    rows[0][field] = value

    with pytest.raises(ValueError, match="must be JSON integers"):
        validator.validate(rows)


def test_hardened_validator_preserves_frozen_endpoint():
    validator = load("hardened_validator", "hardened_validator.py")

    assert validator.validate(valid_rows())["result"] == "PASS"
