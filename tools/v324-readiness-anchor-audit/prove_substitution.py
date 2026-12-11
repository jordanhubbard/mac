#!/usr/bin/env python3
"""Prove that the reviewed readiness summarizer accepts a substituted trust root."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SUMMARIZER = ROOT / "reviewed_summarizer.py"
ARTIFACT_FIELDS = ("registry", "consolidation_map", "admissibility_manifest")


def substituted_receipt() -> dict:
    receipt = {
        "schema": "natasha.character-protocol-registry-execution-readiness.v1",
        "status": "PASS",
        "operator_hold_preserved": True,
        "admissibility_policy_enforced": True,
        "inventory_complete_against_map": True,
        "execution_decisions_match_map": True,
        "prohibited_now_match_map": True,
        "all_entries_frozen_under_operator_hold": True,
        "errors": [],
        "instrument_count": 5,
        "execution_bundle_count": 3,
        "excluded_positive_evidence": ["excluded.json"],
        "included_negative_evidence": ["correction.json"],
    }
    for field in ARTIFACT_FIELDS:
        receipt[field] = f"substituted-{field}.json"
    return receipt


def prove() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy2(SUMMARIZER, work / "summarize_character_readiness.py")
        receipt = substituted_receipt()
        for field in ARTIFACT_FIELDS:
            body = (json.dumps({"substituted": field}, sort_keys=True) + "\n").encode()
            (work / receipt[field]).write_bytes(body)
            receipt[f"{field}_sha256"] = hashlib.sha256(body).hexdigest()
        receipt_path = work / "character_protocol_registry_v2_execution_readiness.json"
        receipt_path.write_text(json.dumps(receipt, sort_keys=True))
        completed = subprocess.run(
            ["python3", str(work / "summarize_character_readiness.py")],
            cwd=work,
            text=True,
            capture_output=True,
            check=False,
        )
        summary = json.loads(completed.stdout)
        return {
            "schema": "mac.v324-readiness-anchor-substitution-proof.v1",
            "summarizer_sha256": hashlib.sha256(SUMMARIZER.read_bytes()).hexdigest(),
            "substituted_receipt_sha256": hashlib.sha256(receipt_path.read_bytes()).hexdigest(),
            "returncode": completed.returncode,
            "observed_status": summary.get("status"),
            "accepted_substituted_sources": summary.get("source_contract"),
            "finding": "trust-anchor substitution accepted"
            if completed.returncode == 0 and summary.get("status") == "HOLD_READY"
            else "substitution rejected",
        }


if __name__ == "__main__":
    result = prove()
    print(json.dumps(result, indent=2, sort_keys=True))
    raise SystemExit(result["finding"] != "trust-anchor substitution accepted")
