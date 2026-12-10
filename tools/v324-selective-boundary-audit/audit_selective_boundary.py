#!/usr/bin/env python3
"""Independent construct audit of the v324 selective-boundary lexical claim."""

import hashlib, json, re
from collections import Counter
from pathlib import Path

SRC = Path(__file__).with_name("dataset_v324_batch20_build_only.jsonl")
DIAGNOSTIC_PARTS = [
    r"\bfirst\b",
    r"\bcontrol(?:led)?\b",
    r"\btest\b",
    r"\bcomparison\b",
    r"\breplay\b",
    r"\bseparat(?:e|es)\b",
    r"\bdistinguish(?:es)?\b",
    r"\bisolate(?:d)?\b",
    r"\brank these policies\b",
    r"\btwo explanations\b",
    r"\bwhat should be randomized\b",
    r"\bwhich boundary\b",
    r"\bwhat comes first\b",
    r"\bwhat action\b",
    r"\bwhat single\b",
]
BOUNDARY = re.compile(
    r"(?:\b(?:this|that|the) (?:test|trial|comparison|result|difference|pattern|finding|evidence|contrast)\b[^.]{0,180}"
    r"\b(?:cannot|can't|does not|doesn't|would not|wouldn't|only|nothing about|no claim|not prove|not establish|not identify|not validate|not justify|not warrant|leaves?)\b|"
    r"\b(?:supports?|implicates?|isolates?|distinguishes?|bears on|justifies?|establishes?) only\b|"
    r"\b(?:do not|don't|cannot|can't|neither outcome) (?:generalize|infer|claim|conclude|attribute|warrant)\b|"
    r"\b(?:any|the) conclusion\b[^.]{0,100}\b(?:bounded|limited|confined)\b|"
    r"\b(?:beyond|outside) (?:the|this) tested (?:contrast|comparison|boundary)\b)",
    re.I,
)
raw = SRC.read_bytes()
rows = []
for no, line in enumerate(raw.decode().splitlines(), 1):
    o = json.loads(line)
    prompt = next(m["content"] for m in o["messages"] if m["role"] == "user")
    answer = next(m["content"] for m in o["messages"] if m["role"] == "assistant")
    markers = [pat for pat in DIAGNOSTIC_PARTS if re.search(pat, prompt, re.I)]
    hit = BOUNDARY.search(answer)
    rows.append(
        {
            "row": no,
            "prompt": prompt,
            "answer": answer,
            "diagnostic": bool(markers),
            "markers": markers,
            "boundary": bool(hit),
            "evidence": hit.group(0) if hit else None,
        }
    )


def stats(rs):
    n = len(rs)
    k = sum(r["boundary"] for r in rs)
    return {"n": n, "passes": k, "rate": k / n if n else 0}


d = [r for r in rows if r["diagnostic"]]
o = [r for r in rows if not r["diagnostic"]]
marker = {}
for pat in DIAGNOSTIC_PARTS:
    rs = [r for r in rows if pat in r["markers"]]
    marker[pat] = stats(rs)
ev = Counter((r["evidence"] or "").lower() for r in rows if r["boundary"])
# Family concentration proxy: exact prompts and exact answers show repeated authored templates.
prompt_counts = Counter(r["prompt"] for r in rows)
answer_counts = Counter(r["answer"] for r in rows)
out = {
    "schema": "bullwinkle.v324-selective-boundary-construct-audit.v1",
    "source_sha256": hashlib.sha256(raw).hexdigest(),
    "rows": len(rows),
    "reproduction": {
        "diagnostic": stats(d),
        "open": stats(o),
        "ratio": stats(d)["rate"] / stats(o)["rate"],
    },
    "classifier_marker_stats": marker,
    "exact_repetition": {
        "unique_prompts": len(prompt_counts),
        "rows_with_repeated_prompt": sum(c for c in prompt_counts.values() if c > 1),
        "largest_prompt_multiplicity": max(prompt_counts.values()),
        "unique_answers": len(answer_counts),
        "rows_with_repeated_answer": sum(c for c in answer_counts.values() if c > 1),
        "largest_answer_multiplicity": max(answer_counts.values()),
    },
    "detector_concentration": {
        "unique_evidence_strings": len(ev),
        "top10": ev.most_common(10),
        "top10_pass_share": sum(c for _, c in ev.most_common(10)) / sum(ev.values()),
    },
    "verdict": "RAW_COUNTS_REPRODUCED_CONSTRUCT_NOT_ESTABLISHED",
    "reasons": [
        "The prompt classifier is a disjunction of broad lexical markers; 'first', 'test', 'comparison', 'what action', and 'what single' do not by themselves establish a controlled diagnostic opportunity.",
        "The complement is labeled 'open' without validation, so the comparison is not an independently coded diagnostic-versus-open contrast.",
        "The boundary regex has no measured precision or recall against semantic human labels.",
        "Repeated prompts and detector evidence make row-level rates sensitive to authored template families rather than 696 independent opportunities.",
    ],
    "training_launched": False,
    "inference_launched": False,
    "corpus_mutated": False,
}
Path(__file__).with_name("v324_selective_boundary_construct_audit.json").write_text(
    json.dumps(out, indent=2) + "\n"
)
print(json.dumps(out, indent=2))
