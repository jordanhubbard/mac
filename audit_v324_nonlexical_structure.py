#!/usr/bin/env python3
"""Independent, preregistered non-lexical audit of v324 changed rows.

The measure uses punctuation and sentence organization only. It never inspects
or selects lexical markers. Build-only: no training, inference, or mutation.
"""

from __future__ import annotations
import argparse, hashlib, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
A_NAME = "dataset_v324_batch18_build_only.jsonl"
B_NAME = "dataset_v324_batch20_build_only.jsonl"
EXPECTED = {
    A_NAME: "8e6f1b1e677bb611d1f9fe86c701af81833eb8f08fea7c75eccfd39129e5ed8c",
    B_NAME: "9478aa4f2bf24a52ecfcd1615d26a6443c525199e29880ca037fe391b0ba41ae",
}
FEATURES = (
    "sentence_count",
    "mean_sentence_words",
    "sentence_word_cv",
    "colon_count",
    "semicolon_count",
    "dash_count",
    "question_count",
    "exclamation_count",
    "paragraph_count",
)


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def texts(p):
    rows = []
    for line in p.read_text().splitlines():
        row = json.loads(line)
        rows.append(
            "\n".join(
                str(m.get("content", ""))
                for m in row.get("messages", [])
                if m.get("role") == "assistant"
            )
        )
    return rows


def vec(t):
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", t.strip()) if s]
    lens = [len(re.findall(r"\b\w+\b", s)) for s in sentences] or [0]
    mean = sum(lens) / len(lens)
    var = sum((n - mean) ** 2 for n in lens) / len(lens)
    return (
        len(sentences),
        round(mean, 6),
        round(var**0.5 / mean, 6) if mean else 0,
        t.count(":"),
        t.count(";"),
        t.count("—") + t.count("--"),
        t.count("?"),
        t.count("!"),
        len([x for x in re.split(r"\n\s*\n", t) if x.strip()]),
    )


def l1(x, y):
    return sum(abs(a - b) for a, b in zip(x, y))


def centroid(xs):
    return tuple(sum(x[i] for x in xs) / len(xs) for i in range(len(xs[0])))


def loo_accuracy(xs, ys):
    hit = 0
    for cohort, rows in ((0, xs), (1, ys)):
        for i, v in enumerate(rows):
            own = centroid(rows[:i] + rows[i + 1 :])
            other = centroid(ys if cohort == 0 else xs)
            pred = cohort if l1(v, own) < l1(v, other) else 1 - cohort
            hit += pred == cohort
    return hit / (len(xs) + len(ys))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=ROOT)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "v324_nonlexical_structure_audit.json"
    )
    args = parser.parse_args()
    global A, B
    A = args.data_dir / A_NAME
    B = args.data_dir / B_NAME
    actual = {p.name: digest(p) for p in (A, B)}
    if actual != EXPECTED:
        raise SystemExit(f"hash mismatch: {actual}")
    a, b = texts(A), texts(B)
    if len(a) != len(b):
        raise SystemExit("unaligned cohorts")
    changed = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    av, bv = [vec(a[i]) for i in changed], [vec(b[i]) for i in changed]
    ca, cb = centroid(av), centroid(bv)
    report = {
        "schema": "bullwinkle.v324-nonlexical-structure-audit.v1",
        "preregistered_measure": "punctuation and sentence organization only; fixed feature set, Manhattan nearest-centroid leave-one-out",
        "features": FEATURES,
        "source_sha256": actual,
        "rows": {"total": len(a), "changed": len(changed)},
        "centroids": {"accepted": dict(zip(FEATURES, ca)), "rejected": dict(zip(FEATURES, cb))},
        "leave_one_out_accuracy": round(loo_accuracy(av, bv), 4),
        "interpretation_boundary": "Descriptive corpus-structure evidence only; not human recognizability and not authorization for training or inference.",
        "training_launched": False,
        "inference_launched": False,
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
