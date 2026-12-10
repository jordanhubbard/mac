#!/usr/bin/env python3
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).parent
REVIEWED_SOURCE = ROOT / "accepted_packet.json"
CANONICAL_SOURCE = ROOT.parents[1] / "docs/investigations/v324-marker-free-pruning-challenge.json"
OUT = ROOT / "independent_review.json"
EXPECTED_REVIEWED_SHA256 = "3dcae7bd1bef32738c76bc16c3f77ab3c50f52f2bbde375360f4e67d9c51f1d6"
EXPECTED_CANONICAL_SHA256 = "490cb63ac9d632f283c5c83a51c1d5c74b43a56b9b64e6831410f01285175b06"
ALLOWED_METADATA_DRIFT = {
    ("independence", "author"),
}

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


def _flatten(value, prefix=()):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _flatten(child, (*prefix, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _flatten(child, (*prefix, index))
    else:
        yield prefix, value


def _semantic_differences(reviewed, canonical):
    reviewed_flat = dict(_flatten(reviewed))
    canonical_flat = dict(_flatten(canonical))
    reviewed_threshold = reviewed_flat.pop(("scoring", "natasha_pass_min"), None)
    canonical_threshold = canonical_flat.pop(("scoring", "candidate_pass_min"), None)
    differences = []
    if reviewed_threshold != canonical_threshold:
        differences.append(("scoring", "pass_min"))
    for path in sorted(set(reviewed_flat) | set(canonical_flat), key=str):
        if (
            reviewed_flat.get(path) != canonical_flat.get(path)
            and path not in ALLOWED_METADATA_DRIFT
        ):
            differences.append(path)
    return differences


def main():
    raw = REVIEWED_SOURCE.read_bytes()
    canonical_raw = CANONICAL_SOURCE.read_bytes()
    packet = json.loads(raw)
    canonical_packet = json.loads(canonical_raw)
    semantic_differences = _semantic_differences(packet, canonical_packet)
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
            "expected_sha256": EXPECTED_REVIEWED_SHA256,
            "hash_match": hashlib.sha256(raw).hexdigest() == EXPECTED_REVIEWED_SHA256,
            "canonical_sha256": hashlib.sha256(canonical_raw).hexdigest(),
            "expected_canonical_sha256": EXPECTED_CANONICAL_SHA256,
            "canonical_hash_match": hashlib.sha256(canonical_raw).hexdigest()
            == EXPECTED_CANONICAL_SHA256,
            "canonical_semantic_differences": [list(path) for path in semantic_differences],
            "canonical_diff_is_metadata_only": not semantic_differences,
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
