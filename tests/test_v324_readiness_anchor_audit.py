import importlib.util
from pathlib import Path

SCRIPT = Path("tools/v324-readiness-anchor-audit/prove_substitution.py")


def load_module():
    spec = importlib.util.spec_from_file_location("readiness_anchor_audit", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(module)
    return module


def test_reviewed_summarizer_accepts_self_consistent_substituted_root():
    result = load_module().prove()
    assert result["returncode"] == 0
    assert result["observed_status"] == "HOLD_READY"
    assert result["finding"] == "trust-anchor substitution accepted"
