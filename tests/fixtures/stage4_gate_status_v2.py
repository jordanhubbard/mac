#!/usr/bin/env python3
"""Inspect the sealed Stage-4 human-review gate without opening its key."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

SUBMISSION_SCHEMA = "natasha.stage4-character-rater.v1"
RECEIPT_SCHEMA = "natasha.stage4-rater-intake-receipt.v1"
LABELS = {"CHARACTERFUL", "GENERIC"}
ATTESTATIONS = {"key_unseen", "other_rater_labels_unseen", "independent_human_judgment"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect_gate(accepted: Path, receipts: Path, required: int = 3, packet: Path | None = None) -> dict:
    if required < 1:
        raise ValueError("required human rater count must be positive")
    missing = [str(path) for path in (accepted, receipts) if not path.is_dir()]
    if packet is not None and not packet.is_file():
        missing.append(str(packet))
    if missing:
        raise FileNotFoundError(
            "gate input paths do not exist: " + ", ".join(missing)
        )
    packet_hash = sha256(packet) if packet is not None else None
    packet_item_count = None
    packet_item_ids = None
    if packet is not None:
        packet_rows = [json.loads(line) for line in packet.read_text().splitlines() if line.strip()]
        packet_item_count = len(packet_rows)
        packet_item_ids = [row.get("item_id") for row in packet_rows]
        if (
            not packet_item_ids
            or any(not isinstance(item_id, str) or not item_id for item_id in packet_item_ids)
            or len(packet_item_ids) != len(set(packet_item_ids))
        ):
            raise ValueError("packet IDs must be non-empty and unique")
    accepted_files = {p.stem: p for p in accepted.glob("*.json")}
    receipt_files = {
        p.name.removesuffix(".receipt.json"): p
        for p in receipts.glob("*.receipt.json")
    }
    valid: list[str] = []
    invalid: list[dict[str, str]] = []

    for rater_id, submission_path in sorted(accepted_files.items()):
        receipt_path = receipt_files.get(rater_id)
        if receipt_path is None:
            invalid.append({"rater_id": rater_id, "reason": "missing_receipt"})
            continue
        try:
            submission = json.loads(submission_path.read_text())
            receipt = json.loads(receipt_path.read_text())
        except (OSError, json.JSONDecodeError):
            invalid.append({"rater_id": rater_id, "reason": "unreadable_json"})
            continue
        attestations = submission.get("independence_attestation")
        labels = submission.get("labels")
        label_ids = (
            [row.get("item_id") for row in labels]
            if isinstance(labels, list) and all(isinstance(row, dict) for row in labels)
            else []
        )
        submission_content_valid = (
            isinstance(attestations, dict)
            and set(attestations) == ATTESTATIONS
            and all(attestations.get(name) is True for name in ATTESTATIONS)
            and isinstance(labels, list)
            and len(labels) == packet_item_count
            and packet_item_ids is not None
            and len(label_ids) == len(set(label_ids))
            and set(label_ids) == set(packet_item_ids)
            and all(row.get("label") in LABELS for row in labels)
            and all(
                not isinstance(row.get("confidence"), bool)
                and isinstance(row.get("confidence"), int)
                and 1 <= row.get("confidence") <= 5
                for row in labels
            )
        )
        checks = (
            submission.get("schema") == SUBMISSION_SCHEMA,
            submission.get("rater_id") == rater_id,
            submission.get("reviewer_type") == "human",
            receipt.get("schema") == RECEIPT_SCHEMA,
            receipt.get("rater_id") == rater_id,
            receipt.get("reviewer_type") == "human",
            receipt.get("attestations_valid") is True,
            receipt.get("key_opened") is False,
            packet_hash is None or submission.get("packet_sha256") == packet_hash,
            packet_hash is None or receipt.get("packet_sha256") == packet_hash,
            packet_item_count is None or receipt.get("item_count") == packet_item_count,
            receipt.get("frozen_submission") == str(submission_path),
            isinstance(receipt.get("submission_sha256"), str),
            receipt.get("submission_sha256") == sha256(submission_path),
            submission_content_valid,
        )
        if all(checks):
            valid.append(rater_id)
        else:
            invalid.append({"rater_id": rater_id, "reason": "authentication_mismatch"})

    for rater_id in sorted(set(receipt_files) - set(accepted_files)):
        invalid.append({"rater_id": rater_id, "reason": "missing_frozen_submission"})

    completed = len(valid)
    ready = completed >= required and not invalid
    return {
        "schema": "natasha.stage4-gate-status.v1",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "required_independent_human_raters": required,
        "completed_independent_human_raters": completed,
        "valid_rater_ids": valid,
        "invalid_entries": invalid,
        "ready_to_score": ready,
        "status": "READY_TO_SCORE" if ready else "BLOCKED_NEEDS_HUMANS",
        "key_opened": False,
        "packet_sha256": packet_hash,
        "packet_item_count": packet_item_count,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--accepted", type=Path, required=True)
    parser.add_argument("--receipts", type=Path, required=True)
    parser.add_argument("--packet", type=Path)
    parser.add_argument("--required", type=int, default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = inspect_gate(args.accepted, args.receipts, args.required, args.packet)
    rendered = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered)
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
