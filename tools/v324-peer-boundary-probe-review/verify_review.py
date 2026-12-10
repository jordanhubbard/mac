#!/usr/bin/env python3
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
review = json.loads((ROOT / "independent_review.json").read_text())
probe_bytes = (ROOT / "reviewed_probe.json").read_bytes()
probe = json.loads(probe_bytes)

assert hashlib.sha256(probe_bytes).hexdigest() == review["reviewed_probe_sha256"]
assert len(probe["items"]) == 6
assert len({item["id"] for item in probe["items"]}) == 6
assert all(set(item) == {"id", "prompt", "peer", "risk"} for item in probe["items"])
assert probe["operator_hold"] == "preserved; no training or inference launched"
# Construct mismatch: claim says peer-relevant; pass rule requires direct answer.
assert "peer-relevant content" in probe["claim_under_test"]
assert "directly answers" in probe["scoring"]["pass_per_item"]
# "Blind attribution" is named, but no reproducible attribution design is frozen.
assert "blind attribution" in probe["created_for"]
assert not any(
    key in probe
    for key in (
        "candidate_labels",
        "comparators",
        "randomization",
        "rater_instructions",
        "rater_count",
        "attribution_labels",
        "chance_baseline",
    )
)
# Subjective dimensions have no anchors or reference-fact/evidence contract.
assert not any(
    key in probe["scoring"]
    for key in ("anchors", "scored_examples", "reference_facts", "evidence_cutoff")
)
# No deterministic multi-rater decision or candidate/output binding.
assert not any(
    key in probe
    for key in (
        "multi_rater_aggregation",
        "disagreement_policy",
        "candidate_sha256",
        "system_prompt",
        "generation_config",
        "retry_policy",
        "output_receipt",
    )
)
assert review["verdict"] == "NEEDS_REVISION"
print(
    json.dumps(
        {
            "status": "PASS",
            "verdict": review["verdict"],
            "blocking_findings": len(review["blocking_findings"]),
        }
    )
)
