#!/usr/bin/env python3
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANUAL = Path(__file__).with_name("v324-decision-first-manual-adjudication-source.json")
ORIGINAL = Path(__file__).with_name("v324-decision-first-audit-source.json")
LABELS = Path(__file__).with_name("independent_labels.json")
EXPECTED_MANUAL_SHA256 = "f2658d7c0caf99bbc4b55045d1458e8769805e54b10e6653287c38d415a7effe"
EXPECTED_ORIGINAL_SHA256 = "2e47437e39bda37d3374f55a02ef652ae50d9ed01f36410df21f7f98a8dee689"
EXPECTED_LABELS_SHA256 = "f2ee37a94fad860726ed59324736d6c802bbf61575949305c505c36e03616594"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    assert digest(MANUAL) == EXPECTED_MANUAL_SHA256
    assert digest(ORIGINAL) == EXPECTED_ORIGINAL_SHA256
    assert digest(LABELS) == EXPECTED_LABELS_SHA256
    manual = json.loads(MANUAL.read_text())
    original = json.loads(ORIGINAL.read_text())
    labels = json.loads(LABELS.read_text())["labels"]
    negatives = [r for r in original["rows"] if not r["pass"]]
    assert len(original["rows"]) == 116
    assert sum(r["pass"] for r in original["rows"]) == 60
    assert len(negatives) == len(manual["rows"]) == len(labels) == 56
    assert (
        [r["line"] for r in negatives]
        == [r["line"] for r in manual["rows"]]
        == [r["line"] for r in labels]
    )
    assert all(
        a["first_sentence"] == b["first_sentence"] for a, b in zip(negatives, manual["rows"])
    )
    independent = {r["line"]: r["semantic_action_first"] for r in labels}
    author = {r["line"]: r["semantic_action_first"] for r in manual["rows"]}
    agreements = sum(independent[k] == author[k] for k in independent)
    independent_passes = sum(independent.values())
    duplicate_counts = Counter(r["first_sentence"] for r in manual["rows"])
    repeated_rows = sum(n for n in duplicate_counts.values() if n > 1)
    result = {
        "schema": "mac.v324-decision-first-independent-review.v1",
        "source_sha256": {
            "labels": digest(LABELS),
            "manual": digest(MANUAL),
            "original": digest(ORIGINAL),
        },
        "scope_verified": True,
        "original_n": 116,
        "original_lexical_passes": 60,
        "lexical_negatives_reviewed": 56,
        "author_semantic_passes": sum(author.values()),
        "independent_semantic_passes": independent_passes,
        "independent_semantic_rate": independent_passes / len(independent),
        "agreement_n": agreements,
        "agreement_rate": agreements / len(independent),
        "preregistered_80_percent_gate_passed": independent_passes / len(independent) >= 0.8,
        "naive_combined_passes": 60 + independent_passes,
        "naive_combined_rate": (60 + independent_passes) / 116,
        "repeated_first_sentence_rows": repeated_rows,
        "unique_first_sentences": len(duplicate_counts),
        "inference_boundary": "The 56 lexical negatives were independently reviewed, but the 60 lexical positives were not semantically adjudicated. Therefore 104/116 is not a fully validated semantic prevalence estimate.",
    }
    out = ROOT / "docs/v324-decision-first-independent-review.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
