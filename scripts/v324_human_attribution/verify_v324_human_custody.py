#!/usr/bin/env python3
"""Verify external custody before accepting a v324 human-attribution result.

This does not infer that a rater is human. It verifies that a named custodian,
whose public key was enrolled out of band, signed a receipt binding the exact
ratings, answer keys, frozen protocol, and key-opening chronology. The scorer
may run only after this verifier returns CUSTODY_VERIFIED.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONTRACT = ROOT / "blind_attribution" / "blind_attr_v324_human_preregistered.json"
PROMPTS = ROOT / "blind_attribution" / "blind_attr_v324_human_frozen_prompts.json"
REQUIRED_SCHEMA = "natasha.v324-human-custody-receipt.v1"
KEY_COMMITMENT_SCHEMA = "natasha.v324-answer-key-commitment.v1"
ENROLLMENT_SCHEMA = "natasha.v324-custodian-enrollment.v1"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return parsed


def canonical_receipt(receipt: dict) -> bytes:
    unsigned = {k: v for k, v in receipt.items() if k != "signature"}
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode()


def verify_signature(public_key: Path, message: bytes, signature: Path) -> None:
    with tempfile.NamedTemporaryFile() as message_file:
        message_file.write(message)
        message_file.flush()
        proc = subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-verify",
                "-rawin",
                "-pubin",
                "-inkey",
                str(public_key),
                "-sigfile",
                str(signature),
                "-in",
                message_file.name,
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
    if proc.returncode != 0 or "Signature Verified Successfully" not in proc.stdout:
        raise ValueError("custody signature is invalid")


def canonical_document(document: dict) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode()


def verify(
    receipt_path: Path,
    signature_path: Path,
    public_key: Path,
    ratings_path: Path,
    keys_path: Path,
    key_commitment_path: Path,
    key_commitment_signature: Path,
    enrollment_path: Path,
    expected_enrollment_sha256: str,
) -> dict:
    if sha256(enrollment_path) != expected_enrollment_sha256:
        raise ValueError("enrollment artifact does not match the out-of-band enrolled digest")
    enrollment = json.loads(enrollment_path.read_text())
    if enrollment.get("schema") != ENROLLMENT_SCHEMA:
        raise ValueError("unsupported custodian enrollment schema")
    expected_custodian_id = str(enrollment.get("custodian_id", "")).strip()
    expected_public_key_sha256 = str(enrollment.get("public_key_sha256", "")).strip()
    if not expected_custodian_id or len(expected_public_key_sha256) != 64:
        raise ValueError("enrollment must bind a custodian ID and SHA-256 public-key fingerprint")
    if enrollment.get("status") != "active" or enrollment.get("revoked_at") is not None:
        raise ValueError("custodian enrollment is not active or has been revoked")
    enrolled_at = parse_time(enrollment.get("enrolled_at", ""))
    not_after_raw = enrollment.get("not_after")
    not_after = parse_time(not_after_raw) if not_after_raw else None
    if sha256(public_key) != expected_public_key_sha256:
        raise ValueError("public key does not match the out-of-band enrolled fingerprint")
    receipt = json.loads(receipt_path.read_text())
    if receipt.get("schema") != REQUIRED_SCHEMA:
        raise ValueError("unsupported custody receipt schema")
    if not str(receipt.get("custodian_id", "")).strip():
        raise ValueError("custodian_id is required")
    if receipt.get("custodian_id") != expected_custodian_id:
        raise ValueError("custodian_id does not match the out-of-band enrollment")
    expected = {
        "ratings_sha256": sha256(ratings_path),
        "keys_sha256": sha256(keys_path),
        "contract_sha256": sha256(CONTRACT),
        "prompt_packet_sha256": sha256(PROMPTS),
    }
    for field, value in expected.items():
        if receipt.get(field) != value:
            raise ValueError(f"{field} does not bind the supplied artifact")
    key_commitment = json.loads(key_commitment_path.read_text())
    if key_commitment.get("schema") != KEY_COMMITMENT_SCHEMA:
        raise ValueError("unsupported answer-key commitment schema")
    if key_commitment.get("keys_sha256") != expected["keys_sha256"]:
        raise ValueError("answer-key commitment does not bind the supplied keys")
    verify_signature(public_key, canonical_document(key_commitment), key_commitment_signature)
    commitment_digest = sha256(key_commitment_path)
    if receipt.get("key_commitment_sha256") != commitment_digest:
        raise ValueError("custody receipt does not bind the signed answer-key commitment")
    if receipt.get("human_identity_verification_method") not in {
        "in_person",
        "live_video",
        "known_operator_account",
    }:
        raise ValueError("an allowed out-of-band human identity check is required")
    if receipt.get("independent_contact_sessions") is not True:
        raise ValueError("independent_contact_sessions must be true")
    if receipt.get("raters_had_no_answer_key_access") is not True:
        raise ValueError("raters_had_no_answer_key_access must be true")
    commits = receipt.get("rater_commitments", [])
    if len(commits) != 2 or len({c.get("rater_id") for c in commits}) != 2:
        raise ValueError("exactly two distinct rater commitments are required")
    ratings = json.loads(ratings_path.read_text())
    raters = ratings.get("raters", []) if isinstance(ratings, dict) else []

    def canonical_rater_id(entry: object) -> str:
        if not isinstance(entry, dict):
            raise ValueError("each rater identity must be an object")
        value = entry.get("rater_id")
        if not isinstance(value, str) or not value or value != value.strip():
            raise ValueError("each rater_id must be a non-empty canonical string")
        return value

    rating_ids = {canonical_rater_id(r) for r in raters}
    commitment_ids = {canonical_rater_id(c) for c in commits}
    if len(raters) != 2 or len(rating_ids) != 2 or commitment_ids != rating_ids:
        raise ValueError("custody commitments must name exactly the two supplied raters")
    rating_commit_times = {r.get("rater_id"): r.get("committed_at") for r in raters}
    opened = parse_time(receipt.get("keys_opened_at", ""))
    key_committed = parse_time(key_commitment.get("committed_at", ""))
    if key_committed < enrolled_at:
        raise ValueError("answer-key commitment predates custodian enrollment")
    if not_after is not None and opened > not_after:
        raise ValueError("custodian enrollment expired before key opening")
    if key_committed >= opened:
        raise ValueError("answer keys must be committed before they are opened")
    for commitment in commits:
        if commitment.get("ratings_sha256") != expected["ratings_sha256"]:
            raise ValueError("each rater commitment must bind the supplied ratings snapshot")
        committed_at = commitment.get("committed_at", "")
        if committed_at != rating_commit_times.get(commitment.get("rater_id")):
            raise ValueError("custody commitment time must match the supplied rater commitment")
        if parse_time(committed_at) >= opened:
            raise ValueError("every rater must commit before answer keys are opened")
        if key_committed >= parse_time(committed_at):
            raise ValueError("answer-key commitment must predate every rater commitment")
    verify_signature(public_key, canonical_receipt(receipt), signature_path)
    return {
        "schema": "natasha.v324-human-custody-verification.v1",
        "status": "CUSTODY_VERIFIED",
        "custodian_id": receipt["custodian_id"],
        "enrollment_sha256": sha256(enrollment_path),
        "public_key_sha256": sha256(public_key),
        "key_commitment_sha256": commitment_digest,
        **expected,
        "interpretation": (
            "A trusted enrolled custodian cryptographically bound the exact artifacts and "
            "attested the human/independence/blinding chronology. This verifies custody, not "
            "the attribution score itself."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--signature", type=Path, required=True)
    parser.add_argument("--public-key", type=Path, required=True)
    parser.add_argument("--ratings", type=Path, required=True)
    parser.add_argument("--keys", type=Path, required=True)
    parser.add_argument("--key-commitment", type=Path, required=True)
    parser.add_argument("--key-commitment-signature", type=Path, required=True)
    parser.add_argument("--enrollment", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = verify(
        args.receipt,
        args.signature,
        args.public_key,
        args.ratings,
        args.keys,
        args.key_commitment,
        args.key_commitment_signature,
        args.enrollment,
        os.environ.get("V324_CUSTODIAN_ENROLLMENT_SHA256", ""),
    )
    rendered = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered)
    print(rendered, end="")


if __name__ == "__main__":
    main()
