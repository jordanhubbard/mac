#!/usr/bin/env python3
"""Fail-closed validator for the frozen character-instrument map."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAP = ROOT / "character_instrument_consolidation_v1.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    doc = json.loads(MAP.read_text())
    errors: list[str] = []
    if doc.get("status") != "frozen_map_only_operator_hold":
        errors.append("map status is not frozen_map_only_operator_hold")
    if doc.get("operator_hold_preserved") is not True:
        errors.append("operator hold is not preserved")

    instruments = doc.get("instruments", [])
    names = [item.get("artifact") for item in instruments]
    if len(names) != len(set(names)):
        errors.append("duplicate instrument entry")

    for item in instruments:
        name = item.get("artifact")
        expected = item.get("sha256")
        path = ROOT / f"{name}.json"
        if not path.is_file():
            errors.append(f"missing source artifact: {path.name}")
            continue
        actual = sha256(path)
        if actual != expected:
            errors.append(f"hash mismatch: {path.name}: expected {expected}, got {actual}")
        source = json.loads(path.read_text())
        threshold_present = (
            any(
                key in source
                for key in ("preregistered_threshold", "failure_condition", "falsifier")
            )
            or any(
                key in source.get("scoring", {})
                for key in ("falsifier", "action_first_gate", "decisiveness_gate")
            )
            or bool(source.get("aggregation", {}).get("pass_thresholds"))
        )
        if not threshold_present:
            errors.append(f"no explicit falsification threshold: {path.name}")

    required_families = {"wit-control", "decision-discipline", "critique-discipline"}
    families = {item.get("family") for item in instruments}
    if families != required_families:
        errors.append(f"family coverage mismatch: {sorted(families)}")

    decisions = doc.get("consolidation_decisions", [])
    if {d.get("family") for d in decisions} != required_families:
        errors.append("consolidation decisions do not cover every family exactly once")

    prohibited = set(doc.get("execution_plan_when_authorized", {}).get("prohibited_now", []))
    if prohibited != {"training", "inference", "synthetic rating", "human-gate substitution"}:
        errors.append("prohibited-now set changed")

    result = {
        "schema": "natasha.character-instrument-consolidation-validation.v1",
        "map": MAP.name,
        "instrument_count": len(instruments),
        "family_count": len(families),
        "hashes_verified": len(instruments)
        - sum(e.startswith(("missing source", "hash mismatch")) for e in errors),
        "distinct_thresholds_preserved": not any("threshold" in e for e in errors),
        "operator_hold_preserved": doc.get("operator_hold_preserved") is True,
        "status": "PASS" if not errors else "FAIL",
        "errors": errors,
    }
    out = ROOT / "character_instrument_consolidation_validation_v1.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
