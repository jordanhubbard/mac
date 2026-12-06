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


def test_reexecs_into_postgres_venv_when_current_python_lacks_psycopg(monkeypatch, tmp_path):
    venv_python = tmp_path / "venv" / "bin" / "python"
    venv_python.parent.mkdir(parents=True)
    venv_python.write_text("")
    calls = []
    monkeypatch.setattr(module, "MAC_VENV_PYTHON", venv_python)
    monkeypatch.setattr(module, "_psycopg_available", lambda: False)
    monkeypatch.setattr(module.os, "execve", lambda *args: calls.append(args))
    monkeypatch.delenv(module.REEXEC_GUARD, raising=False)

    module.ensure_postgres_runtime({"SOUL_PG_URL": "postgresql://example/agent_brain"})

    assert calls
    executable, argv, env = calls[0]
    assert executable == str(venv_python)
    assert argv == [str(venv_python), str(module.SCRIPT_PATH)]
    assert env[module.REEXEC_GUARD] == "1"


def test_does_not_reexec_without_postgres_configuration(monkeypatch, tmp_path):
    monkeypatch.setattr(module, "SOUL_PG_URL_FILE", tmp_path / "absent-soul-pg.url")
    monkeypatch.setattr(module, "_psycopg_available", lambda: False)
    monkeypatch.setattr(
        module.os,
        "execve",
        lambda *args: (_ for _ in ()).throw(AssertionError("unexpected re-exec")),
    )

    module.ensure_postgres_runtime({})


def test_rocky_uses_local_agent_brain_for_file_configuration(monkeypatch, tmp_path):
    pg_file = tmp_path / "soul_pg.url"
    pg_file.write_text("postgresql://fleet_agent@hub/agent_brain\n")
    monkeypatch.setattr(module, "SOUL_PG_URL_FILE", pg_file)

    assert module.resolve_soul_pg_url({"MAC_AGENT_ID": "agent_rocky"}) == (
        "postgresql:///agent_brain?host=/tmp"
    )


def test_explicit_pg_url_is_never_rewritten(monkeypatch, tmp_path):
    monkeypatch.setattr(module, "SOUL_PG_URL_FILE", tmp_path / "absent")
    explicit = "postgresql://fleet_agent@example.test/agent_brain"

    assert module.resolve_soul_pg_url({"SOUL_PG_URL": explicit}) == explicit


def test_covered_hot_nodes_match_current_per_node_hints():
    assert {
        "5110baca",
        "f1eb1c6c",
        "059a7f20",
        "sensing_platform_design",
        "precis_mcp_tool_surface",
    } <= module.BRAINSTEM_COVERED_NODE_IDS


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
