#!/usr/bin/env python3
"""Summarize character readiness from the canonical validator receipt only."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
READINESS = ROOT / "character_protocol_registry_v2_execution_readiness.json"


def main() -> int:
    readiness = json.loads(READINESS.read_text())
    errors = list(readiness.get("errors", []))
    expected_schema = "natasha.character-protocol-registry-execution-readiness.v1"
    contract_fields = (
        "registry",
        "registry_sha256",
        "consolidation_map",
        "consolidation_map_sha256",
        "admissibility_manifest",
        "admissibility_manifest_sha256",
    )
    missing_contract_fields = [field for field in contract_fields if not readiness.get(field)]
    source_hash_mismatches = []
    for artifact_field in ("registry", "consolidation_map", "admissibility_manifest"):
        artifact_name = readiness.get(artifact_field)
        expected_hash = readiness.get(f"{artifact_field}_sha256")
        artifact_path = ROOT / artifact_name if artifact_name else None
        if artifact_path and artifact_path.is_file() and expected_hash:
            actual_hash = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
            if actual_hash != expected_hash:
                source_hash_mismatches.append(artifact_field)
        elif artifact_name and expected_hash:
            source_hash_mismatches.append(artifact_field)
    if readiness.get("schema") != expected_schema:
        errors.append("unexpected readiness schema")
    if missing_contract_fields:
        errors.append(
            "incomplete source contract: " + ", ".join(missing_contract_fields)
        )
    errors.extend(f"source hash mismatch: {field}" for field in source_hash_mismatches)
    valid = bool(
        readiness.get("schema") == expected_schema
        and readiness.get("status") == "PASS"
        and readiness.get("operator_hold_preserved") is True
        and readiness.get("admissibility_policy_enforced") is True
        and readiness.get("inventory_complete_against_map") is True
        and readiness.get("execution_decisions_match_map") is True
        and readiness.get("prohibited_now_match_map") is True
        and readiness.get("all_entries_frozen_under_operator_hold") is True
        and not missing_contract_fields
        and not source_hash_mismatches
        and not readiness.get("errors")
    )
    summary = {
        "schema": "natasha.character-readiness-summary.v1",
        "status": "HOLD_READY" if valid else "BLOCKED",
        "source": READINESS.name,
        "source_sha256": hashlib.sha256(READINESS.read_bytes()).hexdigest(),
        "source_contract": {
            "registry": readiness.get("registry"),
            "registry_sha256": readiness.get("registry_sha256"),
            "consolidation_map": readiness.get("consolidation_map"),
            "consolidation_map_sha256": readiness.get("consolidation_map_sha256"),
            "admissibility_manifest": readiness.get("admissibility_manifest"),
            "admissibility_manifest_sha256": readiness.get("admissibility_manifest_sha256"),
        },
        "operator_hold_preserved": readiness.get("operator_hold_preserved") is True,
        "instrument_count": readiness.get("instrument_count", 0),
        "execution_bundle_count": readiness.get("execution_bundle_count", 0),
        "excluded_positive_evidence": readiness.get("excluded_positive_evidence", []),
        "included_negative_evidence": readiness.get("included_negative_evidence", []),
        "human_attribution_gate": "UNSCORED_REQUIRES_INDEPENDENT_HUMANS",
        "errors": errors,
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
