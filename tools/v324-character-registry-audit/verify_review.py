#!/usr/bin/env python3
from __future__ import annotations
import hashlib, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E = ROOT / "evals/investigations/evidence/v324-character-registry"
R = E / "character_protocol_registry_v2.json"
REPAIR = E / "repair"
EXPECTED = "efa0176ae8109a4a747423b2521bb501860c959abe7ff5472db62b7e2ae36d50"


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    doc = json.loads(R.read_text())
    failures = []
    if digest(R) != EXPECTED:
        failures.append("registry digest drift")
    if doc.get("operator_hold_preserved") is not True:
        failures.append("operator hold absent")
    entries = doc.get("entries", [])
    if len(entries) != 5 or doc.get("counts", {}).get("active_instruments") != len(entries):
        failures.append("declared count mismatch")
    for item in entries:
        p = E / (item["artifact"] + ".json")
        if not p.is_file() or digest(p) != item["sha256"]:
            failures.append("source binding failure: " + item["artifact"])
    receipt = json.loads((E / "character_protocol_registry_v2_validation.json").read_text())
    blocking = [
        "no executable registry-v2 validator was supplied; the only validator targets the consolidation map",
        "the PASS receipt does not bind the registry digest and can remain PASS after registry mutation",
        "the five-entry list is asserted canonical without a machine-checkable inventory/admission source",
        "one shared generation batch is proposed for instruments with different frozen prompt sets, without a unified prompt-to-gate mapping",
    ]
    if receipt.get("status") != "PASS":
        failures.append("source receipt not PASS")
    repair_proc = __import__("subprocess").run(
        [__import__("sys").executable, str(REPAIR / "validate_character_protocol_registry.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    repair = json.loads(repair_proc.stdout) if repair_proc.stdout else {}
    expected_receipt = json.loads(
        (REPAIR / "character_protocol_registry_v2_execution_readiness.json").read_text()
    )
    if repair_proc.returncode != 0 or repair != expected_receipt:
        failures.append("corrective validator receipt is not reproducible")
    remaining = [
        "completeness is circular: the registry is checked only against the mutually defined consolidation map",
        "the prompt-to-gate manifest records counts and gate booleans, not prompt/output IDs mapped to exact gates",
    ]
    result = {
        "status": "PASS" if not failures else "FAIL",
        "source_sha256": digest(R),
        "mechanical_failures": failures,
        "verdict": "NEEDS_REVISION",
        "blocking_findings": blocking,
        "operator_hold_preserved": True,
        "corrective_artifact_status": "PARTIAL_REPAIR",
        "corrective_validator_reproduced": repair_proc.returncode == 0
        and repair == expected_receipt,
        "remaining_findings": remaining,
    }
    print(json.dumps(result, indent=2))
    return 0 if not failures and len(blocking) == 4 else 1


if __name__ == "__main__":
    raise SystemExit(main())
