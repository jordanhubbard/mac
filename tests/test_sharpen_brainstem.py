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


def test_load_soul_fails_closed_when_configured_postgres_is_unavailable(tmp_path, monkeypatch):
    soul_json = tmp_path / "soul.json"
    soul_json.write_text(json.dumps({"nodes": {"local": {"content": "stale"}}}))
    monkeypatch.setattr(sharpen, "SOUL_JSON", soul_json)

    class UnavailableSoulGraph:
        @classmethod
        def from_pg(cls, pg_url, agent):
            raise RuntimeError("database unavailable")

    monkeypatch.setattr(sharpen, "_soul_graph_pg_class", lambda: UnavailableSoulGraph)

    with pytest.raises(RuntimeError, match="database unavailable"):
        sharpen.load_soul({"SOUL_PG_URL": "postgresql://unavailable"})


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


def test_inspection_resolves_source_from_its_worktree():
    assert sharpen.MAC_REPO_SRC == SCRIPT.parents[1] / "src"
    assert sharpen.BRAINSTEM_SRC == SCRIPT.parents[1] / "src/mac/soul_brainstem.py"


def test_installed_inspection_uses_canonical_source(tmp_path, monkeypatch):
    import runpy

    home = tmp_path / "home"
    installed = home / ".hermes/scripts/sharpen_brainstem.py"
    installed.parent.mkdir(parents=True)
    installed.write_text(SCRIPT.read_text())
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.syspath_prepend(str(SCRIPT.parents[1] / "src"))

    result = runpy.run_path(str(installed), run_name="installed_inspection_test")

    expected = home / ".mac/src/mac/src"
    assert result["MAC_REPO_SRC"] == expected
    assert result["BRAINSTEM_SRC"] == expected / "mac/soul_brainstem.py"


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
