"""Tests for the daily brainstem inspection script."""

import importlib.util
import json
from types import SimpleNamespace
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parents[1] / "scripts" / "sharpen_brainstem.py"
SPEC = importlib.util.spec_from_file_location("sharpen_brainstem", SCRIPT)
assert SPEC and SPEC.loader
sharpen = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sharpen)


def test_load_soul_falls_back_to_json_when_postgres_is_unavailable(tmp_path, monkeypatch):
    soul_json = tmp_path / "soul.json"
    soul_json.write_text(json.dumps({"nodes": {"local": {"content": "survives"}}}))
    monkeypatch.setattr(sharpen, "SOUL_JSON", soul_json)

    class UnavailableSoulGraph:
        @classmethod
        def from_pg(cls, pg_url, agent):
            raise RuntimeError("database unavailable")

    monkeypatch.setattr(sharpen, "_soul_graph_pg_class", lambda: UnavailableSoulGraph)

    nodes, source = sharpen.load_soul({"SOUL_PG_URL": "postgresql://unavailable"})

    assert nodes == {"local": {"content": "survives"}}
    assert source == "json-fallback (postgres unavailable: RuntimeError)"


def test_load_soul_raises_when_postgres_and_json_are_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(sharpen, "SOUL_JSON", tmp_path / "missing.json")

    class UnavailableSoulGraph:
        @classmethod
        def from_pg(cls, pg_url, agent):
            raise RuntimeError("database unavailable")

    monkeypatch.setattr(sharpen, "_soul_graph_pg_class", lambda: UnavailableSoulGraph)

    with pytest.raises(RuntimeError, match="database unavailable"):
        sharpen.load_soul({"SOUL_PG_URL": "postgresql://unavailable"})


def test_improvement_prompt_uses_runtime_agent_and_task_worktree():
    prompt = sharpen.improvement_prompt({"SOUL_PG_AGENT": "natasha"})

    assert "You are Natasha." in prompt
    assert "Bullwinkle" not in prompt
    assert "bullwinkle/soul-brainstem" not in prompt
    assert "isolated task branch/worktree" in prompt
    assert "task ID" in prompt


def test_covered_node_inventory_comes_from_runtime_brainstem_registry():
    from mac.soul_brainstem import BRAINSTEM_SPLAY_NODE_IDS

    assert sharpen.brainstem_covered_node_ids() == BRAINSTEM_SPLAY_NODE_IDS
    assert "exploration_process" in sharpen.brainstem_covered_node_ids()


def test_collect_recent_efficacy_exposes_end_to_end_resolution_time(monkeypatch):
    report = {
        "window": {"hours": 24},
        "throughput": {
            "completed_count": 2,
            "failed_attempt_count": 0,
            "end_to_end": {
                "count": 2,
                "p50_seconds": 90.0,
                "p95_seconds": 240.0,
            },
        },
    }
    monkeypatch.setattr(
        sharpen.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=json.dumps(report), stderr=""),
    )

    efficacy = sharpen.collect_recent_efficacy({})

    assert efficacy["resolution_time"] == {
        "count": 2,
        "p50_seconds": 90.0,
        "p95_seconds": 240.0,
    }
