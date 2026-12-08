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
MODULE_PATH = ROOT / "verify_v324_human_custody.py"
spec = importlib.util.spec_from_file_location("custody", MODULE_PATH)
assert spec and spec.loader
custody = importlib.util.module_from_spec(spec)
spec.loader.exec_module(custody)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_scorer_rejects_forged_verification_artifact(tmp_path: Path) -> None:
    import sys

    sys.path.insert(0, str(ROOT))
    spec = importlib.util.spec_from_file_location(
        "scorer", ROOT / "score_v324_human_attribution.py"
    )
    assert spec and spec.loader
    scorer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scorer)

    ratings = tmp_path / "ratings.json"
    keys = tmp_path / "keys.json"
    forged = tmp_path / "forged-verification.json"
    ratings.write_text("{}\n")
    keys.write_text("{}\n")
    forged.write_text(
        json.dumps(
            {
                "status": "CUSTODY_VERIFIED",
                "ratings_sha256": digest(ratings),
                "keys_sha256": digest(keys),
                "contract_sha256": digest(scorer.CONTRACT),
                "prompt_packet_sha256": digest(scorer.PROMPTS),
                "custodian_id": "forged",
            }
        )
    )

    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "score_v324_human_attribution.py"),
            "--ratings",
            str(ratings),
            "--keys",
            str(keys),
            "--custody-verification",
            str(forged),
            "--output",
            str(tmp_path / "result.json"),
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "unrecognized arguments: --custody-verification" in proc.stderr


def test_custody_adversarial_cases() -> None:
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        ratings = tmp / "ratings.json"
        keys = tmp / "keys.json"
        prompts = json.loads(custody.PROMPTS.read_text())["items"]
        labels = {"A": "v324-cold-start", "B": "v305", "C": "Qwen2.5-7B-Instruct"}
        keys.write_text(
            json.dumps(
                {
                    "items": {
                        item["id"]: {"labels": labels, "identity_or_version_leak": {}}
                        for item in prompts
                    }
                }
            )
            + "\n"
        )
        private = tmp / "private.pem"
        public = tmp / "public.pem"
        signature = tmp / "receipt.sig"
        key_commitment_signature = tmp / "key-commitment.sig"
        enrollment_path = tmp / "enrollment.json"
        receipt_path = tmp / "receipt.json"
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
        key_committed = datetime.now(timezone.utc)
        committed = key_committed + timedelta(minutes=5)
        opened = committed + timedelta(minutes=5)
        enrollment = {
            "schema": custody.ENROLLMENT_SCHEMA,
            "custodian_id": "self-test-custodian",
            "public_key_sha256": digest(public),
            "status": "active",
            "enrolled_at": (key_committed - timedelta(minutes=5)).isoformat(),
            "not_after": (opened + timedelta(days=1)).isoformat(),
            "revoked_at": None,
        }
        enrollment_path.write_text(json.dumps(enrollment, indent=2) + "\n")
        ratings.write_text(
            json.dumps(
                {
                    "raters": [
                        {
                            "rater_id": rid,
                            "rater_type": "human",
                            "independent_judgment": True,
                            "blinded_to_answer_key": True,
                            "committed_at": committed.isoformat(),
                            "choices": {item["id"]: "A" for item in prompts},
                        }
                        for rid in ("human-1", "human-2")
                    ]
                }
            )
            + "\n"
        )
        key_commitment = {
            "schema": custody.KEY_COMMITMENT_SCHEMA,
            "keys_sha256": digest(keys),
            "committed_at": key_committed.isoformat(),
            "custodian_id": "self-test-custodian",
        }
        key_commitment_path = tmp / "key-commitment.json"
        key_commitment_path.write_text(json.dumps(key_commitment, indent=2) + "\n")
        key_message = tmp / "key-commitment-canonical.json"
        key_message.write_bytes(custody.canonical_document(key_commitment))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(key_message),
                "-out",
                str(key_commitment_signature),
            ],
            check=True,
            capture_output=True,
        )
        receipt = {
            "schema": custody.REQUIRED_SCHEMA,
            "custodian_id": "self-test-custodian",
            "human_identity_verification_method": "live_video",
            "independent_contact_sessions": True,
            "raters_had_no_answer_key_access": True,
            "ratings_sha256": digest(ratings),
            "keys_sha256": digest(keys),
            "contract_sha256": digest(custody.CONTRACT),
            "prompt_packet_sha256": digest(custody.PROMPTS),
            "key_commitment_sha256": digest(key_commitment_path),
            "rater_commitments": [
                {
                    "rater_id": rid,
                    "committed_at": committed.isoformat(),
                    "ratings_sha256": digest(ratings),
                }
                for rid in ("human-1", "human-2")
            ],
            "keys_opened_at": opened.isoformat(),
        }
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")
        message = tmp / "canonical.json"
        message.write_bytes(custody.canonical_receipt(receipt))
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
        verify_args = (
            receipt_path,
            signature,
            public,
            ratings,
            keys,
            key_commitment_path,
            key_commitment_signature,
            enrollment_path,
            digest(enrollment_path),
        )
        result = custody.verify(*verify_args)
        assert result["status"] == "CUSTODY_VERIFIED"

        scorer_output = tmp / "scorer-result.json"
        scorer = subprocess.run(
            [
                "python3",
                str(ROOT / "score_v324_human_attribution.py"),
                "--ratings",
                str(ratings),
                "--keys",
                str(keys),
                "--receipt",
                str(receipt_path),
                "--signature",
                str(signature),
                "--public-key",
                str(public),
                "--key-commitment",
                str(key_commitment_path),
                "--key-commitment-signature",
                str(key_commitment_signature),
                "--enrollment",
                str(enrollment_path),
                "--output",
                str(scorer_output),
            ],
            capture_output=True,
            text=True,
            env={
                **__import__("os").environ,
                "V324_CUSTODIAN_ENROLLMENT_SHA256": digest(enrollment_path),
            },
        )
        assert scorer.returncode == 0, scorer.stderr
        assert (
            json.loads(scorer_output.read_text())["custody_verification"]["status"]
            == "CUSTODY_VERIFIED"
        )

        anonymous_ratings = tmp / "anonymous-ratings.json"
        anonymous_data = json.loads(ratings.read_text())
        anonymous_data["raters"][0]["rater_id"] = None
        anonymous_ratings.write_text(json.dumps(anonymous_data) + "\n")
        anonymous_receipt = dict(receipt)
        anonymous_receipt["ratings_sha256"] = digest(anonymous_ratings)
        anonymous_receipt["rater_commitments"] = [dict(x) for x in receipt["rater_commitments"]]
        anonymous_receipt["rater_commitments"][0]["rater_id"] = None
        anonymous_receipt["rater_commitments"] = [
            {**x, "ratings_sha256": digest(anonymous_ratings)}
            for x in anonymous_receipt["rater_commitments"]
        ]
        anonymous_receipt_path = tmp / "anonymous-receipt.json"
        anonymous_receipt_path.write_text(json.dumps(anonymous_receipt) + "\n")
        try:
            custody.verify(
                anonymous_receipt_path,
                signature,
                public,
                anonymous_ratings,
                keys,
                key_commitment_path,
                key_commitment_signature,
                enrollment_path,
                digest(enrollment_path),
            )
        except ValueError as exc:
            assert "canonical string" in str(exc)
        else:
            raise AssertionError("anonymous rater identity was certified")

        tampered = tmp / "tampered-ratings.json"
        tampered.write_text('{"raters": ["changed"]}\n')
        try:
            custody.verify(
                receipt_path,
                signature,
                public,
                tampered,
                keys,
                key_commitment_path,
                key_commitment_signature,
                enrollment_path,
                digest(enrollment_path),
            )
        except ValueError as exc:
            assert "ratings_sha256" in str(exc)
        else:
            raise AssertionError("tampered ratings were accepted")

        late = dict(receipt)
        late["rater_commitments"] = [dict(x) for x in receipt["rater_commitments"]]
        late["rater_commitments"][1]["committed_at"] = (opened + timedelta(seconds=1)).isoformat()
        late_path = tmp / "late.json"
        late_path.write_text(json.dumps(late, indent=2) + "\n")
        late_message = tmp / "late-canonical.json"
        late_message.write_bytes(custody.canonical_receipt(late))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(late_message),
                "-out",
                str(signature),
            ],
            check=True,
            capture_output=True,
        )
        try:
            custody.verify(
                late_path,
                signature,
                public,
                ratings,
                keys,
                key_commitment_path,
                key_commitment_signature,
                enrollment_path,
                digest(enrollment_path),
            )
        except ValueError as exc:
            assert "commitment time must match" in str(exc) or "commit before" in str(exc)
        else:
            raise AssertionError("post-key commitment was accepted")

        wrong_digest = dict(receipt)
        wrong_digest["rater_commitments"] = [dict(x) for x in receipt["rater_commitments"]]
        wrong_digest["rater_commitments"][0]["ratings_sha256"] = "0" * 64
        wrong_path = tmp / "wrong-digest.json"
        wrong_path.write_text(json.dumps(wrong_digest, indent=2) + "\n")
        wrong_message = tmp / "wrong-digest-canonical.json"
        wrong_message.write_bytes(custody.canonical_receipt(wrong_digest))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(wrong_message),
                "-out",
                str(signature),
            ],
            check=True,
            capture_output=True,
        )
        try:
            custody.verify(
                wrong_path,
                signature,
                public,
                ratings,
                keys,
                key_commitment_path,
                key_commitment_signature,
                enrollment_path,
                digest(enrollment_path),
            )
        except ValueError as exc:
            assert "supplied ratings snapshot" in str(exc)
        else:
            raise AssertionError("unbound per-rater commitment was accepted")

        late_key = dict(key_commitment)
        late_key["committed_at"] = (committed + timedelta(seconds=1)).isoformat()
        late_key_path = tmp / "late-key-commitment.json"
        late_key_path.write_text(json.dumps(late_key, indent=2) + "\n")
        late_key_message = tmp / "late-key-canonical.json"
        late_key_message.write_bytes(custody.canonical_document(late_key))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(late_key_message),
                "-out",
                str(key_commitment_signature),
            ],
            check=True,
            capture_output=True,
        )
        late_key_receipt = dict(receipt)
        late_key_receipt["key_commitment_sha256"] = digest(late_key_path)
        late_key_receipt_path = tmp / "late-key-receipt.json"
        late_key_receipt_path.write_text(json.dumps(late_key_receipt, indent=2) + "\n")
        late_key_receipt_message = tmp / "late-key-receipt-canonical.json"
        late_key_receipt_message.write_bytes(custody.canonical_receipt(late_key_receipt))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(late_key_receipt_message),
                "-out",
                str(signature),
            ],
            check=True,
            capture_output=True,
        )
        try:
            custody.verify(
                late_key_receipt_path,
                signature,
                public,
                ratings,
                keys,
                late_key_path,
                key_commitment_signature,
                enrollment_path,
                digest(enrollment_path),
            )
        except ValueError as exc:
            assert "predate every rater" in str(exc)
        else:
            raise AssertionError("post-rating answer-key commitment was accepted")

        try:
            custody.verify(*verify_args[:-1], "0" * 64)
        except ValueError as exc:
            assert "out-of-band enrolled digest" in str(exc)
        else:
            raise AssertionError("unenrolled artifact was accepted")

        revoked = dict(enrollment)
        revoked["status"] = "revoked"
        revoked["revoked_at"] = key_committed.isoformat()
        revoked_path = tmp / "revoked-enrollment.json"
        revoked_path.write_text(json.dumps(revoked, indent=2) + "\n")
        try:
            custody.verify(*verify_args[:-2], revoked_path, digest(revoked_path))
        except ValueError as exc:
            assert "revoked" in str(exc)
        else:
            raise AssertionError("revoked custodian enrollment was accepted")
    print(
        "PASS: valid receipt accepted; artifact, chronology, binding, precommitment, enrollment-substitution, and revocation attacks rejected"
    )


if __name__ == "__main__":
    test_custody_adversarial_cases()
