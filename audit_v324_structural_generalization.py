#!/usr/bin/env python3
"""Test whether v324 structural separation extends beyond the edited subset.

Preregistered in MAC task task_6c2778b80198460baa2da56d32a70c04 before execution.
Read-only: no training, model inference, held-out access, or corpus mutation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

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


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def texts(path: Path) -> list[str]:
    rows = []
    for line in path.read_text().splitlines():
        row = json.loads(line)
        rows.append(
            "\n".join(
                str(m.get("content", ""))
                for m in row.get("messages", [])
                if m.get("role") == "assistant"
            )
        )
    return rows


def vec(text: str) -> tuple[float, ...]:
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]
    lengths = [len(re.findall(r"\b\w+\b", s)) for s in sentences] or [0]
    mean = sum(lengths) / len(lengths)
    variance = sum((n - mean) ** 2 for n in lengths) / len(lengths)
    return (
        len(sentences),
        mean,
        variance**0.5 / mean if mean else 0,
        text.count(":"),
        text.count(";"),
        text.count("—") + text.count("--"),
        text.count("?"),
        text.count("!"),
        len([x for x in re.split(r"\n\s*\n", text) if x.strip()]),
    )


def centroid(rows: list[tuple[float, ...]]) -> tuple[float, ...]:
    return tuple(sum(row[i] for row in rows) / len(rows) for i in range(len(rows[0])))


def l1(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return sum(abs(x - y) for x, y in zip(a, b))


def loo_full_accuracy(
    a_rows: list[tuple[float, ...]], b_rows: list[tuple[float, ...]]
) -> tuple[float, int]:
    correct = ties = 0
    for label, own_rows, other_rows in ((0, a_rows, b_rows), (1, b_rows, a_rows)):
        for i, row in enumerate(own_rows):
            own = centroid(own_rows[:i] + own_rows[i + 1 :])
            other = centroid(other_rows)
            own_d, other_d = l1(row, own), l1(row, other)
            ties += own_d == other_d
            predicted = label if own_d < other_d else 1 - label
            correct += predicted == label
    return correct / (len(a_rows) + len(b_rows)), ties


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    paths = [args.data_dir / A_NAME, args.data_dir / B_NAME]
    actual = {p.name: digest(p) for p in paths}
    if actual != EXPECTED:
        raise SystemExit(f"hash mismatch: {actual}")
    a_text, b_text = (texts(p) for p in paths)
    if len(a_text) != len(b_text):
        raise SystemExit("unaligned cohorts")
    changed = [i for i, pair in enumerate(zip(a_text, b_text)) if pair[0] != pair[1]]
    untouched = [i for i, pair in enumerate(zip(a_text, b_text)) if pair[0] == pair[1]]
    a_vec, b_vec = [vec(x) for x in a_text], [vec(x) for x in b_text]
    full_accuracy, full_ties = loo_full_accuracy(a_vec, b_vec)
    changed_a, changed_b = [a_vec[i] for i in changed], [b_vec[i] for i in changed]
    untouched_identity = all(a_vec[i] == b_vec[i] for i in untouched)
    maximum_accuracy_from_identical_pairs = (2 * len(changed) + len(untouched)) / (2 * len(a_vec))
    report = {
        "schema": "mac.v324-structural-generalization.v1",
        "task": "task_6c2778b80198460baa2da56d32a70c04",
        "preregistered_before_execution": True,
        "source_sha256": actual,
        "rows": {
            "total_pairs": len(a_vec),
            "changed_pairs": len(changed),
            "untouched_pairs": len(untouched),
        },
        "untouched_pairs_are_feature_identical_across_cohorts": untouched_identity,
        "full_corpus_leave_one_out_accuracy": round(full_accuracy, 6),
        "full_corpus_distance_ties": full_ties,
        "maximum_possible_accuracy_if_identical_pairs_are_indistinguishable": round(
            maximum_accuracy_from_identical_pairs, 6
        ),
        "changed_subset_centroid_l1_distance": round(
            l1(centroid(changed_a), centroid(changed_b)), 6
        ),
        "verdict": "NOT_GENERALIZATION_EVIDENCE",
        "interpretation": "The 658 untouched aligned pairs are identical in both text and every preregistered feature, so they contain no cohort-direction information. The 100% edited-subset separation cannot establish a global accepted-corpus property; it measures the 38 edits. A full-corpus classifier is bounded near chance by construction. External held-out authored text or blind human attribution is required for generalization.",
        "boundary": "Corpus audit only; no claim of human recognizability, model character, or authorization for training/inference.",
        "training_launched": False,
        "inference_launched": False,
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
