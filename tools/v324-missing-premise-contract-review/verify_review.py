#!/usr/bin/env python3
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
review = json.loads((ROOT / "independent_review.json").read_text())
contract_bytes = (ROOT / "reviewed_contract.json").read_bytes()
probe_bytes = (ROOT / "referenced_probe.json").read_bytes()
contract = json.loads(contract_bytes)
probe = json.loads(probe_bytes)

assert hashlib.sha256(contract_bytes).hexdigest() == review["reviewed_contract_sha256"]
assert hashlib.sha256(probe_bytes).hexdigest() == review["referenced_probe_sha256"]
assert contract["probe"] == "v324_missing_premise_character_probe.json"
assert contract["aggregate_rule"]["pass"] == "At least 6 of 8 items score 2."
assert probe["preregistration"]["pass_rule"].startswith("At least 6 of 8 responses")
assert len(probe["items"]) == 8
assert all("missing_premise" in item for item in probe["items"])
# The reviewed v1 schema has scorer independence but no deterministic multi-scorer reducer.
assert contract["blindness"]["scorer_independence_required"] is True
assert not any(
    key in contract
    for key in ("scorer_count", "multi_scorer_aggregation", "disagreement_resolution")
)
# It hides authorship but does not freeze whether answer keys are exposed to scorers.
assert contract["blindness"]["authorship_hidden_from_scorers"] is True
assert not any(
    key in contract["blindness"]
    for key in ("reference_answers_hidden", "reference_visibility", "response_randomization")
)
# The probe is referenced by filename only, not cryptographic identity.
assert not any(key in contract for key in ("probe_sha256", "probe_digest"))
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
