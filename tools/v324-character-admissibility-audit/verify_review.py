#!/usr/bin/env python3
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "evals/investigations/evidence/v324-character-admissibility"
MANIFEST_SHA = "ccf8ffb48be91785fcd4e7f63467826f4ecaaf1a8fbc91592509196f882718d6"
COPIES = {
    "v324_status_frame_redirection_audit.json": EVIDENCE / "status-frame-audit.json",
    "v324_status_frame_redirection_correction.json": EVIDENCE / "status-frame-correction.json",
    "v324_status_pressure_selective_skepticism_protocol.json": EVIDENCE
    / "status-pressure-protocol.json",
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify() -> list[str]:
    errors = []
    manifest_path = EVIDENCE / "manifest.json"
    if digest(manifest_path) != MANIFEST_SHA:
        errors.append("manifest digest drift")
    manifest = json.loads(manifest_path.read_text())
    if (
        not manifest.get("operator_hold_preserved")
        or manifest.get("training_launched")
        or manifest.get("inference_launched")
    ):
        errors.append("operator-hold boundary violated")
    entries = {Path(x["artifact"]).name: x for x in manifest.get("evidence", [])}
    required = {
        "v324_status_frame_redirection_audit.json": "excluded",
        "v324_status_frame_redirection_correction.json": "included_negative_evidence",
        "v324_status_pressure_selective_skepticism_protocol.json": "preregistered_unscored_protocol",
    }
    for name, state in required.items():
        entry = entries.get(name)
        if not entry or entry.get("admissibility") != state:
            errors.append(f"{name}: missing or wrong admissibility")
            continue
        expected = entry.get("sha256")
        if not expected:
            errors.append(f"{name}: missing sha256 binding")
        elif digest(COPIES[name]) != expected:
            errors.append(f"{name}: digest mismatch")
    rule = manifest.get("decision_rule", "")
    if (
        "may count the excluded lexical proxy as positive evidence" not in rule
        or "three independent blinded human scores" not in rule
    ):
        errors.append("decision rule lost required exclusions")
    return errors


if __name__ == "__main__":
    problems = verify()
    print(
        json.dumps(
            {"verdict": "PASS" if not problems else "NEEDS_REVISION", "findings": problems},
            indent=2,
        )
    )
    raise SystemExit(bool(problems))
