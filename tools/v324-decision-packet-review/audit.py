#!/usr/bin/env python3
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "source-packet.json"
EXPECTED_SHA256 = "cf16225fcfa5bbd6b51ec1f6903690adf12b6430276c1f8e71b55e54dff40fe3"


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def main() -> None:
    raw = SOURCE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == EXPECTED_SHA256
    packet = json.loads(raw)
    items = packet["items"]
    assert len(items) == packet["design"]["n"] == 24
    ids = [item["item_id"] for item in items]
    assert len(ids) == len(set(ids))

    sentences = Counter(norm(item["candidate_first_sentence"]) for item in items)
    prompts = Counter(norm(item["prompt"]) for item in items)
    repeated_sentence_groups = sorted(
        ({"count": count, "text": text} for text, count in sentences.items() if count > 1),
        key=lambda value: (-value["count"], value["text"]),
    )
    repeated_prompt_groups = sorted(
        ({"count": count, "text": text} for text, count in prompts.items() if count > 1),
        key=lambda value: (-value["count"], value["text"]),
    )
    source_keys = [set(source) for source in packet["sources"]]
    row_linkage_present = all(
        any(key in item for key in ("source_row_id", "source_index", "source_item_id"))
        for item in items
    )
    hidden_stratum_manifest_present = any(
        key in packet for key in ("sealed_manifest", "commitment", "stratum_hashes")
    )
    randomization_algorithm_present = all(
        key in packet["design"]
        for key in ("randomization_algorithm", "randomization_version", "source_order_hash")
    )
    result = {
        "schema": "mac.v324-decision-packet-design-review.v1",
        "source_sha256": EXPECTED_SHA256,
        "source_schema_sha256": hashlib.sha256(packet["schema"].encode()).hexdigest(),
        "n": len(items),
        "unique_item_ids": len(set(ids)),
        "unique_candidate_first_sentences": len(sentences),
        "rows_in_repeated_sentence_groups": sum(count for count in sentences.values() if count > 1),
        "repeated_sentence_groups": repeated_sentence_groups,
        "unique_prompts": len(prompts),
        "rows_in_repeated_prompt_groups": sum(count for count in prompts.values() if count > 1),
        "repeated_prompt_groups": repeated_prompt_groups,
        "source_entries_have_only_path_and_sha256": all(
            keys == {"path", "sha256"} for keys in source_keys
        ),
        "row_linkage_present": row_linkage_present,
        "hidden_stratum_manifest_present": hidden_stratum_manifest_present,
        "randomization_replay_spec_present": randomization_algorithm_present,
        "claimed_failure_items": packet["design"]["failure_items"],
        "claimed_control_items": packet["design"]["matched_control_items"],
        "claimed_matching": packet["design"]["matching"],
        "minimum_independent_raters": packet["design"]["minimum_independent_raters"],
        "fleiss_kappa_identifiable_after_ratings": packet["design"]["minimum_independent_raters"]
        >= 3,
        "verdict": "not_auditable_as_a_matched_case_control_packet",
        "inference_boundary": (
            "The public packet is usable for blind per-item labeling, but it carries no "
            "row-level source linkage or concealed stratum commitment, so an independent "
            "reviewer cannot verify the claimed 12 failure / 12 matched-control construction "
            "without receiving class-revealing upstream material. The randomization seed is "
            "also insufficient for replay without an algorithm, version, and source-order hash."
        ),
    }
    out = Path("docs/v324-decision-packet-design-review.json")
    rendered = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if "--check" in __import__("sys").argv:
        assert out.read_text() == rendered
    else:
        out.write_text(rendered)
    print(rendered, end="")


if __name__ == "__main__":
    main()
