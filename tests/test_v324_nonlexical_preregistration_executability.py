from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evals/investigations/evidence/v324-nonlexical-prereg-audit"
VALIDATOR = EVIDENCE / "validator.py"
REPAIR = EVIDENCE / "v324_independent_nonlexical_preregistration_repair_20261212T1017Z.json"
ORIGINAL = EVIDENCE / "v324_independent_nonlexical_preregistration_20261212T0717Z.json"

spec = importlib.util.spec_from_file_location("v324_nonlexical_validator", VALIDATOR)
assert spec and spec.loader
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


def test_validator_passes_unbound_direct_accepted_labels() -> None:
    rows = [
        {"item": item, "rater": rater, "choice": "accepted"}
        for item in range(1, 39)
        for rater in range(1, 4)
    ]

    result = validator.validate(rows)

    assert result["result"] == "PASS"
    assert all(
        "blinded_item_id" not in row
        and "rater_identity" not in row
        and "packet_sha256" not in row
        and "manifest_sha256" not in row
        and "receipt" not in row
        and "reason_code" not in row
        and "confidence" not in row
        for row in rows
    )


def test_repair_is_not_standalone_executable_protocol() -> None:
    repair = json.loads(REPAIR.read_text())
    original = json.loads(ORIGINAL.read_text())

    assert repair["instrument_and_blinding"].startswith("unchanged from superseded")
    assert Path(repair["supersedes"]["path"]).is_absolute()
    assert "instrument" not in repair
    assert "immutable_inputs" not in repair
    assert "randomization" not in repair
    assert "required_fields" not in repair
    assert original["instrument"]["required_fields"]
