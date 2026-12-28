"""Native coding-cron discovery must never turn uncertainty into an empty queue."""

import importlib.util
import json
from pathlib import Path
import subprocess

import pytest


PATH = Path(__file__).resolve().parents[1] / "scripts/natasha-coding-bootstrap.py"
SPEC = importlib.util.spec_from_file_location("coding_bootstrap", PATH)
bootstrap = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bootstrap)


def agent(**changes):
    return {
        "id": "agent_natasha",
        "hermes_instance_id": "hermes_natasha",
        "current_task_id": None,
        "dispatch_hold": False,
        "status": "idle",
        **changes,
    }


def task(**changes):
    return {
        "id": "task_selected",
        "title": "Repair bootstrap",
        "state": "open",
        "priority": 4,
        "description": "not discovery output",
        **changes,
    }


def reader(*responses):
    calls = []
    pending = iter(responses)

    def read(args):
        calls.append(args)
        value = next(pending)
        if isinstance(value, Exception):
            raise value
        return value

    return read, calls


@pytest.mark.parametrize("status,held", [("offline", True), ("idle", True), ("offline", False)])
def test_unavailable_agent_does_not_authorize_claim(status, held):
    read, calls = reader(agent(status=status, dispatch_hold=held), [task()])
    result = bootstrap.bootstrap(read=read)
    assert result["ownership"] == "known"
    assert not result["claim_allowed"]
    assert result["dispatch_hold"] is held
    assert len(calls) == 2
    assert all(c[:2] in (["agent", "show"], ["task", "ready"]) for c in calls)


@pytest.mark.parametrize(
    "change",
    [
        {"id": "agent_other"},
        {"hermes_instance_id": "hermes_other"},
        {"current_task_id": ""},
        {"status": "invented"},
        {"status": []},
        {"status": {}},
        {"dispatch_hold": "false"},
    ],
)
def test_identity_and_agent_schema_fail_closed(change):
    read, calls = reader(agent(**change))
    with pytest.raises(bootstrap.BootstrapError):
        bootstrap.bootstrap(read=read)
    assert len(calls) == 1


def test_missing_current_task_id_is_not_empty_queue():
    data = agent()
    del data["current_task_id"]
    read, calls = reader(data)
    with pytest.raises(bootstrap.BootstrapError, match="current_task_id missing"):
        bootstrap.bootstrap(read=read)
    assert len(calls) == 1


def test_owned_work_precedes_discovery_even_under_hold():
    read, calls = reader(
        agent(current_task_id="task_selected", dispatch_hold=True),
        {"task": task(state="running", owner_agent_id="agent_natasha")},
    )
    result = bootstrap.bootstrap(read=read)
    assert result["owned_active"]["id"] == "task_selected"
    assert result["ready"] == []
    assert calls[1] == ["task", "show", "task_selected", "--json"]
    assert result["next_step"] == "continue_owned_work_preserving_holds"


@pytest.mark.parametrize(
    "change", [{"id": "task_other"}, {"owner_agent_id": "agent_other"}, {"state": "completed"}]
)
def test_owned_task_mismatch(change):
    read, _ = reader(
        agent(current_task_id="task_selected"),
        {"task": task(state="running", owner_agent_id="agent_natasha") | change},
    )
    with pytest.raises(bootstrap.BootstrapError):
        bootstrap.bootstrap(read=read)


def test_discovery_is_projected_and_valid_bounded_json():
    read, calls = reader(agent(), [task(title="\U0001f600" * 10000, description="private" * 10000)])
    result = bootstrap.bootstrap(read=read)
    encoded = json.dumps(result, ensure_ascii=True)
    assert len(encoded) <= 6000
    assert set(result["ready"][0]) == {"id", "title", "state", "priority"}
    assert json.loads(encoded)["ready"][0]["id"] == "task_selected"
    assert calls[1] == ["task", "ready", "--limit", "1"]


@pytest.mark.parametrize("response", [{}, [task(), task()], [task(priority=None)], [None]])
def test_bad_discovery_is_unknown_not_empty(response):
    read, _ = reader(agent(), response)
    with pytest.raises(bootstrap.BootstrapError):
        bootstrap.bootstrap(read=read)


@pytest.mark.parametrize("failure", [OSError("missing"), subprocess.TimeoutExpired("mac", 30)])
def test_native_read_transport_failures(monkeypatch, failure):
    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr(bootstrap.subprocess, "run", fail)
    with pytest.raises(bootstrap.BootstrapError, match="native MAC read failed"):
        bootstrap.read_mac(["agent", "show", "agent_natasha"])


@pytest.mark.parametrize("code,output", [(1, "denied"), (0, "broken JSON"), (0, "null")])
def test_main_api_and_parse_failures(monkeypatch, capsys, code, output):
    monkeypatch.setattr(
        bootstrap.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, code, output, "sensitive detail"),
    )
    assert bootstrap.main([]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["ownership"] == "ownership_unknown"
    assert not result["claim_allowed"]
    assert "sensitive" not in json.dumps(result)
    assert "ready" not in result


def test_main_success_and_artifact_capture(monkeypatch, capsys, tmp_path):
    pending = iter([agent(), []])
    monkeypatch.setattr(
        bootstrap.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(next(pending)), ""),
    )
    assert bootstrap.main(["--artifact-dir", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["ownership"] == "known"
    assert json.loads((tmp_path / "agent-show.stdout").read_text())["id"] == "agent_natasha"


def test_artifact_write_failure_is_structured_unknown(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        bootstrap.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(agent()), ""),
    )
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("existing file")
    assert bootstrap.main(["--artifact-dir", str(blocked)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["ownership"] == "ownership_unknown"
    assert result["error"] == "native MAC artifact capture failed"
    assert not result["claim_allowed"]


def test_ready_read_failure_never_becomes_empty_queue(monkeypatch, capsys):
    pending = iter(
        [
            subprocess.CompletedProcess([], 0, json.dumps(agent()), ""),
            subprocess.CompletedProcess([], 1, "", "private API failure"),
        ]
    )
    monkeypatch.setattr(bootstrap.subprocess, "run", lambda *a, **k: next(pending))
    assert bootstrap.main([]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["ownership"] == "ownership_unknown"
    assert "ready" not in result
    assert "private" not in json.dumps(result)


@pytest.mark.parametrize(
    "state",
    [
        "claimed",
        "running",
        "needs_review",
        "stopped",
        "reviewing",
        "blocked",
        "waiting",
        "needs_input",
    ],
)
def test_owned_nonterminal_states_preserve_work_without_discovery(state):
    read, calls = reader(
        agent(current_task_id="task_selected", dispatch_hold=True),
        {"task": task(state=state, owner_agent_id="agent_natasha")},
    )
    result = bootstrap.bootstrap(read=read)
    assert result["owned_active"]["state"] == state
    assert result["next_step"] == "continue_owned_work_preserving_holds"
    assert result["dispatch_hold"] is True
    assert result["claim_allowed"] is False
    assert result["ready"] == []
    assert calls == [
        ["agent", "show", "agent_natasha"],
        ["task", "show", "task_selected", "--json"],
    ]


@pytest.mark.parametrize("status", [[], {}])
def test_structured_agent_status_emits_unknown_json(monkeypatch, capsys, status):
    monkeypatch.setattr(
        bootstrap.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(agent(status=status)), ""),
    )
    assert bootstrap.main([]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["ownership"] == "ownership_unknown"
    assert result["claim_allowed"] is False
    assert result["error"] == "agent status missing or invalid"
    assert "ready" not in result


def test_documented_bootstrap_command_uses_substituted_worker_identity(
    monkeypatch, capsys, tmp_path
):
    import shlex

    document = (PATH.parents[1] / "docs/worker-coding-cron.md").read_text()
    command = next(
        line
        for line in document.splitlines()
        if line.startswith("python3 /home/<user>/.hermes/scripts/worker_coding_bootstrap.py ")
    )
    calls = []
    pending = iter([agent(id="agent_worker", hermes_instance_id="hermes_worker"), []])

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, json.dumps(next(pending)), "")

    monkeypatch.setattr(bootstrap.subprocess, "run", run)
    args = shlex.split(command)[2:]
    args[args.index("--artifact-dir") + 1] = str(tmp_path)
    assert bootstrap.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["agent_id"] == "agent_worker"
    assert result["instance_id"] == "hermes_worker"
    assert calls[0] == ["mac", "agent", "show", "agent_worker"]
    assert result["claim_allowed"] is False
