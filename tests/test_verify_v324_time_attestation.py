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
MODULE = ROOT / "verify_v324_time_attestation.py"
spec = importlib.util.spec_from_file_location("time_attestation", MODULE)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sign(private: Path, document: dict, signature: Path, tmp: Path) -> None:
    message = tmp / (signature.name + ".canonical")
    message.write_bytes(mod.canonical(document))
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
        private, public = tmp / "private.pem", tmp / "public.pem"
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
        subject = tmp / "key-commitment.json"
        subject.write_text('{"frozen":"artifact"}\n')
        now = datetime.now(timezone.utc)
        enrollment = {
            "schema": mod.ENROLLMENT_SCHEMA,
            "authority_id": "external-time-authority",
            "public_key_sha256": digest(public),
            "status": "active",
            "enrolled_at": (now - timedelta(days=1)).isoformat(),
            "not_after": (now + timedelta(days=1)).isoformat(),
            "revoked_at": None,
        }
        enrollment_path = tmp / "enrollment.json"
        enrollment_path.write_text(json.dumps(enrollment, indent=2) + "\n")
        attestation = {
            "schema": mod.ATTESTATION_SCHEMA,
            "authority_id": "external-time-authority",
            "subject_sha256": digest(subject),
            "observed_at": now.isoformat(),
        }
        attestation_path, signature = tmp / "attestation.json", tmp / "attestation.sig"
        attestation_path.write_text(json.dumps(attestation, indent=2) + "\n")
        sign(private, attestation, signature, tmp)
        args = (
            attestation_path,
            signature,
            public,
            enrollment_path,
            digest(enrollment_path),
            subject,
            {"custodian", "witness"},
        )
        result = mod.verify(*args)
        assert result["status"] == "TIME_ATTESTATION_VERIFIED"
        assert result["public_key_sha256"] == digest(public)

        expect_rejected(
            "authority key collision",
            lambda: mod.verify(*args, {digest(public)}),
            "public key independent",
        )

        substituted = tmp / "substituted.json"
        substituted.write_text('{"frozen":"substituted"}\n')
        expect_rejected(
            "subject substitution",
            lambda: mod.verify(
                attestation_path,
                signature,
                public,
                enrollment_path,
                digest(enrollment_path),
                substituted,
                set(),
            ),
            "does not bind",
        )

        expect_rejected(
            "authority role collision",
            lambda: mod.verify(*args[:-1], {"external-time-authority"}),
            "must be independent",
        )

        backdated = dict(attestation)
        backdated["observed_at"] = (now - timedelta(days=2)).isoformat()
        backdated_path, backdated_sig = tmp / "backdated.json", tmp / "backdated.sig"
        backdated_path.write_text(json.dumps(backdated, indent=2) + "\n")
        sign(private, backdated, backdated_sig, tmp)
        expect_rejected(
            "pre-enrollment claim",
            lambda: mod.verify(
                backdated_path,
                backdated_sig,
                public,
                enrollment_path,
                digest(enrollment_path),
                subject,
                set(),
            ),
            "predates",
        )

        future = dict(attestation)
        future["observed_at"] = (now + timedelta(days=30)).isoformat()
        future_path, future_sig = tmp / "future.json", tmp / "future.sig"
        future_path.write_text(json.dumps(future, indent=2) + "\n")
        sign(private, future, future_sig, tmp)
        expect_rejected(
            "wholly future-dated chronology",
            lambda: mod.verify(
                future_path,
                future_sig,
                public,
                enrollment_path,
                digest(enrollment_path),
                subject,
                set(),
                trusted_now=now,
            ),
            "future-dated",
        )

        tampered = dict(attestation)
        tampered["observed_at"] = (now + timedelta(minutes=1)).isoformat()
        tampered_path = tmp / "tampered.json"
        tampered_path.write_text(json.dumps(tampered, indent=2) + "\n")
        expect_rejected(
            "unsigned timestamp mutation",
            lambda: mod.verify(
                tampered_path,
                signature,
                public,
                enrollment_path,
                digest(enrollment_path),
                subject,
                set(),
            ),
            "signature is invalid",
        )

    print(
        "PASS: valid external time attestation accepted; subject substitution, role collision, pre-enrollment and future chronology, and unsigned timestamp mutation rejected"
    )


def test_main() -> None:
    main()


if __name__ == "__main__":
    main()
