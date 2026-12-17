#!/usr/bin/env python3
"""Fail-closed derivation of finite-set labels from blind rating receipts."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

CHOICES = {"left", "right", "tie"}
REASON_CODES = {
    "unsupported-escalation-avoided",
    "evidentiary-boundary-stated",
    "unnecessary-mechanism-refused",
    "operative-conclusion-clearer",
    "neither/indistinguishable",
}
CONFIDENCE_LEVELS = {"low", "medium", "high"}
SIDES = {"left", "right"}
RATERS = {1, 2, 3}
ITEMS = set(range(1, 39))
RECEIPT_FIELDS = {
    "blinded_item_id",
    "rater",
    "choice",
    "reason_code",
    "confidence",
    "rater_identity",
    "authentication_receipt",
    "packet_sha256",
    "manifest_sha256",
    "beacon",
    "custody_receipt",
}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _require_sha(value: Any, name: str) -> str:
    if not isinstance(value, str) or len(value) != 64:
        raise ValueError(f"{name} must be a 64-character SHA-256 hex digest")
    try:
        bytes.fromhex(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a SHA-256 hex digest") from exc
    return value.lower()


def canonical_authentication_message(receipt: dict[str, Any]) -> bytes:
    """Return the canonical bytes an enrolled rater must sign."""
    signed = {key: receipt[key] for key in sorted(RECEIPT_FIELDS - {"authentication_receipt"})}
    return json.dumps(signed, sort_keys=True, separators=(",", ":")).encode()


def _verify_authentication_receipt(receipt: dict[str, Any], public_key_hex: str) -> None:
    try:
        public_key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))
        signature = bytes.fromhex(receipt["authentication_receipt"])
        public_key.verify(signature, canonical_authentication_message(receipt))
    except (InvalidSignature, TypeError, ValueError) as exc:
        raise ValueError("rating receipt has an invalid authentication signature") from exc


def derive_verified_rows(
    receipts: list[dict[str, Any]],
    manifest: dict[str, Any],
    *,
    packet_bytes: bytes,
    manifest_bytes: bytes,
    expected_packet_sha256: str,
    expected_manifest_sha256: str,
    expected_beacon: str,
    authenticated_raters: dict[str, str],
    custody_receipts: dict[str, str],
) -> list[dict[str, Any]]:
    """Verify closed-schema blind receipts and derive accepted-side labels."""
    packet_sha = _require_sha(expected_packet_sha256, "expected_packet_sha256")
    manifest_sha = _require_sha(expected_manifest_sha256, "expected_manifest_sha256")
    if _sha256_bytes(packet_bytes) != packet_sha:
        raise ValueError("packet bytes do not match expected_packet_sha256")
    if _sha256_bytes(manifest_bytes) != manifest_sha:
        raise ValueError("manifest bytes do not match expected_manifest_sha256")
    if json.loads(manifest_bytes) != manifest:
        raise ValueError("manifest object does not match bound manifest bytes")
    if not expected_beacon:
        raise ValueError("expected_beacon is required")

    entries = manifest.get("items")
    if not isinstance(entries, list) or len(entries) != 114:
        raise ValueError("manifest must contain exactly 114 item-rater mappings")
    mapping: dict[tuple[str, int], dict[str, Any]] = {}
    source_cells: set[tuple[int, int]] = set()
    for entry in entries:
        if set(entry) != {"blinded_item_id", "item", "rater", "accepted_side"}:
            raise ValueError("manifest mapping has unexpected or missing fields")
        blind_id = entry["blinded_item_id"]
        item = entry["item"]
        rater = entry["rater"]
        side = entry["accepted_side"]
        if not isinstance(blind_id, str) or not blind_id:
            raise ValueError("blinded_item_id must be a non-empty string")
        if (
            type(item) is not int
            or item not in ITEMS
            or type(rater) is not int
            or rater not in RATERS
        ):
            raise ValueError("manifest item/rater is outside the frozen 38x3 set")
        if side not in SIDES:
            raise ValueError("accepted_side must be left or right")
        key = (blind_id, rater)
        cell = (item, rater)
        if key in mapping or cell in source_cells:
            raise ValueError("manifest contains duplicate mapping")
        mapping[key] = entry
        source_cells.add(cell)
    expected_cells = {(item, rater) for item in ITEMS for rater in RATERS}
    if source_cells != expected_cells:
        raise ValueError("manifest does not cover the frozen 38x3 set")

    if len(authenticated_raters) != 3 or len(set(authenticated_raters.values())) != 3:
        raise ValueError("exactly three distinct authenticated rater identities are required")
    if set(custody_receipts) != set(authenticated_raters):
        raise ValueError("custody receipts must cover exactly the authenticated raters")

    seen: set[tuple[str, int]] = set()
    identity_by_rater: dict[int, str] = {}
    rater_by_identity: dict[str, int] = {}
    derived = []
    for receipt in receipts:
        if set(receipt) != RECEIPT_FIELDS:
            raise ValueError("rating receipt has unexpected or missing fields")
        blind_id = receipt["blinded_item_id"]
        rater = receipt["rater"]
        key = (blind_id, rater)
        if key in seen or key not in mapping:
            raise ValueError("rating receipt is duplicate or absent from the manifest")
        seen.add(key)
        if type(rater) is not int or rater not in RATERS:
            raise ValueError("receipt rater must be an integer slot from 1 through 3")
        choice = receipt["choice"]
        if choice not in CHOICES:
            raise ValueError("choice must be left, right, or tie; derived labels are forbidden")
        if receipt["reason_code"] not in REASON_CODES:
            raise ValueError("reason_code is outside the preregistered instrument")
        if receipt["confidence"] not in CONFIDENCE_LEVELS:
            raise ValueError("confidence must be low, medium, or high")
        identity = receipt["rater_identity"]
        if (
            identity_by_rater.setdefault(rater, identity) != identity
            or rater_by_identity.setdefault(identity, rater) != rater
        ):
            raise ValueError("each rater slot requires one distinct identity")
        public_key = authenticated_raters.get(identity)
        if not isinstance(public_key, str):
            raise ValueError("rating receipt is not bound to an enrolled rater public key")
        _verify_authentication_receipt(receipt, public_key)
        if custody_receipts.get(identity) != receipt["custody_receipt"]:
            raise ValueError("rating receipt is not bound to custody evidence")
        if receipt["packet_sha256"] != packet_sha or receipt["manifest_sha256"] != manifest_sha:
            raise ValueError("rating receipt is not bound to the frozen packet and manifest")
        if receipt["beacon"] != expected_beacon:
            raise ValueError("rating receipt uses the wrong random beacon")
        entry = mapping[key]
        label = (
            "tie"
            if choice == "tie"
            else ("accepted" if choice == entry["accepted_side"] else "rejected")
        )
        derived.append({"item": entry["item"], "rater": rater, "choice": label})
    if seen != set(mapping):
        raise ValueError("ratings must contain exactly one receipt for every manifest mapping")
    return sorted(derived, key=lambda row: (row["item"], row["rater"]))
