import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace


SCRIPT = Path(__file__).with_name("sharpen_brainstem.py")
spec = importlib.util.spec_from_file_location("sharpen_brainstem", SCRIPT)
assert spec is not None
module = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(module)


def test_collect_recent_efficacy_is_bounded_and_actionable(monkeypatch):
    payload = {
        "window": {"hours": 24.0},
        "throughput": {
            "completed_count": 7,
            "failed_attempt_count": 2,
            "cancelled_attempt_count": 1,
            "completed_per_hour": 0.3,
        },
        "active": {"count": 11, "idle_worker_count": 2},
        "stranding": {"count": 3, "critical_count": 1},
        "dispatch": {"recent_rounds": [{"claim_failure_count": 4}]},
    }

    def fake_run(*args, **kwargs):
        assert args[0] == ["mac", "task", "throughput", "--project", "mac"]
        assert kwargs["timeout"] == 10
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    metrics = module.collect_recent_efficacy({})

    assert metrics == {
        "window_hours": 24.0,
        "completed": 7,
        "failed": 2,
        "cancelled": 1,
        "completion_rate": 77.8,
        "completed_per_hour": 0.3,
        "active": 11,
        "idle_workers": 2,
        "stranded": 3,
        "critical_stranded": 1,
        "recent_claim_failures": 4,
    }


def test_collect_recent_efficacy_reports_command_failure(monkeypatch):
    monkeypatch.setattr(
        module.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=2, stdout="", stderr="credential rejected\n"
        ),
    )

    try:
        module.collect_recent_efficacy({})
    except RuntimeError as exc:
        assert "credential rejected" in str(exc)
    else:
        raise AssertionError("expected a concrete collection failure")


def test_covered_hot_nodes_match_current_per_node_hints():
    assert {
        "5110baca",
        "f1eb1c6c",
        "059a7f20",
        "sensing_platform_design",
        "precis_mcp_tool_surface",
    } <= module.BRAINSTEM_COVERED_NODE_IDS
