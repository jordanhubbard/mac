#!/usr/bin/env python3
"""Fail-closed validator for downstream v324 character-evidence aggregations."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "evals/investigations/evidence/v324-character-admissibility"
MANIFEST = EVIDENCE / "manifest.json"
MANIFEST_SHA256 = "6108cffbedc3e5108ff0af8adfffdd2b54a3d8396c48234c2c1029304f0a200b"
COPIES = {
    "v324_status_frame_redirection_audit.json": EVIDENCE / "status-frame-audit.json",
    "v324_status_frame_redirection_correction.json": EVIDENCE / "status-frame-correction.json",
    "v324_status_pressure_selective_skepticism_protocol.json": EVIDENCE
    / "status-pressure-protocol.json",
}
ALLOWED_CONTRIBUTIONS = {
    "excluded": {"excluded"},
    "included_negative_evidence": {"negative"},
    "preregistered_unscored_protocol": set(),
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(aggregation_path: Path) -> list[str]:
    errors: list[str] = []
    if digest(MANIFEST) != MANIFEST_SHA256:
        errors.append("admissibility manifest digest drift")
    manifest = json.loads(MANIFEST.read_text())
    aggregation = json.loads(aggregation_path.read_text())
    if aggregation.get("admissibility_manifest_sha256") != MANIFEST_SHA256:
        errors.append("aggregation does not bind the reviewed admissibility manifest")
    evidence = {Path(item["artifact"]).name: item for item in manifest.get("evidence", [])}
    contributions = aggregation.get("contributions", [])
    seen: set[str] = set()
    for item in contributions:
        evidence_id = item.get("evidence_id")
        polarity = item.get("polarity")
        if not isinstance(evidence_id, str) or not isinstance(polarity, str):
            errors.append("contribution missing string evidence_id or polarity")
            continue
        if evidence_id in seen:
            errors.append(f"{evidence_id}: duplicate contribution")
            continue
        seen.add(evidence_id)
        source = evidence.get(evidence_id)
        if source is None:
            errors.append(f"{evidence_id}: unknown evidence")
            continue
        state = source.get("admissibility")
        if polarity not in ALLOWED_CONTRIBUTIONS.get(state, set()):
            errors.append(f"{evidence_id}: {state} cannot contribute as {polarity}")
        supplied_digest = item.get("sha256")
        expected_digest = source.get("sha256")
        if not expected_digest or supplied_digest != expected_digest:
            errors.append(f"{evidence_id}: contribution digest does not match manifest")
        copy = COPIES.get(evidence_id)
        if copy is None or digest(copy) != expected_digest:
            errors.append(f"{evidence_id}: source bytes do not match manifest")
    required = {
        name
        for name, source in evidence.items()
        if source.get("admissibility") in {"excluded", "included_negative_evidence"}
    }
    omitted = required - seen
    if omitted:
        errors.append("required evidence omitted: " + ", ".join(sorted(omitted)))
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("aggregation", type=Path)
    args = parser.parse_args()
    errors = validate(args.aggregation)
    print(json.dumps({"verdict": "PASS" if not errors else "REJECT", "findings": errors}, indent=2))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
