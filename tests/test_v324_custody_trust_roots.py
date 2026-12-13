from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "v324_human_attribution"
    / "verify_v324_human_custody.py"
)
spec = importlib.util.spec_from_file_location("custody_trust_roots", MODULE_PATH)
assert spec and spec.loader
custody = importlib.util.module_from_spec(spec)
spec.loader.exec_module(custody)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_rejects_caller_substituted_enrollment_not_in_pinned_trust_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trusted = tmp_path / "trusted.json"
    substituted = tmp_path / "substituted.json"
    trusted.write_text("trusted enrollment\n")
    substituted.write_text("attacker enrollment\n")
    roots = tmp_path / "trust-roots.json"
    roots.write_text(
        json.dumps(
            {
                "schema": "natasha.v324-custody-trust-roots.v1",
                "enrollments": {
                    "custodian:self-test-custodian": digest(trusted),
                },
            }
        )
        + "\n"
    )
    monkeypatch.setattr(custody, "TRUST_ROOTS", roots)

    with pytest.raises(ValueError, match="pinned trust root"):
        custody.require_pinned_enrollment(
            "custodian",
            "self-test-custodian",
            substituted,
            digest(substituted),
        )


def test_accepts_enrollment_matching_pinned_trust_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    enrollment = tmp_path / "enrollment.json"
    enrollment.write_text("trusted enrollment\n")
    roots = tmp_path / "trust-roots.json"
    roots.write_text(
        json.dumps(
            {
                "schema": "natasha.v324-custody-trust-roots.v1",
                "enrollments": {
                    "custodian:self-test-custodian": digest(enrollment),
                },
            }
        )
        + "\n"
    )
    monkeypatch.setattr(custody, "TRUST_ROOTS", roots)

    custody.require_pinned_enrollment(
        "custodian",
        "self-test-custodian",
        enrollment,
        digest(enrollment),
    )
