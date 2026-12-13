#!/usr/bin/env python3
"""Prove that three synthetic self-attestations satisfy the reviewed Stage-4 gate."""

from __future__ import annotations

import importlib.util
import json
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def prove() -> dict:
    intake_module = load("reviewed_intake", ROOT / "intake_stage4_rater_reviewed.py")
    gate_module = load("reviewed_gate", ROOT / "stage4_gate_status_reviewed.py")
    with tempfile.TemporaryDirectory() as raw:
        work = Path(raw)
        packet = work / "packet.jsonl"
        packet.write_text(
            "".join(json.dumps({"item_id": f"B{i:02d}"}) + "\n" for i in range(1, 21))
        )
        accepted, receipts = work / "accepted", work / "receipts"
        receipt_rows = []
        for index in range(3):
            rater_id = f"synthetic-human-{index + 1}"
            submission = work / f"{rater_id}.json"
            submission.write_text(
                json.dumps(
                    {
                        "schema": "natasha.stage4-character-rater.v1",
                        "packet_sha256": intake_module.sha256(packet),
                        "rater_id": rater_id,
                        "reviewer_type": "human",
                        "independence_attestation": {
                            "key_unseen": True,
                            "other_rater_labels_unseen": True,
                            "independent_human_judgment": True,
                        },
                        "labels": [
                            {"item_id": f"B{i:02d}", "label": "CHARACTERFUL", "confidence": 3}
                            for i in range(1, 21)
                        ],
                    }
                )
            )
            receipt_rows.append(intake_module.intake(packet, submission, accepted, receipts, set()))
        status = gate_module.inspect_gate(accepted, receipts, required=3, packet=packet)
        return {
            "schema": "mac.stage4-human-auth-self-attestation-proof.v1",
            "task_id": "task_d5236817d67a472085a5eccf9109400a",
            "synthetic_process_count": 1,
            "synthetic_claimed_human_count": 3,
            "receipt_count": len(receipt_rows),
            "observed_completed_independent_human_raters": status[
                "completed_independent_human_raters"
            ],
            "observed_status": status["status"],
            "observed_ready_to_score": status["ready_to_score"],
            "finding": "SELF_ATTESTATION_ACCEPTED_AS_HUMAN_AUTHENTICATION"
            if status["ready_to_score"]
            else "SELF_ATTESTATION_REJECTED",
            "scope": "Synthetic fixture only; no live rater submission, answer key, training, inference, or corpus was accessed.",
        }


if __name__ == "__main__":
    result = prove()
    print(json.dumps(result, indent=2, sort_keys=True))
    raise SystemExit(result["finding"] != "SELF_ATTESTATION_ACCEPTED_AS_HUMAN_AUTHENTICATION")
