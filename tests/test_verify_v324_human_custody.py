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


def main() -> None:
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        ratings = tmp / "ratings.json"
        keys = tmp / "keys.json"
        keys.write_text('{"items": {}}\n')
        private = tmp / "private.pem"
        public = tmp / "public.pem"
        signature = tmp / "receipt.sig"
        key_commitment_signature = tmp / "key-commitment.sig"
        witness_private = tmp / "witness-private.pem"
        witness_public = tmp / "witness-public.pem"
        witness_signature = tmp / "witness.sig"
        time_private = tmp / "time-private.pem"
        time_public = tmp / "time-public.pem"
        time_signature = tmp / "time-attestation.sig"
        time_enrollment_path = tmp / "time-enrollment.json"
        time_attestation_path = tmp / "time-attestation.json"
        witness_enrollment_path = tmp / "witness-enrollment.json"
        witness_path = tmp / "witness.json"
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
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(witness_private)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                "openssl",
                "pkey",
                "-in",
                str(witness_private),
                "-pubout",
                "-out",
                str(witness_public),
            ],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(time_private)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["openssl", "pkey", "-in", str(time_private), "-pubout", "-out", str(time_public)],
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
                        {"rater_id": rid, "committed_at": committed.isoformat(), "choices": {}}
                        for rid in ("human-1", "human-2")
                    ]
                }
            )
            + "\n"
        )
        key_commitment = {
            "schema": custody.KEY_COMMITMENT_SCHEMA,
            "keys_sha256": digest(keys),
            "contract_sha256": digest(custody.CONTRACT),
            "prompt_packet_sha256": digest(custody.PROMPTS),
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
        witness_enrollment = {
            "schema": custody.WITNESS_ENROLLMENT_SCHEMA,
            "witness_id": "independent-witness",
            "public_key_sha256": digest(witness_public),
            "status": "active",
            "enrolled_at": (key_committed - timedelta(minutes=5)).isoformat(),
            "not_after": (opened + timedelta(days=1)).isoformat(),
            "revoked_at": None,
        }
        witness_enrollment_path.write_text(json.dumps(witness_enrollment, indent=2) + "\n")
        witness = {
            "schema": custody.WITNESS_SCHEMA,
            "witness_id": "independent-witness",
            "key_commitment_sha256": digest(key_commitment_path),
            "contract_sha256": digest(custody.CONTRACT),
            "prompt_packet_sha256": digest(custody.PROMPTS),
            "observed_at": (key_committed + timedelta(minutes=1)).isoformat(),
        }
        witness_path.write_text(json.dumps(witness, indent=2) + "\n")
        witness_message = tmp / "witness-canonical.json"
        witness_message.write_bytes(custody.canonical_document(witness))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(witness_private),
                "-in",
                str(witness_message),
                "-out",
                str(witness_signature),
            ],
            check=True,
            capture_output=True,
        )

        time_module = custody._load_time_attestation_module()
        time_enrollment = {
            "schema": time_module.ENROLLMENT_SCHEMA,
            "authority_id": "independent-time-authority",
            "public_key_sha256": digest(time_public),
            "status": "active",
            "enrolled_at": (key_committed - timedelta(minutes=5)).isoformat(),
            "not_after": (opened + timedelta(days=1)).isoformat(),
            "revoked_at": None,
        }
        time_enrollment_path.write_text(json.dumps(time_enrollment, indent=2) + "\n")
        time_attestation = {
            "schema": time_module.ATTESTATION_SCHEMA,
            "authority_id": "independent-time-authority",
            "subject_sha256": digest(key_commitment_path),
            "observed_at": (key_committed + timedelta(minutes=2)).isoformat(),
        }
        time_attestation_path.write_text(json.dumps(time_attestation, indent=2) + "\n")
        time_message = tmp / "time-attestation-canonical.json"
        time_message.write_bytes(time_module.canonical(time_attestation))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(time_private),
                "-in",
                str(time_message),
                "-out",
                str(time_signature),
            ],
            check=True,
            capture_output=True,
        )

        trust_roots_path = tmp / "trust-roots.json"
        trust_roots_path.write_text(
            json.dumps(
                {
                    "schema": custody.TRUST_ROOTS_SCHEMA,
                    "enrollments": {
                        "custodian:self-test-custodian": digest(enrollment_path),
                        "witness:independent-witness": digest(witness_enrollment_path),
                        "time_authority:independent-time-authority": digest(time_enrollment_path),
                    },
                },
                indent=2,
            )
            + "\n"
        )
        custody.TRUST_ROOTS = trust_roots_path
        strict_verify = custody.verify
        witness_args = (
            witness_path,
            witness_signature,
            witness_public,
            witness_enrollment_path,
            digest(witness_enrollment_path),
            time_attestation_path,
            time_signature,
            time_public,
            time_enrollment_path,
            digest(time_enrollment_path),
        )

        def verify_with_witness(*args):
            return strict_verify(*args, *witness_args)

        setattr(custody, "verify", verify_with_witness)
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
            "time_attestation_sha256": digest(time_attestation_path),
            "time_authority_id": "independent-time-authority",
            "rater_commitments": [
                {
                    "rater_id": rid,
                    "committed_at": committed.isoformat(),
                    "ratings_sha256": digest(ratings),
                }
                for rid in ("human-1", "human-2")
            ],
            "keys_opened_at": opened.isoformat(),
            "signed_at": (opened + timedelta(minutes=5)).isoformat(),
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
        assert datetime.fromisoformat(result["verified_at"]).tzinfo is not None

        same_key_witness_enrollment = dict(witness_enrollment)
        same_key_witness_enrollment["public_key_sha256"] = digest(public)
        same_key_witness_enrollment_path = tmp / "same-key-witness-enrollment.json"
        same_key_witness_enrollment_path.write_text(
            json.dumps(same_key_witness_enrollment, indent=2) + "\n"
        )
        try:
            strict_verify(
                *verify_args,
                witness_path,
                witness_signature,
                public,
                same_key_witness_enrollment_path,
                digest(same_key_witness_enrollment_path),
                *witness_args[5:],
            )
        except ValueError as exc:
            assert "public key independent" in str(exc) or "pinned trust root" in str(exc)
        else:
            raise AssertionError(
                "witness sharing the custodian key under a distinct ID was accepted"
            )

        same_key_time_enrollment = dict(time_enrollment)
        same_key_time_enrollment["public_key_sha256"] = digest(public)
        same_key_time_enrollment_path = tmp / "same-key-time-enrollment.json"
        same_key_time_enrollment_path.write_text(
            json.dumps(same_key_time_enrollment, indent=2) + "\n"
        )
        try:
            strict_verify(
                *verify_args,
                witness_path,
                witness_signature,
                witness_public,
                witness_enrollment_path,
                digest(witness_enrollment_path),
                time_attestation_path,
                time_signature,
                public,
                same_key_time_enrollment_path,
                digest(same_key_time_enrollment_path),
            )
        except ValueError as exc:
            assert "public key independent" in str(exc) or "pinned trust root" in str(exc)
        else:
            raise AssertionError(
                "time authority sharing the custodian key under a distinct ID was accepted"
            )

        precreation_time_attestation = dict(time_attestation)
        precreation_time_attestation["observed_at"] = (
            key_committed - timedelta(seconds=1)
        ).isoformat()
        precreation_time_path = tmp / "precreation-time-attestation.json"
        precreation_time_path.write_text(json.dumps(precreation_time_attestation, indent=2) + "\n")
        precreation_time_message = tmp / "precreation-time-canonical.json"
        precreation_time_message.write_bytes(time_module.canonical(precreation_time_attestation))
        precreation_time_signature = tmp / "precreation-time.sig"
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(time_private),
                "-in",
                str(precreation_time_message),
                "-out",
                str(precreation_time_signature),
            ],
            check=True,
            capture_output=True,
        )
        precreation_receipt = dict(receipt)
        precreation_receipt["time_attestation_sha256"] = digest(precreation_time_path)
        precreation_receipt_path = tmp / "precreation-receipt.json"
        precreation_receipt_path.write_text(json.dumps(precreation_receipt, indent=2) + "\n")
        precreation_receipt_message = tmp / "precreation-receipt-canonical.json"
        precreation_receipt_message.write_bytes(custody.canonical_receipt(precreation_receipt))
        precreation_receipt_signature = tmp / "precreation-receipt.sig"
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(precreation_receipt_message),
                "-out",
                str(precreation_receipt_signature),
            ],
            check=True,
            capture_output=True,
        )
        try:
            strict_verify(
                precreation_receipt_path,
                precreation_receipt_signature,
                public,
                ratings,
                keys,
                key_commitment_path,
                key_commitment_signature,
                enrollment_path,
                digest(enrollment_path),
                witness_path,
                witness_signature,
                witness_public,
                witness_enrollment_path,
                digest(witness_enrollment_path),
                precreation_time_path,
                precreation_time_signature,
                time_public,
                time_enrollment_path,
                digest(time_enrollment_path),
            )
        except ValueError as exc:
            assert "before its claimed creation" in str(exc)
        else:
            raise AssertionError("external observation before commitment creation was accepted")

        backdated_witness = dict(witness)
        backdated_witness["observed_at"] = (committed + timedelta(seconds=1)).isoformat()
        backdated_witness_path = tmp / "backdated-witness.json"
        backdated_witness_path.write_text(json.dumps(backdated_witness, indent=2) + "\n")
        backdated_message = tmp / "backdated-witness-canonical.json"
        backdated_message.write_bytes(custody.canonical_document(backdated_witness))
        backdated_signature = tmp / "backdated-witness.sig"
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(witness_private),
                "-in",
                str(backdated_message),
                "-out",
                str(backdated_signature),
            ],
            check=True,
            capture_output=True,
        )
        try:
            strict_verify(
                *verify_args,
                backdated_witness_path,
                backdated_signature,
                witness_public,
                witness_enrollment_path,
                digest(witness_enrollment_path),
                *witness_args[5:],
            )
        except ValueError as exc:
            assert "before every rater commits" in str(exc)
        else:
            raise AssertionError("post-rating witness observation was accepted")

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
            assert "chronology witness does not bind" in str(exc) or "predate every rater" in str(
                exc
            )
        else:
            raise AssertionError("post-rating answer-key commitment was accepted")

        wrong_key_custodian = dict(key_commitment)
        wrong_key_custodian["custodian_id"] = "substituted-custodian"
        wrong_key_custodian_path = tmp / "wrong-key-custodian.json"
        wrong_key_custodian_path.write_text(json.dumps(wrong_key_custodian, indent=2) + "\n")
        wrong_key_custodian_message = tmp / "wrong-key-custodian-canonical.json"
        wrong_key_custodian_message.write_bytes(custody.canonical_document(wrong_key_custodian))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(wrong_key_custodian_message),
                "-out",
                str(key_commitment_signature),
            ],
            check=True,
            capture_output=True,
        )
        wrong_key_custodian_receipt = dict(receipt)
        wrong_key_custodian_receipt["key_commitment_sha256"] = digest(wrong_key_custodian_path)
        wrong_key_custodian_receipt_path = tmp / "wrong-key-custodian-receipt.json"
        wrong_key_custodian_receipt_path.write_text(
            json.dumps(wrong_key_custodian_receipt, indent=2) + "\n"
        )
        wrong_key_custodian_receipt_message = tmp / "wrong-key-custodian-receipt-canonical.json"
        wrong_key_custodian_receipt_message.write_bytes(
            custody.canonical_receipt(wrong_key_custodian_receipt)
        )
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(wrong_key_custodian_receipt_message),
                "-out",
                str(signature),
            ],
            check=True,
            capture_output=True,
        )
        try:
            custody.verify(
                wrong_key_custodian_receipt_path,
                signature,
                public,
                ratings,
                keys,
                wrong_key_custodian_path,
                key_commitment_signature,
                enrollment_path,
                digest(enrollment_path),
            )
        except ValueError as exc:
            assert "commitment custodian_id" in str(
                exc
            ) or "chronology witness does not bind" in str(exc)
        else:
            raise AssertionError("answer-key commitment from a substituted custodian was accepted")

        wrong_protocol_commitment = dict(key_commitment)
        wrong_protocol_commitment["prompt_packet_sha256"] = "0" * 64
        wrong_protocol_path = tmp / "wrong-protocol-commitment.json"
        wrong_protocol_path.write_text(json.dumps(wrong_protocol_commitment, indent=2) + "\n")
        wrong_protocol_message = tmp / "wrong-protocol-canonical.json"
        wrong_protocol_message.write_bytes(custody.canonical_document(wrong_protocol_commitment))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(wrong_protocol_message),
                "-out",
                str(key_commitment_signature),
            ],
            check=True,
            capture_output=True,
        )
        wrong_protocol_receipt = dict(receipt)
        wrong_protocol_receipt["key_commitment_sha256"] = digest(wrong_protocol_path)
        wrong_protocol_receipt_path = tmp / "wrong-protocol-receipt.json"
        wrong_protocol_receipt_path.write_text(json.dumps(wrong_protocol_receipt, indent=2) + "\n")
        wrong_protocol_receipt_message = tmp / "wrong-protocol-receipt-canonical.json"
        wrong_protocol_receipt_message.write_bytes(
            custody.canonical_receipt(wrong_protocol_receipt)
        )
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(wrong_protocol_receipt_message),
                "-out",
                str(signature),
            ],
            check=True,
            capture_output=True,
        )
        try:
            custody.verify(
                wrong_protocol_receipt_path,
                signature,
                public,
                ratings,
                keys,
                wrong_protocol_path,
                key_commitment_signature,
                enrollment_path,
                digest(enrollment_path),
            )
        except ValueError as exc:
            assert "frozen prompt_packet_sha256" in str(
                exc
            ) or "chronology witness does not bind" in str(exc)
        else:
            raise AssertionError(
                "answer-key commitment to a substituted prompt packet was accepted"
            )

        # A coordinated local rewrite of both the protocol/prompt file and the
        # signed artifacts must still fail against the immutable preregistration.
        original_prompts = custody.PROMPTS
        substituted_prompts = tmp / "substituted-frozen-prompts.json"
        substituted_prompts.write_text('{"schema":"substituted"}\n')
        setattr(custody, "PROMPTS", substituted_prompts)
        try:
            custody.verify(*verify_args)
        except ValueError as exc:
            assert "externally frozen prompt digest" in str(exc)
        else:
            raise AssertionError("coordinated local prompt substitution was accepted")
        finally:
            setattr(custody, "PROMPTS", original_prompts)

        try:
            custody.verify(*verify_args[:-1], "0" * 64)
        except ValueError as exc:
            assert "supplied digest" in str(exc)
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

        # Earlier adversarial cases intentionally reused the signature path; restore
        # the valid key-commitment signature before isolating receipt expiry.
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
        expired_signing = dict(receipt)
        expired_signing["signed_at"] = (opened + timedelta(days=2)).isoformat()
        expired_signing_path = tmp / "expired-signing-receipt.json"
        expired_signing_path.write_text(json.dumps(expired_signing, indent=2) + "\n")
        expired_signing_message = tmp / "expired-signing-canonical.json"
        expired_signing_message.write_bytes(custody.canonical_receipt(expired_signing))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(expired_signing_message),
                "-out",
                str(signature),
            ],
            check=True,
            capture_output=True,
        )
        try:
            custody.verify(
                expired_signing_path,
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
            assert "expired before custody receipt signing" in str(exc)
        else:
            raise AssertionError("receipt signed after enrollment expiry was accepted")

        anonymous_ratings = tmp / "anonymous-ratings.json"
        anonymous_ratings.write_text(
            json.dumps(
                {
                    "raters": [
                        {"rater_id": rid, "committed_at": committed.isoformat(), "choices": {}}
                        for rid in (None, "human-2")
                    ]
                }
            )
            + "\n"
        )
        anonymous_receipt = dict(receipt)
        anonymous_receipt["ratings_sha256"] = digest(anonymous_ratings)
        anonymous_receipt["rater_commitments"] = [
            {
                "rater_id": rid,
                "committed_at": committed.isoformat(),
                "ratings_sha256": digest(anonymous_ratings),
            }
            for rid in (None, "human-2")
        ]
        anonymous_receipt_path = tmp / "anonymous-rater-receipt.json"
        anonymous_receipt_path.write_text(json.dumps(anonymous_receipt, indent=2) + "\n")
        anonymous_message = tmp / "anonymous-rater-canonical.json"
        anonymous_message.write_bytes(custody.canonical_receipt(anonymous_receipt))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                str(private),
                "-in",
                str(anonymous_message),
                "-out",
                str(signature),
            ],
            check=True,
            capture_output=True,
        )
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
            assert "rater_id" in str(exc)
        else:
            raise AssertionError("anonymous rater_id was accepted")
    print(
        "PASS: valid independently witnessed receipt accepted; artifact, chronology, binding, identity, precommitment, witness-timing, custodian-substitution, enrollment-substitution, and revocation attacks rejected"
    )


def test_main() -> None:
    main()


if __name__ == "__main__":
    main()
