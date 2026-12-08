#!/usr/bin/env python3
"""Verify a signed release manifest for the frozen v324 human-attribution packet.

The manifest is the final gate between custody verification and score release. It
binds the exact custody result, receipt, ratings, answer keys, frozen protocol,
prompt packet, and independently verified time attestation. It does not invent
human ratings or authorize training/inference.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

SCHEMA = "natasha.v324-human-attribution-release-manifest.v1"
REQUIRED_CUSTODY_SCHEMA = "natasha.v324-human-custody-verification.v1"
REQUIRED_CUSTODY_STATUS = "CUSTODY_VERIFIED"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
        raise ValueError("release-manifest signature is invalid")


def verify(
    manifest_path: Path,
    signature_path: Path,
    custodian_public_key: Path,
    custody_verification_path: Path,
    receipt_path: Path,
    ratings_path: Path,
    keys_path: Path,
    contract_path: Path,
    prompts_path: Path,
    time_attestation_path: Path,
) -> dict:
    manifest = json.loads(manifest_path.read_text())
    if manifest.get("schema") != SCHEMA:
        raise ValueError("unsupported release-manifest schema")

    custody = json.loads(custody_verification_path.read_text())
    if (
        custody.get("schema") != REQUIRED_CUSTODY_SCHEMA
        or custody.get("status") != REQUIRED_CUSTODY_STATUS
    ):
        raise ValueError("release requires a CUSTODY_VERIFIED result")

    expected = {
        "custody_verification_sha256": sha256(custody_verification_path),
        "custody_receipt_sha256": sha256(receipt_path),
        "ratings_sha256": sha256(ratings_path),
        "keys_sha256": sha256(keys_path),
        "contract_sha256": sha256(contract_path),
        "prompt_packet_sha256": sha256(prompts_path),
        "time_attestation_sha256": sha256(time_attestation_path),
        "custodian_public_key_sha256": sha256(custodian_public_key),
    }
    for field, value in expected.items():
        if manifest.get(field) != value:
            raise ValueError(f"release manifest does not bind supplied {field}")

    # The release must preserve the bindings established by custody verification,
    # not merely point at a JSON file bearing a reassuring status string.
    for field in (
        "ratings_sha256",
        "keys_sha256",
        "contract_sha256",
        "prompt_packet_sha256",
        "time_attestation_sha256",
    ):
        if custody.get(field) != expected[field]:
            raise ValueError(f"custody verification and release disagree on {field}")
    authority_id = str(custody.get("time_authority_id", "")).strip()
    if not authority_id or manifest.get("time_authority_id") != authority_id:
        raise ValueError("release manifest does not preserve the verified time authority identity")
    custodian_id = str(custody.get("custodian_id", "")).strip()
    if not custodian_id or manifest.get("custodian_id") != custodian_id:
        raise ValueError("release manifest does not preserve the verified custodian identity")
    if manifest.get("release_decision") != "RELEASE_FOR_BLIND_HUMAN_SCORING":
        raise ValueError("release decision is absent or not authorized by the manifest")

    verify_signature(custodian_public_key, canonical(manifest), signature_path)
    return {
        "schema": "natasha.v324-human-attribution-release-verification.v1",
        "status": "RELEASE_VERIFIED",
        "manifest_sha256": sha256(manifest_path),
        "custodian_id": custodian_id,
        "time_authority_id": authority_id,
        **expected,
        "interpretation": (
            "The signed release binds the exact custody-verified artifacts, including "
            "the independent time attestation. It verifies release integrity, not the score."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--signature", type=Path, required=True)
    parser.add_argument("--custodian-public-key", type=Path, required=True)
    parser.add_argument("--custody-verification", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--ratings", type=Path, required=True)
    parser.add_argument("--keys", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--prompts", type=Path, required=True)
    parser.add_argument("--time-attestation", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = verify(
        args.manifest,
        args.signature,
        args.custodian_public_key,
        args.custody_verification,
        args.receipt,
        args.ratings,
        args.keys,
        args.contract,
        args.prompts,
        args.time_attestation,
    )
    rendered = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered)
    print(rendered, end="")


if __name__ == "__main__":
    main()
