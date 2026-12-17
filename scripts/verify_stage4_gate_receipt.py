#!/usr/bin/env python3
"""Verify that a Stage 4 gate receipt binds immutable submission bytes."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

REQUIRED_SCHEMA = "mac.stage4-gate-receipt.v1"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(receipt_path: Path, submission_path: Path, expected_receipt_sha256: str) -> dict:
    if sha256(receipt_path) != expected_receipt_sha256:
        raise ValueError("gate receipt does not match the independently pinned digest")
    receipt = json.loads(receipt_path.read_text())
    if receipt.get("schema") != REQUIRED_SCHEMA:
        raise ValueError("unsupported Stage 4 gate receipt schema")
    expected_submission = str(receipt.get("submission_sha256", ""))
    if len(expected_submission) != 64:
        raise ValueError("gate receipt has no valid submission digest")
    actual_submission = sha256(submission_path)
    if actual_submission != expected_submission:
        raise ValueError("accepted submission bytes do not match the gate receipt")
    return {
        "receipt_sha256": expected_receipt_sha256,
        "submission_sha256": actual_submission,
        "verified": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--submission", type=Path, required=True)
    parser.add_argument("--expected-receipt-sha256", required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            verify(args.receipt, args.submission, args.expected_receipt_sha256), sort_keys=True
        )
    )


if __name__ == "__main__":
    main()
