#!/usr/bin/env python3
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "source-audit.json"
EXPECTED_SHA256 = "9adb87c4bfb9d58a3026cda428df2db4850365888168ae4332ded3fa4a72744a"
# Independently reviewed rows whose prompts are plainly factual, instructional, or
# topic-opinion requests rather than personal/self-descriptive questions.
NONPERSONAL_ROWS = {35, 52, 62, 82, 134, 212, 285, 330, 386, 507, 631}


def norm(text: str) -> str:
    return " ".join(text.lower().split())


def main() -> None:
    raw = SOURCE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == EXPECTED_SHA256
    source = json.loads(raw)
    rows = source["rows"]
    prompts = Counter(norm(row["prompt"]) for row in rows)
    repeated = {text: count for text, count in prompts.items() if count > 1}
    assert len(rows) == 51
    assert sum(bool(row["pass"]) for row in rows) == 51
    assert all(row["pass"] == (not row["hedge_marker"]) for row in rows)
    assert all(row["direct_marker"] == row["pass"] for row in rows)
    found_nonpersonal = sorted(row["row"] for row in rows if row["row"] in NONPERSONAL_ROWS)
    assert found_nonpersonal == sorted(NONPERSONAL_ROWS)
    result = {
        "schema": "mac.v324-personal-directness-independent-audit.v1",
        "source_sha256": EXPECTED_SHA256,
        "source_corpus_sha256": source["source"]["sha256"],
        "reported_passed": 51,
        "reported_total": 51,
        "reported_rate": 1.0,
        "pass_is_exactly_not_hedge": True,
        "distinct_prompts": len(prompts),
        "repeated_prompt_rows": sum(count for count in prompts.values() if count > 1),
        "repeated_prompt_groups": repeated,
        "plainly_nonpersonal_selected_rows": found_nonpersonal,
        "plainly_nonpersonal_selected_count": len(found_nonpersonal),
        "plainly_nonpersonal_selected_rate": len(found_nonpersonal) / len(rows),
        "selection_recall_auditable_from_artifact": False,
        "own_voice_measured": False,
        "verdict": "supports_absence_of_listed_hedges_only",
        "inference_boundary": (
            "The 51/51 result is reproducible from the published selected-row artifact, but "
            "pass is defined exactly as absence of seven listed hedge-opening families. The "
            "instrument does not measure subject-specific voice or semantic directness. The "
            "selection regex also admits at least 11 plainly factual, instructional, or topic-"
            "opinion prompts, and the artifact omits unselected rows, so selection recall cannot "
            "be independently checked."
        ),
    }
    out = Path("docs/v324-personal-directness-independent-audit.json")
    rendered = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if "--check" in __import__("sys").argv:
        assert out.read_text() == rendered
    else:
        out.write_text(rendered)
    print(rendered, end="")


if __name__ == "__main__":
    main()
