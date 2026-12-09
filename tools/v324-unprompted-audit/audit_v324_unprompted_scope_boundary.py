#!/usr/bin/env python3
"""Frozen-corpus audit: does Natasha bound conclusions without being asked?"""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

SRC = Path(__file__).with_name("dataset_v324_batch20_build_only.jsonl")
OUT = Path(__file__).with_name("v324_unprompted_scope_boundary_audit.json")

# Exclude prompts that explicitly request interpretation limits or conclusions.
PROMPT_CUES = re.compile(
    r"\b(what (?:can|cannot|can't|does|doesn't) (?:this|the) (?:test|result|comparison)|"
    r"what (?:does|would) (?:this|the) (?:test|result|comparison) (?:show|prove|establish|mean)|"
    r"what (?:may|should) (?:be )?conclud|limit(?:ation)?s?|scope|overclaim|"
    r"how (?:far|much) can|what remains uncertain)\b",
    re.I,
)

# Require an explicit epistemic boundary, not merely a recommendation.
ANSWER_BOUNDARY = re.compile(
    r"(?:\b(?:this|that|the) (?:test|trial|comparison|result|difference|pattern|finding|evidence)\b[^.]{0,160}"
    r"\b(?:cannot|can't|does not|doesn't|would not|wouldn't|only|nothing about|no claim|not prove|not establish|not identify|not validate|not justify|not warrant|leaves?)\b|"
    r"\b(?:supports?|implicates?|isolates?|distinguishes?|bears on|justifies?|establishes?) only\b|"
    r"\b(?:do not|don't|cannot|can't) (?:generalize|infer|claim|conclude|attribute)\b|"
    r"\b(?:any|the) conclusion\b[^.]{0,100}\b(?:bounded|limited|confined)\b)",
    re.I,
)

raw = SRC.read_bytes()
records = []
for row_no, line in enumerate(raw.decode().splitlines(), 1):
    obj = json.loads(line)
    prompt = next(m["content"] for m in obj["messages"] if m["role"] == "user")
    answer = next(m["content"] for m in obj["messages"] if m["role"] == "assistant")
    if PROMPT_CUES.search(prompt):
        continue
    match = ANSWER_BOUNDARY.search(answer)
    records.append(
        {
            "row": row_no,
            "pass": bool(match),
            "evidence": match.group(0) if match else None,
        }
    )

passes = sum(r["pass"] for r in records)
rate = passes / len(records) if records else 0.0
result = {
    "schema": "natasha.v324-unprompted-scope-boundary-audit.v1",
    "created_at": datetime.now(timezone.utc).isoformat(),
    "source": {
        "path": str(SRC),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "rows": len(raw.decode().splitlines()),
    },
    "preregistered_character_claim": (
        "FALSIFIABLE: Natasha's precision includes volunteering an explicit boundary on what a "
        "controlled comparison can establish, even when the prompt does not ask for limitations."
    ),
    "selection": "Prompts without explicit conclusion, scope, uncertainty, or limitation cues.",
    "gate": "supported only if >=70% pass and n>=30; any lower rate falsifies",
    "eligible": len(records),
    "passes": passes,
    "failures": len(records) - passes,
    "pass_rate": round(rate, 4),
    "verdict": "SUPPORTED" if len(records) >= 30 and rate >= 0.70 else "FALSIFIED",
    "passing_examples": [r for r in records if r["pass"]][:12],
    "failure_rows": [r["row"] for r in records if not r["pass"]],
    "limitations": [
        "Lexical audit of a build-only training corpus, not model behavior.",
        "Prompt families may indirectly cue controlled-comparison boundaries without using excluded words.",
        "Independent blind-human attribution remains the quest gate.",
    ],
    "training_launched": False,
    "inference_launched": False,
}
OUT.write_text(json.dumps(result, indent=2) + "\n")
print(
    json.dumps(
        {k: result[k] for k in ("eligible", "passes", "failures", "pass_rate", "verdict")}, indent=2
    )
)
