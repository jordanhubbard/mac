#!/usr/bin/env python3
"""Verify an independently enrolled time authority's v324 artifact attestation.

This establishes an authenticated external time claim, not absolute wall-clock truth.
The authority must be independent of the custodian and chronology witness; callers
bind the returned attestation digest into the release manifest/custody receipt.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ATTESTATION_SCHEMA = "natasha.v324-time-attestation.v1"
ENROLLMENT_SCHEMA = "natasha.v324-time-authority-enrollment.v1"
MAX_FUTURE_CLOCK_SKEW = timedelta(minutes=5)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return parsed


def canonical(document: dict) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode()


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
        raise ValueError("time-authority signature is invalid")


def verify(
    attestation_path: Path,
    signature_path: Path,
    public_key: Path,
    enrollment_path: Path,
    expected_enrollment_sha256: str,
    subject_path: Path,
    forbidden_principals: set[str],
    forbidden_public_key_sha256: set[str] | None = None,
    trusted_now: datetime | None = None,
) -> dict:
    if sha256(enrollment_path) != expected_enrollment_sha256:
        raise ValueError("time-authority enrollment does not match the out-of-band digest")
    enrollment = json.loads(enrollment_path.read_text())
    if enrollment.get("schema") != ENROLLMENT_SCHEMA:
        raise ValueError("unsupported time-authority enrollment schema")
    authority_id = str(enrollment.get("authority_id", "")).strip()
    fingerprint = str(enrollment.get("public_key_sha256", "")).strip()
    if not authority_id or len(fingerprint) != 64:
        raise ValueError("enrollment must bind an authority ID and public-key fingerprint")
    if authority_id in forbidden_principals:
        raise ValueError("time authority must be independent of custodian and chronology witness")
    if fingerprint in (forbidden_public_key_sha256 or set()):
        raise ValueError(
            "time authority must use a public key independent of custodian and chronology witness"
        )
    if enrollment.get("status") != "active" or enrollment.get("revoked_at") is not None:
        raise ValueError("time-authority enrollment is not active")
    enrolled_at = parse_time(enrollment.get("enrolled_at", ""))
    not_after_raw = enrollment.get("not_after")
    not_after = parse_time(not_after_raw) if not_after_raw else None
    if sha256(public_key) != fingerprint:
        raise ValueError("time-authority public key does not match enrollment")

    attestation = json.loads(attestation_path.read_text())
    if attestation.get("schema") != ATTESTATION_SCHEMA:
        raise ValueError("unsupported time-attestation schema")
    if attestation.get("authority_id") != authority_id:
        raise ValueError("time-attestation authority does not match enrollment")
    if attestation.get("subject_sha256") != sha256(subject_path):
        raise ValueError("time attestation does not bind the supplied subject")
    observed_at = parse_time(attestation.get("observed_at", ""))
    verification_time = trusted_now or datetime.now(timezone.utc)
    if verification_time.tzinfo is None:
        raise ValueError("trusted_now must include a timezone")
    if observed_at > verification_time + MAX_FUTURE_CLOCK_SKEW:
        raise ValueError("time attestation is future-dated beyond the allowed clock skew")
    if observed_at < enrolled_at:
        raise ValueError("time attestation predates authority enrollment")
    if not_after is not None and observed_at > not_after:
        raise ValueError("time-attestation authority enrollment had expired")
    verify_signature(public_key, canonical(attestation), signature_path)
    return {
        "schema": "natasha.v324-time-attestation-verification.v1",
        "status": "TIME_ATTESTATION_VERIFIED",
        "authority_id": authority_id,
        "public_key_sha256": fingerprint,
        "observed_at": attestation["observed_at"],
        "subject_sha256": sha256(subject_path),
        "attestation_sha256": sha256(attestation_path),
        "enrollment_sha256": sha256(enrollment_path),
        "interpretation": (
            "An independently enrolled authority signed a claim that it observed the exact "
            "subject at observed_at. This authenticates the authority's claim; it does not "
            "turn a dishonest authority's clock into absolute truth."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--attestation", type=Path, required=True)
    parser.add_argument("--signature", type=Path, required=True)
    parser.add_argument("--public-key", type=Path, required=True)
    parser.add_argument("--enrollment", type=Path, required=True)
    parser.add_argument("--expected-enrollment-sha256", required=True)
    parser.add_argument("--subject", type=Path, required=True)
    parser.add_argument("--forbidden-principal", action="append", default=[])
    parser.add_argument("--forbidden-public-key-sha256", action="append", default=[])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = verify(
        args.attestation,
        args.signature,
        args.public_key,
        args.enrollment,
        args.expected_enrollment_sha256,
        args.subject,
        set(args.forbidden_principal),
        set(args.forbidden_public_key_sha256),
    )
    rendered = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered)
    print(rendered, end="")


if __name__ == "__main__":
    main()
