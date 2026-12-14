"""Held intent is provenance, not an executable work assignment."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mac.services import ControlPlane


def task(state="open", metadata=None, task_id="intent"):
    return SimpleNamespace(
        id=task_id,
        title="Work",
        project="mac",
        priority=0,
        state=state,
        metadata=metadata or {},
        owner_agent_id=None,
        required_capabilities=[],
        dependencies=[],
        created_at="2026-01-01",
        updated_at="2026-01-01",
    )


@pytest.mark.parametrize("flag", ["record_only", "no_dispatch"])
def test_held_intent_is_visible_but_not_actionable(flag):
    cp = object.__new__(ControlPlane)
    held = task(metadata={flag: True})
    projection = cp._hermes_task_context(held)
    assert projection["actionable"] is False
    assert projection["non_actionable_reasons"] == [flag]
    assert projection["owner_agent_id"] is None


@pytest.mark.parametrize("state", ["open", "claimed", "running"])
def test_ordinary_work_retains_execution_view(state):
    cp = object.__new__(ControlPlane)
    projection = cp._hermes_task_context(task(state, {"record_only": False, "no_dispatch": False}))
    assert projection["actionable"] is True
    assert projection["non_actionable_reasons"] == []


def test_terminal_task_is_not_actionable():
    assert ControlPlane._hermes_task_actionability(task("completed")) == {
        "actionable": False,
        "non_actionable_reasons": ["terminal"],
    }


def test_active_context_filters_before_limit_and_preserves_full_provenance():
    cp = object.__new__(ControlPlane)
    tasks = [task(metadata={"record_only": True}), task(task_id="work")]
    identity = {
        key: {}
        for key in (
            "tenant",
            "hermes_instance",
            "persona",
            "platform_bindings",
            "memory_contract",
        )
    }
    cp.hermes_context = Mock(return_value=identity)
    cp.get_hermes_instance = Mock(return_value=SimpleNamespace(tenant_id="tenant"))
    cp.list_tasks = Mock(return_value=tasks)
    for name in (
        "list_agents",
        "list_fleets",
        "list_project_items",
        "list_project_repositories",
        "list_project_records",
        "_hermes_project_contexts",
    ):
        setattr(cp, name, Mock(return_value=[]))
    cp._hermes_work_relationships = Mock(return_value={})
    cp._hermes_operation_contract = Mock(return_value={})

    full = cp.hermes_work_context("instance")
    assert [item["id"] for item in full["tasks"]] == ["intent", "work"]
    assert full["tasks"][0]["actionable"] is False
    active = cp.hermes_work_context("instance", include_completed=False, task_limit=1)
    assert [item["id"] for item in active["tasks"]] == ["work"]
    assert active["task_count"] == 1
    assert active["task_truncated"] is False
    assert cp._hermes_project_contexts.call_args.args[0] == tasks


@pytest.mark.parametrize("cli", ["mac", "mac-hermes"])
def test_active_only_cli_requests_execution_view(cli, monkeypatch):
    from mac import cli as mac_cli
    from mac import hermes_adapter

    adapter = Mock()
    adapter.work_context.return_value = {"tasks": [], "task_count": 0}
    if cli == "mac-hermes":
        monkeypatch.setattr(hermes_adapter, "HermesMacAdapter", Mock(return_value=adapter))
        assert hermes_adapter.main(["work-context", "instance", "--active-only"]) == 0
        adapter.work_context.assert_called_once_with(
            "instance",
            include_completed=False,
            task_limit=100,
        )
    else:
        adapter.persona_work_context.return_value = {"tasks": [], "task_count": 0}
        monkeypatch.setattr(mac_cli, "_plane", lambda args: adapter)
        mac_cli.main(["admin", "hermes", "work-context", "instance", "--active-only"])
        adapter.persona_work_context.assert_called_once_with(
            "instance",
            include_completed=False,
            task_limit=100,
        )
