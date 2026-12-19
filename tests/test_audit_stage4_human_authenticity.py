import importlib.util
import json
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


def test_checked_in_counterexample_is_reproducible_fixture():
    fixture = ROOT / "tests" / "fixtures" / "stage4-human-authenticity-counterexample.json"
    expected = json.loads(fixture.read_text())
    actual = module.run()

    expected.pop("created_at")
    actual.pop("created_at")
    assert actual == expected


def test_defense_in_depth_still_cannot_authenticate_humanness():
    source = ROOT / "tests" / "fixtures" / "stage4_gate_status_v2.py"
    result = module.run(source)

    assert (
        result["observer_sha256"]
        == "71a6b70299ceb99519ed284b454b92dfe2ce9a5c53c061851d17c007795394ce"
    )
    assert result["actual_external_human_participants"] == 0
    assert result["observed"]["completed_independent_human_raters"] == 3
    assert result["observed"]["status"] == "READY_TO_SCORE"
