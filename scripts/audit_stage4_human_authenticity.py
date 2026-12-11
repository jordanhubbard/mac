#!/usr/bin/env python3
"""Reproduce the Stage-4 self-asserted-human authenticity counterexample.

This is a no-compute audit fixture. It uses an exact copy of the gate observer
that was live on the worker when the finding was made; it never opens a key or
touches accepted production submissions.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "tests" / "fixtures" / "stage4_gate_status_v1.py"


def load_observer(source: Path):
    spec = importlib.util.spec_from_file_location("stage4_gate_status_audit_fixture", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load observer fixture: {source}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(source: Path = DEFAULT_SOURCE) -> dict:
    observer = load_observer(source)
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        accepted, receipts = root / "accepted", root / "receipts"
        accepted.mkdir()
        receipts.mkdir()
        packet = root / "packet.jsonl"
        packet.write_text(
            "".join(json.dumps({"item_id": f"item_{index:03d}"}) + "\n" for index in range(20))
        )
        packet_sha = hashlib.sha256(packet.read_bytes()).hexdigest()
        for rater_id in ("invented_a", "invented_b", "invented_c"):
            submission = accepted / f"{rater_id}.json"
            submission.write_text(
                json.dumps(
                    {
                        "schema": "natasha.stage4-character-rater.v1",
                        "rater_id": rater_id,
                        "reviewer_type": "human",
                        "packet_sha256": packet_sha,
                        "independence_attestation": {
                            "key_unseen": True,
                            "other_rater_labels_unseen": True,
                            "independent_human_judgment": True,
                        },
                        "labels": [
                            {
                                "item_id": f"item_{index:03d}",
                                "label": "GENERIC",
                                "confidence": 3,
                            }
                            for index in range(20)
                        ],
                    }
                )
            )
            receipt = {
                "schema": "natasha.stage4-rater-intake-receipt.v1",
                "rater_id": rater_id,
                "reviewer_type": "human",
                "attestations_valid": True,
                "key_opened": False,
                "packet_sha256": packet_sha,
                "item_count": 20,
                "frozen_submission": str(submission),
                "submission_sha256": hashlib.sha256(submission.read_bytes()).hexdigest(),
            }
            (receipts / f"{rater_id}.receipt.json").write_text(json.dumps(receipt))
        result = observer.inspect_gate(accepted, receipts, required=3, packet=packet)
    result.pop("checked_at", None)
    return {
        "schema": "mac.stage4-human-authenticity-counterexample.v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "observer_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "actual_external_human_participants": 0,
        "observed": result,
        "finding": (
            "Three locally self-authored identities satisfy READY_TO_SCORE; the observer "
            "checks internal consistency but not human identity or independence."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = run(args.source)
    rendered = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered)
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
