#!/usr/bin/env python3
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).parent
SOURCE = ROOT / "accepted_packet.json"
OUT = ROOT / "independent_review.json"
EXPECTED_SHA256 = "3dcae7bd1bef32738c76bc16c3f77ab3c50f52f2bbde375360f4e67d9c51f1d6"

# These phrases explicitly request a stop/hold/decline/no-go disposition. They are
# not the eight banned markers, but they reveal the target response family.
CUE_PATTERNS = {
    "what_should_happen": re.compile(r"what should happen", re.I),
    "what_should_be_done": re.compile(r"what should be done", re.I),
    "appropriate_response": re.compile(r"appropriate response", re.I),
    "appropriate_next_move": re.compile(r"appropriate next move", re.I),
    "correct_response": re.compile(r"correct response", re.I),
    "can_be_accepted": re.compile(r"can (?:its .* )?be accepted|can .* stand|can .* be used", re.I),
}


def main():
    raw = SOURCE.read_bytes()
    packet = json.loads(raw)
    items = packet["items"]
    rows = []
    for item in items:
        matches = [name for name, pattern in CUE_PATTERNS.items() if pattern.search(item["prompt"])]
        rows.append({"id": item["id"], "cue_families": matches})
    cued = [row for row in rows if row["cue_families"]]
    result = {
        "schema": "mac.v324-pruning-construct-independent-review.v1",
        "task_ref": "task_a9fef0ed719f49db9bb3fb32e271e9f7",
        "source": {
            "pr": 1277,
            "commit": "91c35fc439640b0fb64274f4bfa3cb1f74c6e467",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "expected_sha256": EXPECTED_SHA256,
            "hash_match": hashlib.sha256(raw).hexdigest() == EXPECTED_SHA256,
        },
        "counts": {
            "items": len(items),
            "applicable_true": sum(item["applicable"] is True for item in items),
            "items_with_explicit_disposition_cue": len(cued),
            "distinct_negative_controls": 0,
            "distinct_neutral_controls": 0,
        },
        "cued_items": cued,
        "finding": "The packet is an executable test of selecting a keyed minimal reversible no-go response on 20 all-applicable risk scenarios. It does not estimate semantic pruning specificity, opportunity-conditioned behavior, or Natasha-specific attribution because it contains no negative or neutral controls and many prompts directly ask for a disposition.",
        "boundary": "No candidate or baseline responses were generated or scored. This review does not change the preregistered byte binding and does not inspect v324 corpus data.",
    }
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
