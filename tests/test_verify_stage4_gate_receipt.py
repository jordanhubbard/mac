import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts/verify_stage4_gate_receipt.py"
RECEIPT = ROOT / "docs/audits/stage4-blind-character-gate-receipt.json"
SUBMISSION = ROOT / "docs/audits/stage4-blind-character-ratings.json"
EXPECTED_RECEIPT_SHA256 = "d6c1dd7bcda7ffa62147df2ac9d7145a1e4580717c8be9117dbdafd625e8e559"

spec = importlib.util.spec_from_file_location("verify_stage4_gate_receipt", SCRIPT)
assert spec and spec.loader
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_gate_receipt_binds_current_submission_bytes():
    result = verifier.verify(RECEIPT, SUBMISSION, EXPECTED_RECEIPT_SHA256)
    assert result == {
        "receipt_sha256": EXPECTED_RECEIPT_SHA256,
        "submission_sha256": digest(SUBMISSION),
        "verified": True,
    }


def test_mutated_submission_is_rejected_after_receipt_creation(tmp_path):
    mutated = tmp_path / SUBMISSION.name
    data = json.loads(SUBMISSION.read_text())
    data["ratings"][0]["character_present"] = not data["ratings"][0]["character_present"]
    mutated.write_text(json.dumps(data, indent=2) + "\n")

    with pytest.raises(ValueError, match="accepted submission bytes"):
        verifier.verify(RECEIPT, mutated, EXPECTED_RECEIPT_SHA256)


def test_rewritten_receipt_requires_new_independent_pin(tmp_path):
    rewritten = tmp_path / RECEIPT.name
    receipt = json.loads(RECEIPT.read_text())
    receipt["submission_sha256"] = "0" * 64
    rewritten.write_text(json.dumps(receipt, indent=2) + "\n")

    with pytest.raises(ValueError, match="independently pinned digest"):
        verifier.verify(rewritten, SUBMISSION, EXPECTED_RECEIPT_SHA256)
