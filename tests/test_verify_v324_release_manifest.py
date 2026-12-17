#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "scripts" / "v324_human_attribution"
MODULE = ROOT / "verify_v324_release_manifest.py"
spec = importlib.util.spec_from_file_location("release", MODULE)
assert spec and spec.loader
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sign(private: Path, document: dict, signature: Path, tmp: Path) -> None:
    message = tmp / (signature.name + ".canonical")
    message.write_bytes(release.canonical(document))
    subprocess.run(
        [
            "openssl",
            "pkeyutl",
            "-sign",
            "-rawin",
            "-inkey",
            str(private),
            "-in",
            str(message),
            "-out",
            str(signature),
        ],
        check=True,
        capture_output=True,
    )


def expect_rejected(label: str, fn, needle: str) -> None:
    try:
        fn()
    except ValueError as exc:
        assert needle in str(exc), (label, str(exc))
    else:
        raise AssertionError(f"{label} was accepted")


def main() -> None:
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        private, public = tmp / "custodian-private.pem", tmp / "custodian-public.pem"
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

        names = ["receipt", "ratings", "keys", "contract", "prompts", "time-attestation"]
        paths = {name: tmp / f"{name}.json" for name in names}
        for name, path in paths.items():
            path.write_text(json.dumps({"artifact": name}, sort_keys=True) + "\n")

        custody = {
            "schema": release.REQUIRED_CUSTODY_SCHEMA,
            "status": release.REQUIRED_CUSTODY_STATUS,
            "verified_at": now.isoformat(),
            "custodian_id": "external-custodian",
            "time_authority_id": "external-time-authority",
            "ratings_sha256": digest(paths["ratings"]),
            "keys_sha256": digest(paths["keys"]),
            "contract_sha256": digest(paths["contract"]),
            "prompt_packet_sha256": digest(paths["prompts"]),
            "time_attestation_sha256": digest(paths["time-attestation"]),
        }
        custody_path = tmp / "custody-verification.json"
        custody_path.write_text(json.dumps(custody, indent=2) + "\n")
        verifier_enrollment = {
            "schema": release.VERIFIER_ENROLLMENT_SCHEMA,
            "verifier_id": "independent-custody-verifier",
            "public_key_sha256": digest(verifier_public),
            "status": "active",
            "enrolled_at": (now - timedelta(days=1)).isoformat(),
            "not_after": (now + timedelta(days=1)).isoformat(),
            "revoked_at": None,
        }
        verifier_enrollment_path = tmp / "verifier-enrollment.json"
        verifier_enrollment_path.write_text(json.dumps(verifier_enrollment, indent=2) + "\n")
        custody_signature = tmp / "custody.sig"
        sign(verifier_private, custody, custody_signature, tmp)
        manifest = {
            "schema": release.SCHEMA,
            "release_decision": "RELEASE_FOR_BLIND_HUMAN_SCORING",
            "custodian_id": "external-custodian",
            "time_authority_id": "external-time-authority",
            "custody_verification_sha256": digest(custody_path),
            "custody_receipt_sha256": digest(paths["receipt"]),
            "ratings_sha256": digest(paths["ratings"]),
            "keys_sha256": digest(paths["keys"]),
            "contract_sha256": digest(paths["contract"]),
            "prompt_packet_sha256": digest(paths["prompts"]),
            "time_attestation_sha256": digest(paths["time-attestation"]),
            "custodian_public_key_sha256": digest(public),
        }
        manifest_path, signature = tmp / "manifest.json", tmp / "manifest.sig"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        sign(private, manifest, signature, tmp)
        args = (
            manifest_path,
            signature,
            public,
            custody_path,
            custody_signature,
            verifier_public,
            verifier_enrollment_path,
            digest(verifier_enrollment_path),
            paths["receipt"],
            paths["ratings"],
            paths["keys"],
            paths["contract"],
            paths["prompts"],
            paths["time-attestation"],
        )
        assert release.verify(*args)["status"] == "RELEASE_VERIFIED"

        forged = dict(custody)
        forged["verified_at"] = (now + timedelta(minutes=1)).isoformat()
        forged_path = tmp / "fabricated-custody.json"
        forged_path.write_text(json.dumps(forged, indent=2) + "\n")
        forged_manifest = dict(manifest)
        forged_manifest["custody_verification_sha256"] = digest(forged_path)
        forged_manifest_path = tmp / "fabricated-release.json"
        forged_manifest_path.write_text(json.dumps(forged_manifest, indent=2) + "\n")
        forged_manifest_signature = tmp / "fabricated-release.sig"
        sign(private, forged_manifest, forged_manifest_signature, tmp)
        expect_rejected(
            "fabricated custody status with valid custodian release signature",
            lambda: release.verify(
                forged_manifest_path,
                forged_manifest_signature,
                public,
                forged_path,
                custody_signature,
                verifier_public,
                verifier_enrollment_path,
                digest(verifier_enrollment_path),
                *args[8:],
            ),
            "custody-verification signature is invalid",
        )

        # Regression: the old locally backdated chain cannot pass merely because
        # receipt/custody files retain reassuring labels. The release must bind the
        # actual external attestation, and the signed manifest prevents substitution.
        backdated = tmp / "backdated-time-attestation.json"
        backdated.write_text('{"artifact":"locally-backdated"}\n')
        expect_rejected(
            "backdated attestation substitution",
            lambda: release.verify(*args[:-1], backdated),
            "time_attestation_sha256",
        )

        # Add an otherwise semantically inert field so all artifact bindings stay
        # consistent and only the signature can detect the manifest rewrite.
        mutated = dict(manifest)
        mutated["unauthorized_note"] = "locally rewritten after signing"
        mutated_path = tmp / "mutated-manifest.json"
        mutated_path.write_text(json.dumps(mutated, indent=2) + "\n")
        expect_rejected(
            "unsigned manifest rewrite",
            lambda: release.verify(mutated_path, signature, *args[2:]),
            "signature is invalid",
        )

        forged_custody = dict(custody)
        forged_custody["time_attestation_sha256"] = digest(backdated)
        forged_custody_path = tmp / "forged-custody.json"
        forged_custody_path.write_text(json.dumps(forged_custody, indent=2) + "\n")
        expect_rejected(
            "custody result substitution",
            lambda: release.verify(
                manifest_path, signature, public, forged_custody_path, *args[4:]
            ),
            "custody-verification signature is invalid",
        )

        bad_status = dict(custody)
        bad_status["status"] = "CLAIMED_ONLY"
        bad_status_path = tmp / "bad-status-custody.json"
        bad_status_path.write_text(json.dumps(bad_status, indent=2) + "\n")
        expect_rejected(
            "unverified custody status",
            lambda: release.verify(manifest_path, signature, public, bad_status_path, *args[4:]),
            "CUSTODY_VERIFIED",
        )

    print(
        "PASS: signed release accepted; backdated attestation, unsigned rebinding, custody substitution, and unverified custody rejected"
    )


def test_main() -> None:
    main()


if __name__ == "__main__":
    main()
