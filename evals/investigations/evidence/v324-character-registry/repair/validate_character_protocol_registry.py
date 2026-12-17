#!/usr/bin/env python3
"""Fail-closed validator for the canonical character-protocol registry."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT.parent
REGISTRY = ROOT / "character_protocol_registry_v2.json"
CONSOLIDATION = ROOT / "character_instrument_consolidation_v1.json"
OUT = ROOT / "character_protocol_registry_v2_execution_readiness.json"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def has_gate(source: dict) -> bool:
    scoring = source.get("scoring", {})
    aggregation = source.get("aggregation", {})
    return bool(
        source.get("preregistered_threshold")
        or source.get("failure_condition")
        or source.get("falsifier")
        or scoring.get("falsifier")
        or scoring.get("action_first_gate")
        or scoring.get("decisiveness_gate")
        or aggregation.get("pass_thresholds")
    )


def main() -> int:
    registry = load(REGISTRY)
    consolidation = load(CONSOLIDATION)
    errors: list[str] = []

    if registry.get("operator_hold_preserved") is not True:
        errors.append("registry does not preserve operator hold")
    if consolidation.get("operator_hold_preserved") is not True:
        errors.append("consolidation map does not preserve operator hold")

    entries = registry.get("entries", [])
    mapped = consolidation.get("instruments", [])
    registry_by_name = {item.get("artifact"): item for item in entries}
    map_by_name = {item.get("artifact"): item for item in mapped}
    if len(registry_by_name) != len(entries):
        errors.append("duplicate registry artifact")
    if len(map_by_name) != len(mapped):
        errors.append("duplicate consolidation artifact")
    if set(registry_by_name) != set(map_by_name):
        errors.append("registry inventory differs from canonical consolidation map")

    prompt_to_gate_manifest: list[dict] = []
    verified = 0
    for name in sorted(registry_by_name):
        entry = registry_by_name[name]
        mapped_entry = map_by_name.get(name, {})
        declared_path = Path(entry.get("path", ""))
        if declared_path.name != f"{name}.json":
            errors.append(f"non-canonical source path: {name}")
            continue
        path = EVIDENCE / declared_path.name
        if not path.is_file():
            errors.append(f"missing source: {path.name}")
            continue
        actual = digest(path)
        if actual != entry.get("sha256"):
            errors.append(f"registry hash mismatch: {path.name}")
        if actual != mapped_entry.get("sha256"):
            errors.append(f"map hash mismatch: {path.name}")
        source = load(path)
        if not has_gate(source):
            errors.append(f"no machine-checkable falsification gate: {path.name}")
        else:
            verified += 1
        prompts = source.get("prompts") or source.get("pairs") or source.get("matched_pairs") or []
        if not prompts:
            errors.append(f"no prompt inventory: {path.name}")
        prompt_to_gate_manifest.append(
            {
                "artifact": name,
                "source_sha256": actual,
                "prompt_count": len(prompts),
                "gate_present": has_gate(source),
                "family": entry.get("family"),
            }
        )

    registry_families = {item.get("family") for item in entries}
    bundle_families = {item.get("family") for item in registry.get("execution_bundles", [])}
    if registry_families != bundle_families:
        errors.append("execution bundles do not cover registry families exactly")
    counts = registry.get("counts", {})
    if counts.get("active_instruments") != len(entries):
        errors.append("declared active instrument count is stale")
    if counts.get("execution_bundles") != len(registry.get("execution_bundles", [])):
        errors.append("declared execution bundle count is stale")

    result = {
        "schema": "natasha.character-protocol-registry-execution-readiness.v1",
        "status": "PASS" if not errors else "FAIL",
        "registry": REGISTRY.name,
        "registry_sha256": digest(REGISTRY),
        "consolidation_map": CONSOLIDATION.name,
        "consolidation_map_sha256": digest(CONSOLIDATION),
        "inventory_complete_against_map": set(registry_by_name) == set(map_by_name),
        "instrument_count": len(entries),
        "source_hashes_and_gates_verified": verified,
        "execution_bundle_count": len(registry.get("execution_bundles", [])),
        "operator_hold_preserved": registry.get("operator_hold_preserved") is True,
        "prompt_to_gate_manifest": prompt_to_gate_manifest,
        "errors": errors,
    }
    OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
