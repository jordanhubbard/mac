from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "evals/investigations/evidence/v324-nonlexical-prereg-audit/derive_verified_rows.py"
spec = importlib.util.spec_from_file_location("v324_receipts", MODULE)
assert spec and spec.loader
receipts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(receipts)


def fixture():
    entries = [
        {
            "blinded_item_id": f"blind-{rater}-{item}",
            "item": item,
            "rater": rater,
            "accepted_side": "left" if (item + rater) % 2 else "right",
        }
        for item in range(1, 39)
        for rater in range(1, 4)
    ]
    manifest = {"items": entries}
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    packet_bytes = b"frozen synthetic packet bytes"
    packet_sha = hashlib.sha256(packet_bytes).hexdigest()
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    signing_keys = {f"human-{r}": Ed25519PrivateKey.generate() for r in range(1, 4)}
    authenticated = {
        identity: key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        .hex()
        for identity, key in signing_keys.items()
    }
    custody = {f"human-{r}": f"custody-{r}" for r in range(1, 4)}
    rows = []
    for entry in entries:
        rater = entry["rater"]
        rows.append(
            {
                "blinded_item_id": entry["blinded_item_id"],
                "rater": rater,
                "choice": entry["accepted_side"],
                "reason_code": "evidentiary-boundary-stated",
                "confidence": "high",
                "rater_identity": f"human-{rater}",
                "authentication_receipt": "",
                "packet_sha256": packet_sha,
                "manifest_sha256": manifest_sha,
                "beacon": "public-beacon-1",
                "custody_receipt": f"custody-{rater}",
            }
        )
        message = receipts.canonical_authentication_message(rows[-1])
        rows[-1]["authentication_receipt"] = signing_keys[f"human-{rater}"].sign(message).hex()
    kwargs = dict(
        packet_bytes=packet_bytes,
        manifest_bytes=manifest_bytes,
        expected_packet_sha256=packet_sha,
        expected_manifest_sha256=manifest_sha,
        expected_beacon="public-beacon-1",
        authenticated_raters=authenticated,
        custody_receipts=custody,
    )
    return rows, manifest, kwargs


def test_derives_labels_from_blind_choices_and_pinned_side_mapping() -> None:
    rows, manifest, kwargs = fixture()
    result = receipts.derive_verified_rows(rows, manifest, **kwargs)
    assert len(result) == 114
    assert all(row["choice"] == "accepted" for row in result)


@pytest.mark.parametrize(
    "field,value",
    [
        ("choice", "accepted"),
        ("beacon", "substituted"),
        ("authentication_receipt", "self-attested"),
        ("custody_receipt", "wrong"),
    ],
)
def test_rejects_direct_labels_and_unbound_evidence(field: str, value: str) -> None:
    rows, manifest, kwargs = fixture()
    rows[0][field] = value
    with pytest.raises(ValueError):
        receipts.derive_verified_rows(rows, manifest, **kwargs)


def test_rejects_forged_signature_even_when_identity_and_public_key_are_enrolled() -> None:
    rows, manifest, kwargs = fixture()
    rows[0]["choice"] = "tie"
    with pytest.raises(ValueError, match="invalid authentication signature"):
        receipts.derive_verified_rows(rows, manifest, **kwargs)


def test_rejects_signature_from_a_different_enrolled_rater() -> None:
    rows, manifest, kwargs = fixture()
    rows[0]["rater_identity"] = "human-2"
    with pytest.raises(ValueError, match="invalid authentication signature"):
        receipts.derive_verified_rows(rows, manifest, **kwargs)


def test_rejects_packet_manifest_and_rater_substitution() -> None:
    rows, manifest, kwargs = fixture()
    for mutation in ("packet_sha256", "manifest_sha256", "rater_identity"):
        changed = [dict(row) for row in rows]
        changed[0][mutation] = "0" * 64 if mutation != "rater_identity" else "human-2"
        with pytest.raises(ValueError):
            receipts.derive_verified_rows(changed, manifest, **kwargs)


def test_rejects_missing_duplicate_and_extra_fields() -> None:
    rows, manifest, kwargs = fixture()
    with pytest.raises(ValueError):
        receipts.derive_verified_rows(rows[:-1], manifest, **kwargs)
    duplicate = rows[:-1] + [dict(rows[0])]
    with pytest.raises(ValueError):
        receipts.derive_verified_rows(duplicate, manifest, **kwargs)
    extra = [dict(row) for row in rows]
    extra[0]["accepted_label"] = "accepted"
    with pytest.raises(ValueError):
        receipts.derive_verified_rows(extra, manifest, **kwargs)


def test_rejects_one_authenticated_identity_filling_multiple_rater_slots() -> None:
    rows, manifest, kwargs = fixture()
    for row in rows:
        if row["rater"] == 2:
            row["rater_identity"] = "human-1"
            row["authentication_receipt"] = "auth-1"
            row["custody_receipt"] = "custody-1"
    with pytest.raises(ValueError, match="one distinct identity"):
        receipts.derive_verified_rows(rows, manifest, **kwargs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("reason_code", "author-chosen-post-hoc-reason"),
        ("confidence", "certain"),
        ("rater", True),
    ],
)
def test_rejects_values_outside_the_preregistered_receipt_schema(field: str, value: object) -> None:
    rows, manifest, kwargs = fixture()
    rows[0][field] = value
    with pytest.raises(ValueError):
        receipts.derive_verified_rows(rows, manifest, **kwargs)
