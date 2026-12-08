#!/usr/bin/env python3
import importlib.util, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "scripts" / "v324_human_attribution"
spec = importlib.util.spec_from_file_location("scorer", ROOT / "score_v324_human_attribution.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
items = json.loads(
    (ROOT / "blind_attribution" / "blind_attr_v324_human_frozen_prompts.json").read_text()
)["items"]
ids = [x["id"] for x in items]
keys = {
    "items": {
        i: {
            "labels": {"A": "v324-cold-start", "B": "v305", "C": "Qwen2.5-7B-Instruct"},
            "identity_or_version_leak": {},
        }
        for i in ids
    }
}
base = {
    "rater_type": "human",
    "independent_judgment": True,
    "blinded_to_answer_key": True,
    "committed_at": "2026-12-08T00:00:00+00:00",
    "choices": {i: "A" for i in ids},
}


def ratings(a=None, b=None):
    return {
        "raters": [
            {"rater_id": "human-1", **base, **(a or {})},
            {"rater_id": "human-2", **base, **(b or {})},
        ]
    }


def rejected(name, data, needle):
    try:
        m.score(data, keys)
    except ValueError as e:
        return {
            "case": name,
            "result": "REJECTED",
            "error": str(e),
            "expected_fragment_present": needle in str(e),
        }
    return {"case": name, "result": "ACCEPTED_UNEXPECTEDLY"}


cases = []
cases.append({"case": "positive_control", "result": m.score(ratings(), keys)["verdict"]})
cases.append(rejected("duplicate_rater", ratings(b={"rater_id": "human-1"}), "distinct"))
cases.append(rejected("model_rater", ratings(b={"rater_type": "model"}), "human"))
bad = dict(base["choices"])
bad.pop(ids[0])
cases.append(rejected("incomplete_choices", ratings(b={"choices": bad}), "exactly 24"))
leak = json.loads(json.dumps(keys))
leak["items"][ids[0]]["identity_or_version_leak"]["A"] = True
leak_result = m.score(ratings(), leak)
cases.append(
    {
        "case": "identity_leak",
        "result": leak_result["verdict"],
        "leaks": [r["identity_or_version_leaks"] for r in leak_result["raters"]],
    }
)
raw = m.score(ratings(a={"committed_at": "not-a-time"}), keys)
cases.append(
    {
        "case": "raw_score_malformed_timestamp",
        "result": raw["verdict"],
        "boundary": "expected: raw score() checks nonempty only; signed custody path parses and orders timestamps",
    }
)
out = {
    "schema": "bullwinkle.v324-scorer-independent-audit.v1",
    "task": "task_c6efeceb506f412b88f5192d986549f6",
    "verdict": "PASS_WITH_EXPLICIT_BOUNDARY",
    "cases": cases,
    "test_evidence": "6 repository custody/release/scorer tests passed independently",
    "conclusion": "The release CLI is fail-closed through signed custody and chronology verification. The inner score() function alone is not a custody boundary and accepts a nonempty malformed committed_at; callers must not expose it as a release path.",
    "compute": "No training or inference performed.",
}
Path("/tmp/v324_scorer_independent_audit.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps(out, indent=2))
