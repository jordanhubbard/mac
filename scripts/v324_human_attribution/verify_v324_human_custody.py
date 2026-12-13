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
import importlib.util
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONTRACT = ROOT / "blind_attribution" / "blind_attr_v324_human_preregistered.json"
PROMPTS = ROOT / "blind_attribution" / "blind_attr_v324_human_frozen_prompts.json"
REQUIRED_SCHEMA = "natasha.v324-human-custody-receipt.v1"
KEY_COMMITMENT_SCHEMA = "natasha.v324-answer-key-commitment.v1"
ENROLLMENT_SCHEMA = "natasha.v324-custodian-enrollment.v1"
WITNESS_SCHEMA = "natasha.v324-key-commitment-witness.v1"
WITNESS_ENROLLMENT_SCHEMA = "natasha.v324-witness-enrollment.v1"
TRUST_ROOTS_SCHEMA = "natasha.v324-custody-trust-roots.v1"
TRUST_ROOTS = ROOT / "v324_custody_trust_roots.json"


def _load_time_attestation_module():
    module_path = Path(__file__).resolve().parent / "verify_v324_time_attestation.py"
    spec = importlib.util.spec_from_file_location("v324_time_attestation", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load v324 time-attestation verifier")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Externally frozen digests: computing a receipt against whatever files happen to
# be present is not custody. These constants make coordinated local substitution
# of the protocol and prompt packet fail before any signature is considered.
FROZEN_CONTRACT_SHA256 = "0df26eb7ef743b55d60855b5b47ccdae71d2e3624922b6574c9c98ac26e2d0ea"
FROZEN_PROMPTS_SHA256 = "07505df59e6a8ae53c0273126bdec58e8f99902a9f3dab086f755a667f4a0efd"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return parsed


def require_pinned_enrollment(
    role: str, identity: str, enrollment_path: Path, supplied_digest: str
) -> None:
    actual_digest = sha256(enrollment_path)
    if actual_digest != supplied_digest:
        raise ValueError(f"{role} enrollment does not match the supplied digest")
    roots = json.loads(TRUST_ROOTS.read_text())
    if roots.get("schema") != TRUST_ROOTS_SCHEMA:
        raise ValueError("unsupported custody trust-roots schema")
    pinned_digest = roots.get("enrollments", {}).get(f"{role}:{identity}")
    if not pinned_digest or actual_digest != pinned_digest:
        raise ValueError(f"{role} enrollment does not match the pinned trust root")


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
    witness_path: Path,
    witness_signature: Path,
    witness_public_key: Path,
    witness_enrollment_path: Path,
    expected_witness_enrollment_sha256: str,
    time_attestation_path: Path,
    time_attestation_signature: Path,
    time_authority_public_key: Path,
    time_authority_enrollment_path: Path,
    expected_time_authority_enrollment_sha256: str,
) -> dict:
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
    require_pinned_enrollment(
        "custodian", expected_custodian_id, enrollment_path, expected_enrollment_sha256
    )
    if sha256(CONTRACT) != FROZEN_CONTRACT_SHA256:
        raise ValueError("local contract does not match the externally frozen protocol digest")
    if sha256(PROMPTS) != FROZEN_PROMPTS_SHA256:
        raise ValueError("local prompt packet does not match the externally frozen prompt digest")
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
    if key_commitment.get("custodian_id") != expected_custodian_id:
        raise ValueError(
            "answer-key commitment custodian_id does not match the out-of-band enrollment"
        )
    if key_commitment.get("keys_sha256") != expected["keys_sha256"]:
        raise ValueError("answer-key commitment does not bind the supplied keys")
    for field in ("contract_sha256", "prompt_packet_sha256"):
        if key_commitment.get(field) != expected[field]:
            raise ValueError(f"answer-key commitment does not bind the frozen {field}")
    verify_signature(public_key, canonical_document(key_commitment), key_commitment_signature)
    commitment_digest = sha256(key_commitment_path)
    if receipt.get("key_commitment_sha256") != commitment_digest:
        raise ValueError("custody receipt does not bind the signed answer-key commitment")

    # The custodian cannot establish its own chronology. Require a separately
    # enrolled witness to attest that it observed this exact commitment before
    # either rater committed. This converts caller-supplied time ordering into
    # an independently anchored latest-possible existence time.
    witness_enrollment = json.loads(witness_enrollment_path.read_text())
    if witness_enrollment.get("schema") != WITNESS_ENROLLMENT_SCHEMA:
        raise ValueError("unsupported witness enrollment schema")
    witness_id = str(witness_enrollment.get("witness_id", "")).strip()
    witness_key_sha256 = str(witness_enrollment.get("public_key_sha256", "")).strip()
    if not witness_id or len(witness_key_sha256) != 64:
        raise ValueError("witness enrollment must bind an ID and SHA-256 public-key fingerprint")
    if witness_id == expected_custodian_id:
        raise ValueError("chronology witness must be independent of the custodian")
    if witness_key_sha256 == expected_public_key_sha256:
        raise ValueError("chronology witness must use a public key independent of the custodian")
    if (
        witness_enrollment.get("status") != "active"
        or witness_enrollment.get("revoked_at") is not None
    ):
        raise ValueError("chronology witness enrollment is not active or has been revoked")
    witness_enrolled_at = parse_time(witness_enrollment.get("enrolled_at", ""))
    witness_not_after_raw = witness_enrollment.get("not_after")
    witness_not_after = parse_time(witness_not_after_raw) if witness_not_after_raw else None
    if sha256(witness_public_key) != witness_key_sha256:
        raise ValueError("witness public key does not match the enrolled fingerprint")
    require_pinned_enrollment(
        "witness",
        witness_id,
        witness_enrollment_path,
        expected_witness_enrollment_sha256,
    )
    witness = json.loads(witness_path.read_text())
    if witness.get("schema") != WITNESS_SCHEMA or witness.get("witness_id") != witness_id:
        raise ValueError("unsupported or wrongly identified chronology witness statement")
    if witness.get("key_commitment_sha256") != commitment_digest:
        raise ValueError("chronology witness does not bind the signed answer-key commitment")
    for field in ("contract_sha256", "prompt_packet_sha256"):
        if witness.get(field) != expected[field]:
            raise ValueError(f"chronology witness does not bind the frozen {field}")
    witnessed_at = parse_time(witness.get("observed_at", ""))
    if witnessed_at < witness_enrolled_at:
        raise ValueError("chronology witness observation predates witness enrollment")
    if witness_not_after is not None and witnessed_at > witness_not_after:
        raise ValueError("chronology witness enrollment expired before observation")
    verify_signature(witness_public_key, canonical_document(witness), witness_signature)

    # A witness controlled by the local experiment can still backdate its own
    # observation. Require a third, independently enrolled time authority to
    # attest the exact answer-key commitment. Re-run that verifier here rather
    # than trusting a caller-supplied "verified" JSON label.
    time_enrollment = json.loads(time_authority_enrollment_path.read_text())
    time_authority_id = str(time_enrollment.get("authority_id", "")).strip()
    time_module = _load_time_attestation_module()
    time_result = time_module.verify(
        time_attestation_path,
        time_attestation_signature,
        time_authority_public_key,
        time_authority_enrollment_path,
        expected_time_authority_enrollment_sha256,
        key_commitment_path,
        {expected_custodian_id, witness_id},
        {expected_public_key_sha256, witness_key_sha256},
    )
    if receipt.get("time_attestation_sha256") != time_result["attestation_sha256"]:
        raise ValueError("custody receipt does not bind the verified external time attestation")
    if receipt.get("time_authority_id") != time_result["authority_id"]:
        raise ValueError("custody receipt does not bind the verified time authority identity")
    require_pinned_enrollment(
        "time_authority",
        time_authority_id,
        time_authority_enrollment_path,
        expected_time_authority_enrollment_sha256,
    )
    externally_observed_at = parse_time(time_result["observed_at"])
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
    if not isinstance(commits, list) or not all(isinstance(c, dict) for c in commits):
        raise ValueError("rater commitments must be a list of objects")
    commitment_rater_ids = [c.get("rater_id") for c in commits]
    if not all(
        isinstance(rater_id, str) and rater_id and rater_id == rater_id.strip()
        for rater_id in commitment_rater_ids
    ):
        raise ValueError("every custody commitment must use a non-empty canonical rater_id")
    if len(commits) != 2 or len(set(commitment_rater_ids)) != 2:
        raise ValueError("exactly two distinct rater commitments are required")
    ratings = json.loads(ratings_path.read_text())
    raters = ratings.get("raters", []) if isinstance(ratings, dict) else []
    if not isinstance(raters, list) or not all(isinstance(r, dict) for r in raters):
        raise ValueError("ratings must contain a list of rater objects")
    rating_rater_ids = [r.get("rater_id") for r in raters]
    if not all(
        isinstance(rater_id, str) and rater_id and rater_id == rater_id.strip()
        for rater_id in rating_rater_ids
    ):
        raise ValueError("every supplied rating must use a non-empty canonical rater_id")
    rating_ids = set(rating_rater_ids)
    commitment_ids = set(commitment_rater_ids)
    if len(raters) != 2 or len(rating_ids) != 2 or commitment_ids != rating_ids:
        raise ValueError("custody commitments must name exactly the two supplied raters")
    rating_commit_times = {r.get("rater_id"): r.get("committed_at") for r in raters}
    opened = parse_time(receipt.get("keys_opened_at", ""))
    receipt_signed = parse_time(receipt.get("signed_at", ""))
    key_committed = parse_time(key_commitment.get("committed_at", ""))
    if externally_observed_at < key_committed:
        raise ValueError(
            "external time authority cannot observe the key commitment before its claimed creation"
        )
    if key_committed < enrolled_at:
        raise ValueError("answer-key commitment predates custodian enrollment")
    if not_after is not None and opened > not_after:
        raise ValueError("custodian enrollment expired before key opening")
    if receipt_signed < opened:
        raise ValueError("custody receipt cannot be signed before answer keys are opened")
    if not_after is not None and receipt_signed > not_after:
        raise ValueError("custodian enrollment expired before custody receipt signing")
    if key_committed >= opened:
        raise ValueError("answer keys must be committed before they are opened")
    if witnessed_at < key_committed:
        raise ValueError(
            "chronology witness cannot observe a commitment before its claimed creation"
        )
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
        if witnessed_at >= parse_time(committed_at):
            raise ValueError(
                "chronology witness must observe the commitment before every rater commits"
            )
        if externally_observed_at >= parse_time(committed_at):
            raise ValueError(
                "external time authority must observe the key commitment before every rater commits"
            )
    verify_signature(public_key, canonical_receipt(receipt), signature_path)
    return {
        "schema": "natasha.v324-human-custody-verification.v1",
        "status": "CUSTODY_VERIFIED",
        # This is the independent verifier execution time, not a claim about when
        # custody occurred. The release boundary authenticates it by requiring the
        # independently enrolled verifier to sign this complete result.
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "custodian_id": receipt["custodian_id"],
        "enrollment_sha256": sha256(enrollment_path),
        "public_key_sha256": sha256(public_key),
        "key_commitment_sha256": commitment_digest,
        "witness_statement_sha256": sha256(witness_path),
        "witness_enrollment_sha256": sha256(witness_enrollment_path),
        "time_attestation_sha256": time_result["attestation_sha256"],
        "time_authority_id": time_result["authority_id"],
        "time_authority_enrollment_sha256": time_result["enrollment_sha256"],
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
    parser.add_argument("--expected-enrollment-sha256", required=True)
    parser.add_argument("--witness", type=Path, required=True)
    parser.add_argument("--witness-signature", type=Path, required=True)
    parser.add_argument("--witness-public-key", type=Path, required=True)
    parser.add_argument("--witness-enrollment", type=Path, required=True)
    parser.add_argument("--expected-witness-enrollment-sha256", required=True)
    parser.add_argument("--time-attestation", type=Path, required=True)
    parser.add_argument("--time-attestation-signature", type=Path, required=True)
    parser.add_argument("--time-authority-public-key", type=Path, required=True)
    parser.add_argument("--time-authority-enrollment", type=Path, required=True)
    parser.add_argument("--expected-time-authority-enrollment-sha256", required=True)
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
        args.expected_enrollment_sha256,
        args.witness,
        args.witness_signature,
        args.witness_public_key,
        args.witness_enrollment,
        args.expected_witness_enrollment_sha256,
        args.time_attestation,
        args.time_attestation_signature,
        args.time_authority_public_key,
        args.time_authority_enrollment,
        args.expected_time_authority_enrollment_sha256,
    )
    rendered = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered)
    print(rendered, end="")


if __name__ == "__main__":
    main()
