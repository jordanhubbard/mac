"""Isolation tests for the extracted worker subprocess boundary."""

from __future__ import annotations

import builtins
import json
import os
import subprocess
import sys

import pytest

from mac.api_client import MacApiError
from mac.worker_subprocess import (
    SubprocessExecutor,
    _cargo_path_dirs,
    _cleanup_task_sandbox_after_timeout,
    _ensure_json_object,
    _terminate_process_tree,
)


def test_executor_requires_a_command() -> None:
    with pytest.raises(MacApiError, match="executor command is required"):
        SubprocessExecutor([])


def test_executor_starts_without_an_active_process() -> None:
    executor = SubprocessExecutor([sys.executable, "-c", "pass"])
    assert executor.has_active_process() is False
    assert executor.cancel_current() is False


def test_cancel_current_terminates_the_active_tree(monkeypatch) -> None:
    executor = SubprocessExecutor([sys.executable, "-c", "pass"])
    process = object()
    terminated = []
    monkeypatch.setattr("mac.worker_subprocess._terminate_process_tree", terminated.append)
    executor._active_process = process  # type: ignore[assignment]

    assert executor.cancel_current("operator stop") is True
    assert terminated == [process]
    assert executor._cancel_reason == "operator stop"


@pytest.mark.skipif(os.name != "posix", reason="POSIX signal/process-group regression")
@pytest.mark.parametrize("cancelled", [True, False])
def test_killed_executor_cleans_its_sandbox_before_returning(tmp_path, monkeypatch, cancelled):
    import signal
    import time
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setenv("MAC_OPENSHELL_SANDBOX", "1")
    monkeypatch.setenv("MAC_OPENSHELL_SANDBOX_NAME", "mac-task-killed")
    cleanups = []
    outcome = {"sandbox": "mac-task-killed", "deleted": False, "stopped": True}
    monkeypatch.setattr(
        "mac.worker_subprocess._cleanup_task_sandbox_after_timeout",
        lambda name, workspace: cleanups.append((name, workspace)) or outcome,
    )
    executor = SubprocessExecutor([sys.executable, "-c", "import time; time.sleep(10)"], timeout=15)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(executor, {"id": "task_killed", "metadata": {}}, tmp_path)
        deadline = time.monotonic() + 5
        while (
            not executor.has_active_process() and not future.done() and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        assert executor.has_active_process()
        if cancelled:
            assert executor.cancel_current("operator stop")
        else:
            os.kill(executor._active_process.pid, signal.SIGKILL)
        result = future.result(timeout=5)

    assert result.returncode < 0
    assert cleanups == [("mac-task-killed", tmp_path)]
    assert result.metadata["sandbox_cleanup"] == outcome


def test_executor_runs_command_and_emits_audit(tmp_path) -> None:
    records = []
    executor = SubprocessExecutor([sys.executable, "-c", "print('subprocess-ok')"], timeout=5)
    executor.audit_sink = records.append
    executor.audit_context = {"task_id": "task_test", "lease_id": "lease_test"}

    result = executor({"id": "task_test", "metadata": {}}, tmp_path)

    assert result.returncode == 0
    assert result.stdout.strip() == "subprocess-ok"
    assert [record["phase"] for record in records] == ["started", "completed"]
    assert records[-1]["task_id"] == "task_test"


def test_read_only_report_fences_git_credentials_without_repository_context(
    tmp_path, monkeypatch
) -> None:
    # Isolate the child-environment fence; approved-wrapper identity has its
    # own fail-closed tests and intentionally rejects this inline Python probe.
    monkeypatch.setattr(
        "mac.worker_subprocess._assert_approved_read_only_report_host_executor",
        lambda _argv, _environment: None,
    )
    monkeypatch.setenv("GH_TOKEN", "must-not-reach-child")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "credential.helper")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "!publish")
    monkeypatch.setenv("OPENAI_API_KEY", "model-credential")
    names = [
        "GH_TOKEN",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
        "GIT_TERMINAL_PROMPT",
        "MAC_TASK_REPO_ACCESS_SCHEMA",
        "MAC_TASK_REPO_ACCESS_MODE",
        "OPENAI_API_KEY",
    ]
    executor = SubprocessExecutor(
        [
            sys.executable,
            "-c",
            "import json, os; print(json.dumps({name: os.environ.get(name) for name in %r}))"
            % names,
        ],
        timeout=5,
    )
    task = {
        "id": "task_read_only_review",
        "metadata": {
            "deliverable": "report",
            "report_repository_access": {
                "schema": "mac.report_repository_access.v1",
                "mode": "read_only",
            },
        },
    }

    result = executor(task, tmp_path)
    child = json.loads(result.stdout)

    assert child["GH_TOKEN"] is None
    assert child["GIT_CONFIG_COUNT"] is None
    assert child["GIT_CONFIG_KEY_0"] is None
    assert child["GIT_CONFIG_VALUE_0"] is None
    assert child["GIT_CONFIG_GLOBAL"] == "/dev/null"
    assert child["GIT_CONFIG_SYSTEM"] == "/dev/null"
    assert child["GIT_TERMINAL_PROMPT"] == "0"
    assert child["MAC_TASK_REPO_ACCESS_SCHEMA"] == "mac.report_repository_access.v1"
    assert child["MAC_TASK_REPO_ACCESS_MODE"] == "read_only"
    assert child["OPENAI_API_KEY"] == "model-credential"


def test_executor_timeout_preserves_timeout_evidence(tmp_path) -> None:
    records = []
    executor = SubprocessExecutor(
        [sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.01
    )
    executor.audit_sink = records.append

    with pytest.raises(subprocess.TimeoutExpired):
        executor({"id": "task_timeout", "metadata": {}}, tmp_path)

    assert records[-1]["phase"] == "timeout"
    assert records[-1]["metadata"]["timeout_seconds"] == 0.01
    assert records[-1]["metadata"]["process_tree_terminated"] is True
    assert executor.has_active_process() is False


def test_process_tree_cleanup_reports_unverified_without_psutil(monkeypatch) -> None:
    real_import = builtins.__import__

    def import_without_psutil(name, *args, **kwargs):
        if name == "psutil":
            raise ImportError("psutil deliberately unavailable")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_psutil)
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert _terminate_process_tree(process, grace_seconds=0.2) is False
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()


def test_executor_timeout_harvests_and_deletes_exact_sandbox(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MAC_OPENSHELL_SANDBOX", "1")
    monkeypatch.setenv("MAC_OPENSHELL_SANDBOX_NAME", "mac-task-timeout")
    cleanups = []
    monkeypatch.setattr(
        "mac.worker_subprocess._cleanup_task_sandbox_after_timeout",
        lambda name, workspace: (
            cleanups.append((name, workspace))
            or {"sandbox": name, "harvested": True, "deleted": True}
        ),
    )
    executor = SubprocessExecutor(
        [sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.01
    )

    with pytest.raises(subprocess.TimeoutExpired) as caught:
        executor({"id": "task_timeout_sandbox", "metadata": {}}, tmp_path)

    assert cleanups == [("mac-task-timeout", tmp_path)]
    assert caught.value.process_tree_terminated is True
    assert caught.value.sandbox_cleanup == {
        "sandbox": "mac-task-timeout",
        "harvested": True,
        "deleted": True,
    }


@pytest.mark.parametrize("stopped", [False, True])
def test_executor_timeout_reports_failed_sandbox_delete_truthfully(
    tmp_path, monkeypatch, stopped
) -> None:
    monkeypatch.setenv("MAC_OPENSHELL_SANDBOX", "1")
    monkeypatch.setenv("MAC_OPENSHELL_SANDBOX_NAME", "mac-task-leaked")
    monkeypatch.setattr(
        "mac.worker_subprocess._cleanup_task_sandbox_after_timeout",
        lambda _name, _workspace: {"harvested": True, "deleted": False, "stopped": stopped},
    )
    executor = SubprocessExecutor(
        [sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.01
    )

    with pytest.raises(subprocess.TimeoutExpired) as caught:
        executor({"id": "task_timeout_leak", "metadata": {}}, tmp_path)

    assert caught.value.process_tree_terminated is stopped


def test_timeout_cleanup_retains_sandbox_when_harvest_fails(tmp_path, monkeypatch) -> None:
    deleted = []
    monkeypatch.setattr(
        "mac.executor_sandbox._sandbox_download",
        lambda _name, _workspace, _destination: False,
    )
    monkeypatch.setattr(
        "mac.executor_sandbox._sandbox_delete",
        lambda name: deleted.append(name) or True,
    )
    stopped = []
    monkeypatch.setattr(
        "mac.executor_sandbox._sandbox_stop", lambda name: stopped.append(name) or True
    )

    outcome = _cleanup_task_sandbox_after_timeout("mac-task-preserve", tmp_path)

    assert outcome == {
        "sandbox": "mac-task-preserve",
        "harvested": False,
        "deleted": False,
        "stopped": True,
        "error": "sandbox harvest did not complete; retained for recovery",
    }
    assert deleted == []
    assert stopped == ["mac-task-preserve"]


@pytest.mark.parametrize("harvest_raises", [True, False])
def test_timeout_cleanup_stops_after_harvest_exception_or_failed_delete(
    tmp_path, monkeypatch, harvest_raises
):
    events = []

    def harvest(*args):
        events.append("harvest")
        if harvest_raises:
            raise RuntimeError("download disconnected")
        return True

    monkeypatch.setattr("mac.executor_sandbox._sandbox_download", harvest)
    monkeypatch.setattr(
        "mac.executor_sandbox._sandbox_delete", lambda name: events.append("delete") or False
    )
    monkeypatch.setattr(
        "mac.executor_sandbox._sandbox_stop", lambda name: events.append("stop") or True
    )

    outcome = _cleanup_task_sandbox_after_timeout("mac-task-preserve", tmp_path)

    assert outcome["deleted"] is False
    assert outcome["stopped"] is True
    assert events == (["harvest", "stop"] if harvest_raises else ["harvest", "delete", "stop"])


def test_audit_failures_do_not_mask_task_execution() -> None:
    executor = SubprocessExecutor([sys.executable, "-c", "pass"])
    executor.audit_sink = lambda _record: (_ for _ in ()).throw(RuntimeError("sink"))
    executor._emit_audit({"phase": "started"})
    assert _ensure_json_object({"ok": True}) == {"ok": True}
    assert _ensure_json_object("not-json") == {}


def test_cargo_path_dirs_only_returns_existing_dirs(tmp_path, monkeypatch) -> None:
    cargo_home = tmp_path / "cargo"
    (cargo_home / "bin").mkdir(parents=True)
    monkeypatch.setenv("CARGO_HOME", str(cargo_home))

    dirs = _cargo_path_dirs()

    assert dirs[0] == str(cargo_home / "bin")
    # Nonexistent system dirs must not be returned.
    assert all(os.path.isdir(entry) for entry in dirs)


def test_cargo_path_dirs_falls_back_to_home_cargo(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("CARGO_HOME", raising=False)
    home = tmp_path / "home"
    (home / ".cargo" / "bin").mkdir(parents=True)
    monkeypatch.setattr("mac.worker_subprocess.Path.home", classmethod(lambda cls: home))

    dirs = _cargo_path_dirs()

    assert str(home / ".cargo" / "bin") in dirs


def test_cargo_path_dirs_respects_cargo_home(tmp_path, monkeypatch) -> None:
    cargo_home = tmp_path / "custom-cargo"
    (cargo_home / "bin").mkdir(parents=True)
    monkeypatch.setenv("CARGO_HOME", str(cargo_home))
    monkeypatch.setattr(
        "mac.worker_subprocess.Path.home",
        classmethod(lambda cls: tmp_path / "unused-home"),
    )

    dirs = _cargo_path_dirs()

    assert str(cargo_home / "bin") in dirs
    assert str(tmp_path / "unused-home" / ".cargo" / "bin") not in dirs


def test_executor_prepends_cargo_dirs_to_child_path(tmp_path, monkeypatch) -> None:
    cargo_home = tmp_path / "cargo"
    cargo_bin = cargo_home / "bin"
    cargo_bin.mkdir(parents=True)
    monkeypatch.setenv("CARGO_HOME", str(cargo_home))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    original_environ_path = os.environ["PATH"]

    executor = SubprocessExecutor(
        [
            sys.executable,
            "-c",
            "import os; print(os.environ['PATH'])",
        ],
        timeout=10,
    )

    result = executor({"id": "task_path", "metadata": {}}, tmp_path)

    child_path = result.stdout.strip()
    entries = child_path.split(os.pathsep)
    assert entries[0] == str(cargo_bin)
    # Existing entries and their order are preserved after the injected dirs.
    assert entries[-2:] == ["/usr/bin", "/bin"]
    # os.environ itself must not be mutated.
    assert os.environ["PATH"] == original_environ_path


def test_executor_does_not_duplicate_existing_cargo_dir(tmp_path, monkeypatch) -> None:
    cargo_home = tmp_path / "cargo"
    cargo_bin = cargo_home / "bin"
    cargo_bin.mkdir(parents=True)
    monkeypatch.setenv("CARGO_HOME", str(cargo_home))
    monkeypatch.setenv("PATH", f"{cargo_bin}:/usr/bin:/bin")

    executor = SubprocessExecutor(
        [
            sys.executable,
            "-c",
            "import os; print(os.environ['PATH'])",
        ],
        timeout=10,
    )

    result = executor({"id": "task_path_dup", "metadata": {}}, tmp_path)

    entries = result.stdout.strip().split(os.pathsep)
    assert entries.count(str(cargo_bin)) == 1


def test_executor_injects_home_cargo_dir_when_cargo_home_unset(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("CARGO_HOME", raising=False)
    home = tmp_path / "home"
    cargo_bin = home / ".cargo" / "bin"
    cargo_bin.mkdir(parents=True)
    monkeypatch.setattr("mac.worker_subprocess.Path.home", classmethod(lambda cls: home))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")

    executor = SubprocessExecutor(
        [
            sys.executable,
            "-c",
            "import os; print(os.environ['PATH'])",
        ],
        timeout=10,
    )

    result = executor({"id": "task_home_cargo", "metadata": {}}, tmp_path)

    entries = result.stdout.strip().split(os.pathsep)
    assert entries[0] == str(cargo_bin)
    assert entries[-2:] == ["/usr/bin", "/bin"]


def test_executor_does_not_inject_nonexistent_cargo_dir(tmp_path, monkeypatch) -> None:
    # CARGO_HOME and Path.home() both point at directories whose cargo bin/ does
    # not exist on disk, so no cargo dir may be injected into the child PATH.
    cargo_home = tmp_path / "missing-cargo"
    monkeypatch.setenv("CARGO_HOME", str(cargo_home))
    monkeypatch.setattr(
        "mac.worker_subprocess.Path.home",
        classmethod(lambda cls: tmp_path / "unused-home"),
    )
    # Isolate the child PATH from host system dirs (e.g. /usr/local/bin) that are
    # also cargo candidates, so this assertion is host-independent.
    sentinel = tmp_path / "orig-path"
    sentinel.mkdir()
    monkeypatch.setenv("PATH", str(sentinel))

    executor = SubprocessExecutor(
        [
            sys.executable,
            "-c",
            "import os; print(os.environ['PATH'])",
        ],
        timeout=10,
    )

    result = executor({"id": "task_missing_cargo", "metadata": {}}, tmp_path)

    entries = result.stdout.strip().split(os.pathsep)
    # The non-existent cargo candidate must be absent from the child PATH.
    assert str(cargo_home / "bin") not in entries
    assert str(tmp_path / "unused-home" / ".cargo" / "bin") not in entries
    # The original PATH entry is preserved.
    assert str(sentinel) in entries
