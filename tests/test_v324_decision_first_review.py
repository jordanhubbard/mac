import importlib.util
import json
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "tools/v324-decision-first-review/audit.py"


def load_audit():
    spec = importlib.util.spec_from_file_location("v324_decision_first_audit", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_independent_labels_are_hash_bound_and_reported(tmp_path, monkeypatch):
    audit = load_audit()
    assert audit.digest(audit.LABELS) == audit.EXPECTED_LABELS_SHA256

    monkeypatch.setattr(audit, "ROOT", tmp_path)
    (tmp_path / "docs").mkdir()
    audit.main()

    result = json.loads((tmp_path / "docs/v324-decision-first-independent-review.json").read_text())
    assert result["source_sha256"]["labels"] == audit.EXPECTED_LABELS_SHA256
