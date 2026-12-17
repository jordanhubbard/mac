#!/usr/bin/env python3
"""Stress-test the v324 trait ablation for lexical and shared-row artifacts.

Build-only diagnostic. It does not mutate datasets, train, serve, or open sealed
human-attribution artifacts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Sequence

ROOT = Path(__file__).resolve().parent
DEFAULT_ACCEPTED = ROOT / "dataset_v324_batch18_build_only.jsonl"
DEFAULT_REJECTED = ROOT / "dataset_v324_batch20_build_only.jsonl"
DEFAULT_OUTPUT = ROOT / "v324_trait_ablation_robustness.json"
DEFAULT_HANDOFF = ROOT.parent / "docs" / "v324-independent-validation-handoff.json"
INPUT_NAMES = {
    "accepted": "dataset_v324_batch18_build_only.jsonl",
    "rejected": "dataset_v324_batch20_build_only.jsonl",
}

GROUPS = {
    "precision": (
        "only",
        "cannot",
        "does not",
        "bounded",
        "isolate",
        "controlled",
        "specific",
        "precisely",
    ),
    "pruning": ("discard", "reject", "retire", "stop", "kill", "remove", "prune", "refuse"),
    "restraint": (
        "evidence",
        "justify",
        "support",
        "prove",
        "claim",
        "uncertain",
        "ambigu",
        "hypothesis",
    ),
}
DRY_WIT = (
    "theatre",
    "choreography",
    "decorative",
    "metastasizes",
    "corpse",
    "tempting",
    "elegant",
    "absurd",
    "amusing",
)
SLOGANS = (
    "sharp",
    "precise",
    "mischievous",
    "gpu iron",
    "style and substance",
    "sloppy thinking",
    "not rocky",
)


def assistant_text(row: dict) -> str:
    return "\n".join(
        str(m.get("content", "")) for m in row.get("messages", []) if m.get("role") == "assistant"
    )


def load(path: Path) -> list[str]:
    return [
        assistant_text(json.loads(line)) for line in path.read_text().splitlines() if line.strip()
    ]


def has(text: str, term: str) -> bool:
    return bool(re.search(r"\b" + re.escape(term) + r"\b", text, re.I))


def structural(text: str, groups: Mapping[str, Sequence[str]] = GROUPS) -> bool:
    return all(any(has(text, term) for term in terms) for terms in groups.values())


def rate(flags: list[bool]) -> float:
    return round(sum(flags) / len(flags), 4) if flags else 0.0


def cohort_stats(rows: list[str], indexes: list[int] | None = None) -> dict:
    selected = rows if indexes is None else [rows[i] for i in indexes]
    clean_wit = [text for text in selected if not any(has(text, term) for term in DRY_WIT)]
    clean_slogan = [text for text in selected if not any(has(text, term) for term in SLOGANS)]
    return {
        "rows": len(selected),
        "structural_rate": rate([structural(text) for text in selected]),
        "structural_rate_without_dry_wit": rate([structural(text) for text in clean_wit]),
        "structural_rate_without_slogans": rate([structural(text) for text in clean_slogan]),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accepted", type=Path, default=DEFAULT_ACCEPTED)
    parser.add_argument("--rejected", type=Path, default=DEFAULT_REJECTED)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--handoff", type=Path, default=DEFAULT_HANDOFF)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    handoff = json.loads(args.handoff.read_text())
    immutable_inputs = handoff.get("immutable_inputs", {})
    expected_sha256 = {key: immutable_inputs.get(name) for key, name in INPUT_NAMES.items()}
    if not all(expected_sha256.values()):
        raise SystemExit(f"handoff lacks immutable input hashes: {args.handoff}")
    actual_sha256 = {
        "accepted": hashlib.sha256(args.accepted.read_bytes()).hexdigest(),
        "rejected": hashlib.sha256(args.rejected.read_bytes()).hexdigest(),
    }
    if actual_sha256 != expected_sha256:
        raise SystemExit(
            f"source hash mismatch: expected {expected_sha256}, observed {actual_sha256}"
        )
    accepted = load(args.accepted)
    rejected = load(args.rejected)
    if len(accepted) != len(rejected):
        raise SystemExit("cohorts are not row-aligned")
    changed = [
        i for i, pair in enumerate(zip(accepted, rejected, strict=True)) if pair[0] != pair[1]
    ]
    unchanged = [i for i in range(len(accepted)) if i not in set(changed)]

    leave_one_out = {}
    for group, terms in GROUPS.items():
        for term in terms:
            variant = dict(GROUPS)
            variant[group] = tuple(t for t in terms if t != term)
            key = f"{group}:{term}"
            a = rate([structural(accepted[i], variant) for i in changed])
            r = rate([structural(rejected[i], variant) for i in changed])
            leave_one_out[key] = {"accepted": a, "rejected": r, "delta": round(a - r, 4)}

    group_term_counts = {}
    for cohort_name, rows in (("accepted", accepted), ("rejected", rejected)):
        group_term_counts[cohort_name] = {
            group: {term: sum(has(rows[i], term) for i in changed) for term in terms}
            for group, terms in GROUPS.items()
        }

    report = {
        "schema": "identity-adapter.v324-trait-ablation-robustness.v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_sha256": actual_sha256,
        "alignment": {
            "total_rows": len(accepted),
            "unchanged_rows": len(unchanged),
            "changed_rows": len(changed),
        },
        "all_rows": {"accepted": cohort_stats(accepted), "rejected": cohort_stats(rejected)},
        "changed_rows_only": {
            "accepted": cohort_stats(accepted, changed),
            "rejected": cohort_stats(rejected, changed),
        },
        "changed_row_marker_counts": group_term_counts,
        "changed_rows_leave_one_marker_out": leave_one_out,
        "assertions": {
            "has_changed_rows": bool(changed),
            "accepted_beats_rejected_on_changed_rows_without_dry_wit": cohort_stats(
                accepted, changed
            )["structural_rate_without_dry_wit"]
            > cohort_stats(rejected, changed)["structural_rate_without_dry_wit"],
            "accepted_beats_rejected_on_changed_rows_without_slogans": cohort_stats(
                accepted, changed
            )["structural_rate_without_slogans"]
            > cohort_stats(rejected, changed)["structural_rate_without_slogans"],
            "accepted_lead_survives_every_single_marker_removal": all(
                v["delta"] > 0 for v in leave_one_out.values()
            ),
        },
        "validation_eligibility": {
            "eligible_for_character_validation": False,
            "reason": "measure_features_overlap_the_corpus_construction_lexicon",
            "required_replacement": (
                "independently labeled held-out evidence with a preregistered "
                "non-lexical or blinded-human measure"
            ),
        },
        "interpretation_boundary": "This tests robustness of a lexical corpus proxy, not recognizability or human attribution.",
        "training_launched": False,
        "inference_launched": False,
    }
    report["verdict"] = "LEXICAL_PROXY_INELIGIBLE"
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
