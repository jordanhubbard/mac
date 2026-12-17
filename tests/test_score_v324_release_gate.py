#!/usr/bin/env python3
"""Regression: v324 scorer must reject answer-key access without signed release."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "scripts" / "v324_human_attribution"
SCORER = ROOT / "score_v324_human_attribution.py"
CONTRACT = ROOT / "blind_attribution" / "blind_attr_v324_human_preregistered.json"
PROMPTS = ROOT / "blind_attribution" / "blind_attr_v324_human_frozen_prompts.json"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        private = tmp / "custodian-private.pem"
        public = tmp / "custodian-public.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(public)],
            check=True,
            capture_output=True,
        )
        verifier_private = tmp / "verifier-private.pem"
        verifier_public = tmp / "verifier-public.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(verifier_private)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                "openssl",
                "pkey",
                "-in",
                str(verifier_private),
                "-pubout",
                "-out",
                str(verifier_public),
            ],
            check=True,
            capture_output=True,
        )
        now = datetime.now(timezone.utc)

        items = json.loads(PROMPTS.read_text())["items"]
        keys = {
            "items": {
                item["id"]: {
                    "labels": {"A": "v324-cold-start", "B": "v305", "C": "Qwen2.5-7B-Instruct"},
                    "identity_or_version_leak": {},
                }
                for item in items
            }
        }
        base = {
            "rater_type": "human",
            "independent_judgment": True,
            "blinded_to_answer_key": True,
            "committed_at": "external-fixture",
        }
        choices = {item["id"]: "A" for item in items}
        ratings = {
            "raters": [
                {**base, "rater_id": rid, "choices": choices} for rid in ("human-1", "human-2")
            ]
        }
        keys_path, ratings_path = tmp / "keys.json", tmp / "ratings.json"
        keys_path.write_text(json.dumps(keys, sort_keys=True) + "\n")
        ratings_path.write_text(json.dumps(ratings, sort_keys=True) + "\n")
        receipt, attestation = tmp / "receipt.json", tmp / "time-attestation.json"
        receipt.write_text('{"artifact":"receipt"}\n')
        attestation.write_text('{"artifact":"external-time-attestation"}\n')
        custody = {
            "schema": "natasha.v324-human-custody-verification.v1",
            "status": "CUSTODY_VERIFIED",
            "verified_at": now.isoformat(),
            "custodian_id": "external-custodian",
            "time_authority_id": "external-time-authority",
            "ratings_sha256": digest(ratings_path),
            "keys_sha256": digest(keys_path),
            "contract_sha256": digest(CONTRACT),
            "prompt_packet_sha256": digest(PROMPTS),
            "time_attestation_sha256": digest(attestation),
        }
        custody_path = tmp / "custody.json"
        custody_path.write_text(json.dumps(custody, sort_keys=True) + "\n")
        verifier_enrollment = {
            "schema": "natasha.v324-custody-verifier-enrollment.v1",
            "verifier_id": "independent-custody-verifier",
            "public_key_sha256": digest(verifier_public),
            "status": "active",
            "enrolled_at": (now - timedelta(days=1)).isoformat(),
            "not_after": (now + timedelta(days=1)).isoformat(),
            "revoked_at": None,
        }
        verifier_enrollment_path = tmp / "verifier-enrollment.json"
        verifier_enrollment_path.write_text(json.dumps(verifier_enrollment, sort_keys=True) + "\n")
        custody_canonical = tmp / "custody-canonical.json"
        custody_canonical.write_text(json.dumps(custody, sort_keys=True, separators=(",", ":")))
        custody_signature = tmp / "custody.sig"
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(verifier_private),
                "-in",
                str(custody_canonical),
                "-out",
                str(custody_signature),
            ],
            check=True,
            capture_output=True,
        )
        manifest = {
            "schema": "natasha.v324-human-attribution-release-manifest.v1",
            "release_decision": "RELEASE_FOR_BLIND_HUMAN_SCORING",
            "custodian_id": "external-custodian",
            "time_authority_id": "external-time-authority",
            "custody_verification_sha256": digest(custody_path),
            "custody_receipt_sha256": digest(receipt),
            "ratings_sha256": digest(ratings_path),
            "keys_sha256": digest(keys_path),
            "contract_sha256": digest(CONTRACT),
            "prompt_packet_sha256": digest(PROMPTS),
            "time_attestation_sha256": digest(attestation),
            "custodian_public_key_sha256": digest(public),
        }
        manifest_path, signature = tmp / "release.json", tmp / "release.sig"
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, separators=(",", ":")))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(manifest_path),
                "-out",
                str(signature),
            ],
            check=True,
            capture_output=True,
        )
        output = tmp / "result.json"
        command = [
            "python3",
            str(SCORER),
            "--ratings",
            str(ratings_path),
            "--keys",
            str(keys_path),
            "--custody-verification",
            str(custody_path),
            "--custody-verification-signature",
            str(custody_signature),
            "--custody-verifier-public-key",
            str(verifier_public),
            "--custody-verifier-enrollment",
            str(verifier_enrollment_path),
            "--expected-custody-verifier-enrollment-sha256",
            digest(verifier_enrollment_path),
            "--custody-receipt",
            str(receipt),
            "--time-attestation",
            str(attestation),
            "--release-manifest",
            str(manifest_path),
            "--release-signature",
            str(signature),
            "--custodian-public-key",
            str(public),
            "--output",
            str(output),
        ]
        accepted = subprocess.run(command, capture_output=True, text=True)
        assert accepted.returncode == 0, accepted.stderr
        result = json.loads(output.read_text())
        assert result["numerical_verdict"] == "PASS"
        assert result["preregistered_human_gate_status"] == ("BLOCKED_NEEDS_AUTHENTICATED_HUMANS")
        assert "verdict" not in result
        assert result["release_verification"]["status"] == "RELEASE_VERIFIED"
        # This fixture has no external human participants: both claimed raters,
        # their choices, the keys, and every signature were synthesized above.
        # A green signed-release path therefore proves artifact custody only,
        # not the preregistered two-independent-human evidence requirement.
        assert {row["rater_id"] for row in result["raters"]} == {
            "human-1",
            "human-2",
        }
        assert all(row["candidate_min_pass"] for row in result["raters"])

        unsigned = subprocess.run(
            [
                "python3",
                str(SCORER),
                "--ratings",
                str(ratings_path),
                "--keys",
                str(keys_path),
                "--custody-verification",
                str(custody_path),
                "--output",
                str(tmp / "bad.json"),
            ],
            capture_output=True,
            text=True,
        )
        assert unsigned.returncode != 0
        assert "--release-manifest" in unsigned.stderr

    print("PASS: scorer accepted signed release and rejected custody-only answer-key access")


def test_main() -> None:
    main()


if __name__ == "__main__":
    main()
