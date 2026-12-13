#!/usr/bin/env python3
"""Validate a Stage-4 human submission without opening the answer key."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "natasha.stage4-character-rater.v1"
LABELS = {"CHARACTERFUL", "GENERIC"}
ATTESTATIONS = {"key_unseen", "other_rater_labels_unseen", "independent_human_judgment"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def intake(
    packet: Path, submission: Path, accepted: Path, receipts: Path, existing_raters: set[str]
) -> dict:
    packet_rows = [json.loads(line) for line in packet.read_text().splitlines() if line.strip()]
    expected_ids = [row["item_id"] for row in packet_rows]
    if not expected_ids or len(expected_ids) != len(set(expected_ids)):
        raise ValueError("packet IDs must be non-empty and unique")
    data = json.loads(submission.read_text())
    if data.get("schema") != SCHEMA:
        raise ValueError("wrong schema")
    packet_hash = sha256(packet)
    if data.get("packet_sha256") != packet_hash:
        raise ValueError("packet_sha256 mismatch")
    rater_id = data.get("rater_id")
    if not isinstance(rater_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", rater_id):
        raise ValueError("rater_id must use 1..80 safe characters")
    if rater_id.startswith("REPLACE_"):
        raise ValueError("replace placeholder rater_id")
    if rater_id in existing_raters:
        raise ValueError("duplicate rater_id")
    # Stage 4 measures human recognition.  Agent-produced labels may be useful
    # diagnostics, but admitting them here would silently change the claim.
    if data.get("reviewer_type") != "human":
        raise ValueError("reviewer_type must be exactly 'human'")
    att = data.get("independence_attestation")
    if (
        not isinstance(att, dict)
        or set(att) != ATTESTATIONS
        or not all(att.get(k) is True for k in ATTESTATIONS)
    ):
        raise ValueError("all independence attestations must be exactly true")
    rows = data.get("labels")
    if not isinstance(rows, list) or len(rows) != len(expected_ids):
        raise ValueError("labels must cover every packet item exactly once")
    observed = set()
    for row in rows:
        item_id = row.get("item_id") if isinstance(row, dict) else None
        confidence = row.get("confidence") if isinstance(row, dict) else None
        if item_id not in expected_ids or item_id in observed:
            raise ValueError("invalid or duplicate item_id")
        if row.get("label") not in LABELS:
            raise ValueError(f"{item_id}: invalid label")
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, int)
            or not 1 <= confidence <= 5
        ):
            raise ValueError(f"{item_id}: confidence must be integer 1..5")
        observed.add(item_id)
    accepted.mkdir(parents=True, exist_ok=True)
    frozen_submission = accepted / f"{rater_id}.json"
    if frozen_submission.exists():
        raise ValueError("frozen submission already exists for rater_id")
    receipts.mkdir(parents=True, exist_ok=True)
    target = receipts / f"{rater_id}.receipt.json"
    if target.exists():
        raise ValueError("receipt already exists for rater_id")
    # Freeze the validated bytes before emitting a receipt. Exclusive creation
    # prevents a later run from silently replacing a human judgment.
    fd = os.open(frozen_submission, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(submission.read_bytes())
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        frozen_submission.unlink(missing_ok=True)
        raise
    receipt = {
        "schema": "natasha.stage4-rater-intake-receipt.v1",
        "packet_sha256": packet_hash,
        "submission_sha256": sha256(frozen_submission),
        "frozen_submission": str(frozen_submission),
        "rater_id": rater_id,
        "reviewer_type": "human",
        "item_count": len(expected_ids),
        "attestations_valid": True,
        "key_opened": False,
        "accepted_at": datetime.now(timezone.utc).isoformat(),
    }
    receipt_bytes = (json.dumps(receipt, indent=2) + "\n").encode()
    try:
        receipt_fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(receipt_fd, "wb") as handle:
                handle.write(receipt_bytes)
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            target.unlink(missing_ok=True)
            raise
    except Exception:
        # Acceptance is one transaction: never leave an unreceipted frozen
        # judgment that the scorer cannot authenticate later.
        frozen_submission.unlink(missing_ok=True)
        raise
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--submission", type=Path, required=True)
    parser.add_argument("--accepted", type=Path, required=True)
    parser.add_argument("--receipts", type=Path, required=True)
    parser.add_argument("--existing-rater", action="append", default=[])
    args = parser.parse_args()
    print(
        json.dumps(
            intake(
                args.packet, args.submission, args.accepted, args.receipts, set(args.existing_rater)
            ),
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
