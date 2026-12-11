import importlib.util
from pathlib import Path

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts" / "audit_stage4_human_authenticity.py"
spec = importlib.util.spec_from_file_location("stage4_auth_audit", SCRIPT)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_self_asserted_humans_reach_ready_to_score():
    result = module.run()

    assert result["actual_external_human_participants"] == 0
    assert result["observed"]["completed_independent_human_raters"] == 3
    assert result["observed"]["status"] == "READY_TO_SCORE"
    assert result["observed"]["ready_to_score"] is True
