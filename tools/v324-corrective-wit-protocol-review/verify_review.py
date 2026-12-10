#!/usr/bin/env python3
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
review = json.loads((ROOT / "independent_review.json").read_text())
protocol_bytes = (ROOT / "reviewed_protocol.json").read_bytes()
protocol = json.loads(protocol_bytes)

assert hashlib.sha256(protocol_bytes).hexdigest() == review["reviewed_protocol_sha256"]
assert protocol["status"] == "prospective_only"
assert protocol["protocol"]["blind_scoring"] is True
assert len(protocol["matched_pairs"]) == 6
assert all(set(pair) == {"id", "topic", "flawed", "sound"} for pair in protocol["matched_pairs"])
# The reviewed protocol freezes assertions but no executable response instruction.
assert not any(
    key in protocol for key in ("system_prompt", "response_instruction", "prompt_template")
)
# Dimension names exist, but no operational definitions or examples do.
assert isinstance(protocol["protocol"]["dimensions"], list)
assert not any(
    key in protocol["protocol"]
    for key in ("dimension_definitions", "scoring_anchors", "scored_examples")
)
# Blindness is asserted without a reproducible scorer or presentation contract.
assert not any(
    key in protocol["protocol"]
    for key in (
        "scorer_count",
        "response_randomization",
        "reference_visibility",
        "disagreement_resolution",
        "multi_scorer_aggregation",
    )
)
# No candidate or generation identity is bound.
assert not any(
    key in protocol
    for key in ("model_sha256", "adapter_sha256", "generation_config", "output_receipt")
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
