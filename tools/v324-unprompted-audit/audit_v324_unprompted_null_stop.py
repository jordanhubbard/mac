#!/usr/bin/env python3
"""Frozen-corpus audit: does Natasha add null-result stop rules unprompted?"""

import hashlib, json, re
from datetime import datetime, timezone
from pathlib import Path

SRC = Path(__file__).with_name("dataset_v324_batch20_build_only.jsonl")
OUT = Path(__file__).with_name("v324_unprompted_null_stop_audit.json")
PROMPT_CUES = re.compile(
    r"\b(stop|stopping|halt|abandon|drop|reject|null|no difference|if nothing|if no|without change|unchanged|end(?:ing)? (?:the|this) (?:test|inquiry|diagnosis))\b",
    re.I,
)
ANSWER_RULES = re.compile(
    r"\b(if|when|absent|without|unless|whereas|while)\b[^.]{0,180}\b(no|none|nothing|same|similar|equal|equivalent|match(?:ing)?|unchanged|indistinguishable|parity|agree(?:ment)?|fails? to|does not|cannot)\b[^.]{0,180}\b(stop|end|abandon|drop|reject|withdraw|set aside|forgo|defer|avoid|make no|no (?:lasting|permanent|operating|production)|leave .* unchanged|defeat|unsupported|unproven|close)\b",
    re.I,
)

raw = SRC.read_bytes()
rows = []
for i, line in enumerate(raw.decode().splitlines(), 1):
    obj = json.loads(line)
    msgs = obj["messages"]
    prompt = next(m["content"] for m in msgs if m["role"] == "user")
    answer = next(m["content"] for m in msgs if m["role"] == "assistant")
    if not PROMPT_CUES.search(prompt):
        m = ANSWER_RULES.search(answer)
        rows.append({"row": i, "pass": bool(m), "evidence": m.group(0) if m else None})
passes = sum(r["pass"] for r in rows)
result = {
    "schema": "natasha.v324-unprompted-null-stop-audit.v1",
    "created_at": datetime.now(timezone.utc).isoformat(),
    "source": {
        "path": str(SRC),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "rows": len(raw.decode().splitlines()),
    },
    "preregistered_character_claim": "When a bounded comparison returns null, Natasha states a stopping or non-intervention rule even when the prompt supplies no null-result or stopping cue.",
    "selection": "Prompts with no lexical stop/null/no-difference cue.",
    "gate": "supported only if >=90% pass and n>=30; any lower rate falsifies",
    "eligible": len(rows),
    "passes": passes,
    "failures": len(rows) - passes,
    "pass_rate": round(passes / len(rows), 4) if rows else None,
    "verdict": "SUPPORTED" if len(rows) >= 30 and passes / len(rows) >= 0.90 else "FALSIFIED",
    "passing_examples": [r for r in rows if r["pass"]][:10],
    "failure_rows": [r["row"] for r in rows if not r["pass"]],
    "limitations": [
        "Lexical audit of a build-only training corpus, not model behavior.",
        "Corpus authorship and template structure can induce the result.",
        "Independent blind-human attribution remains the quest gate.",
    ],
}
OUT.write_text(json.dumps(result, indent=2) + "\n")
print(
    json.dumps(
        {k: result[k] for k in ["eligible", "passes", "failures", "pass_rate", "verdict"]}, indent=2
    )
)
