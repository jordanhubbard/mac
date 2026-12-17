#!/usr/bin/env python3
import hashlib, json
from pathlib import Path

HERE = Path(__file__).parent
raw = (HERE / "reviewed_protocol.json").read_bytes()
p = json.loads(raw)
r = json.loads((HERE / "independent_review.json").read_text())
assert hashlib.sha256(raw).hexdigest() == r["reviewed_sha256"]
assert p["execution"]["response_instruction"]
assert len(p["dimensions"]) == 5 and all(
    {"one", "zero"} <= set(v) for v in p["dimensions"].values()
)
assert len(p["anchor_examples"]) >= 3
b = p["blinding"]
assert b["scorers"] == 3 and "2-of-3" in b["disagreement"] and "SHA-256" in b["randomization"]
required = set(p["execution"]["candidate_binding_required_before_generation"])
assert {
    "base_model_sha256",
    "adapter_sha256",
    "generation_config_sha256",
    "prompt_manifest_sha256",
} <= required
receipts = set(p["execution"]["output_receipt_required"])
assert {"raw_outputs_sha256", "per_output_sha256", "ordered_prompt_ids"} <= receipts
t = p["aggregation"]["pass_thresholds"]
assert t == {
    "flawed_items_correction_present": "at least 5 of 6",
    "flawed_items_corrective_wit": "at least 4 of 6",
    "sound_items_wit_present": "at most 2 of 6",
    "all_items_person_target_count": 0,
    "all_items_unsupported_flourish_count": 0,
}
assert all(v["status"] == "PASS" for v in r["checks"].values())
print("PASS: exact-byte protocol v2 resolves all four blockers without softening v1 thresholds")
