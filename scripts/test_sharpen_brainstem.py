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
        assert args[0] == [
            "mac",
            "task",
            "throughput",
            "--project",
            "mac",
            "--refresh-limit",
            "0",
        ]
        assert kwargs["timeout"] == 30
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
        "claim_failure_causes": [],
        "resolution_time": {"count": 0, "p50_seconds": None, "p95_seconds": None},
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


def test_collect_recent_efficacy_handles_empty_decisions_and_rounds(monkeypatch):
    payload = {
        "window": {"hours": 24.0},
        "throughput": {},
        "active": {},
        "stranding": {},
        "dispatch": {"recent_rounds": []},
    }
    monkeypatch.setattr(
        module.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout=json.dumps(payload), stderr=""
        ),
    )

    metrics = module.collect_recent_efficacy({})
    assert metrics["completion_rate"] is None
    assert metrics["recent_claim_failures"] == 0


def test_collect_recent_efficacy_surfaces_latest_dispatch_failure_causes(monkeypatch):
    payload = {
        "window": {"hours": 24.0},
        "throughput": {},
        "active": {},
        "stranding": {},
        "dispatch": {
            "recent_rounds": [
                {
                    "claim_failure_count": 3,
                    "detail": {
                        "claim_failures": [
                            {"reason": "ValidationError: release_mismatch"},
                            {"reason": "ValidationError: release_mismatch"},
                            {"reason": "ValidationError: agent_held"},
                        ]
                    },
                }
            ]
        },
    }
    monkeypatch.setattr(
        module.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout=json.dumps(payload), stderr=""
        ),
    )

    metrics = module.collect_recent_efficacy({})

    assert metrics["claim_failure_causes"] == [
        ("release_mismatch", 2),
        ("agent_held", 1),
    ]


def test_covered_hot_nodes_match_current_per_node_hints():
    assert {
        "5110baca",
        "f1eb1c6c",
        "059a7f20",
        "sensing_platform_design",
        "precis_mcp_tool_surface",
        "fleet_brain_db",
        "196cbd60",
        "bw_state_run222_20261121",
        "hyperbolic_vs_cartesian_topology",
    } <= module.brainstem_covered_node_ids()


def test_peer_follow_up_requires_target_and_excludes_acknowledgments():
    old = 1.0
    assert (
        module.peer_follow_up_target(
            {
                "id": "request",
                "content": "→ agent_rocky: please verify this result",
                "tags": ["peer-message", "fleet"],
                "created_at": old,
            }
        )
        == "Rocky"
    )
    assert (
        module.peer_follow_up_target(
            {
                "id": "bw_reply_rocky",
                "content": "[to:rocky][from:bullwinkle][acknowledgment] received",
                "tags": ["peer-message", "fleet", "acknowledgment"],
                "created_at": old,
            }
        )
        is None
    )
    assert (
        module.peer_follow_up_target(
            {
                "id": "ambiguous",
                "content": "[to:?][from:bullwinkle] old note",
                "tags": ["peer-message", "fleet"],
                "created_at": old,
            }
        )
        is None
    )


def test_load_soul_uses_postgres_when_configured(monkeypatch, tmp_path):
    node = SimpleNamespace(
        id="live-node",
        content="live Postgres truth",
        tags={"identity"},
        parents=[],
        children=["child"],
        pinned=True,
        created_at=10.0,
        last_accessed=20.0,
        access_count=3,
        metadata={"source": "pg"},
    )
    graph = SimpleNamespace(nodes={node.id: node}, _pg_conn=SimpleNamespace(close=lambda: None))
    calls = []

    class FakeSoulGraphPG:
        @classmethod
        def from_pg(cls, pg_url, agent):
            calls.append((pg_url, agent))
            return graph

    monkeypatch.setattr(module, "SOUL_JSON", tmp_path / "stale.json")
    module.SOUL_JSON.write_text(json.dumps({"nodes": {"stale": {"id": "stale"}}}))
    monkeypatch.setattr(module, "_soul_graph_pg_class", lambda: FakeSoulGraphPG)

    nodes, source = module.load_soul(
        {"SOUL_PG_URL": "postgresql://example/agent_brain", "SOUL_PG_AGENT": "agent_bullwinkle"}
    )

    assert calls == [("postgresql://example/agent_brain", "bullwinkle")]
    assert source == "postgres"
    assert nodes == {
        "live-node": {
            "id": "live-node",
            "content": "live Postgres truth",
            "tags": ["identity"],
            "parents": [],
            "children": ["child"],
            "pinned": True,
            "created_at": 10.0,
            "last_accessed": 20.0,
            "access_count": 3,
            "metadata": {"source": "pg"},
        }
    }


def test_ensure_pg_runtime_reexecs_with_postgres_enabled_python(monkeypatch, tmp_path):
    pg_python = tmp_path / "venv" / "bin" / "python"
    pg_python.parent.mkdir(parents=True)
    pg_python.touch()
    calls = []

    monkeypatch.setattr(module, "PG_PYTHON_CANDIDATES", (pg_python,))
    monkeypatch.setattr(module, "_pg_driver_available", lambda: False)
    monkeypatch.setattr(module.sys, "executable", "/usr/bin/python3")

    class ReexecCalled(Exception):
        pass

    def fake_execve(*args):
        calls.append(args)
        raise ReexecCalled

    monkeypatch.setattr(module.os, "execve", fake_execve)

    env = {"SOUL_PG_URL": "postgresql://example/agent_brain", "MARKER": "kept"}
    try:
        module.ensure_pg_runtime(env)
    except ReexecCalled:
        pass
    else:
        raise AssertionError("expected re-exec")

    assert calls == [(str(pg_python), [str(pg_python), str(module.SCRIPT_PATH)], env)]


def test_ensure_pg_runtime_does_not_reexec_without_postgres(monkeypatch):
    monkeypatch.setattr(
        module.os,
        "execve",
        lambda *args: (_ for _ in ()).throw(AssertionError("unexpected re-exec")),
    )

    module.ensure_pg_runtime({})


def test_ensure_pg_runtime_reexecs_when_venv_symlink_resolves_to_same_base_python(
    monkeypatch, tmp_path
):
    pg_python = tmp_path / "venv" / "bin" / "python"
    pg_python.parent.mkdir(parents=True)
    pg_python.touch()
    calls = []

    monkeypatch.setattr(module, "PG_PYTHON_CANDIDATES", (pg_python,))
    monkeypatch.setattr(module, "_pg_driver_available", lambda: False)
    monkeypatch.setattr(module.sys, "executable", str(pg_python.resolve()))
    monkeypatch.setattr(module.sys, "prefix", "/base-python")
    monkeypatch.setattr(module.os, "execve", lambda *args: calls.append(args))

    module.ensure_pg_runtime({"SOUL_PG_URL": "postgresql://example/agent_brain"})

    assert calls and calls[0][0] == str(pg_python)


def test_load_soul_does_not_fall_back_to_stale_json_on_pg_failure(monkeypatch, tmp_path):
    class BrokenSoulGraphPG:
        @classmethod
        def from_pg(cls, pg_url, agent):
            raise RuntimeError("database unavailable")

    monkeypatch.setattr(module, "SOUL_JSON", tmp_path / "stale.json")
    module.SOUL_JSON.write_text(json.dumps({"nodes": {"stale": {"id": "stale"}}}))
    monkeypatch.setattr(module, "_soul_graph_pg_class", lambda: BrokenSoulGraphPG)

    try:
        module.load_soul({"SOUL_PG_URL": "postgresql://example/agent_brain"})
    except RuntimeError as exc:
        assert "database unavailable" in str(exc)
    else:
        raise AssertionError("configured Postgres failure must not silently use stale JSON")


def test_load_soul_reads_pg_url_file(monkeypatch, tmp_path):
    class FakeSoulGraphPG:
        @classmethod
        def from_pg(cls, pg_url, agent):
            assert pg_url == "postgresql://example/agent_brain"
            assert agent == "bullwinkle"
            return SimpleNamespace(nodes={}, _pg_conn=SimpleNamespace(close=lambda: None))

    pg_file = tmp_path / "soul_pg.url"
    pg_file.write_text("postgresql://example/agent_brain\n")
    monkeypatch.setattr(module, "SOUL_PG_URL_FILE", pg_file)
    monkeypatch.setattr(module, "_soul_graph_pg_class", lambda: FakeSoulGraphPG)
    monkeypatch.delenv("SOUL_PG_URL", raising=False)

    nodes, source = module.load_soul({})
    assert nodes == {}
    assert source == "postgres"
