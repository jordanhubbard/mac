"""CLI coverage for the read-only merged-PR reconciliation report."""

from __future__ import annotations

import io
import json
import sys

import pytest

from mac.cli import main


def _run(tmp_path, *args):
    out = io.StringIO()
    old = sys.stdout
    sys.stdout = out
    try:
        rc = main(["--json", *args])
    finally:
        sys.stdout = old
    raw = out.getvalue().strip()
    return rc, (json.loads(raw) if raw else None)


def test_reconcile_merged_prs_reports_empty_task_file(tmp_path):
    tasks = tmp_path / "tasks.json"
    tasks.write_text('{"tasks": []}', encoding="utf-8")

    rc, report = _run(tmp_path, "task", "reconcile-merged-prs", str(tasks))

    assert rc in (None, 0)
    assert report == {
        "schema": "mac.task_pr_reconcile.v1",
        "scanned_task_count": 0,
        "queried_pull_request_count": 0,
        "candidates": [],
    }


def test_reconcile_merged_prs_scans_live_active_tasks_without_json_file(monkeypatch):
    class Task:
        def to_dict(self):
            return {"id": "task_open", "state": "open", "description": "no PR URL"}

    class Plane:
        def list_tasks(self, state, *, project, limit, view):
            assert "open" in state and "reviewing" in state and "completed" not in state
            assert project == "mac"
            assert limit is None
            assert view == "summary"
            return [Task()]

    monkeypatch.setattr("mac.cli._plane", lambda args: Plane())
    monkeypatch.setattr("mac.cli._effective_read_project", lambda args: "mac")
    monkeypatch.setattr("mac.task_pr_reconcile._run_command", lambda command: "[]")

    rc, report = _run(
        None,
        "task",
        "reconcile-merged-prs",
        "--repository",
        "jordanhubbard/mac",
    )

    assert rc in (None, 0)
    assert report["scanned_task_count"] == 1
    assert report["candidates"] == []


def test_reconcile_file_filters_terminal_tasks_before_url_and_identity_queries(
    tmp_path, monkeypatch
):
    active_url = "https://github.com/example/project/pull/1"
    tasks = tmp_path / "tasks.json"
    tasks.write_text(
        json.dumps(
            [
                {"id": "task_open", "state": "open", "description": active_url},
                {
                    "id": "task_done",
                    "state": "COMPLETED",
                    "description": "https://github.com/example/project/pull/2",
                },
                {"id": "task_cancelled", "state": "cancelled", "description": active_url},
            ]
        ),
        encoding="utf-8",
    )
    calls = []

    def run(command):
        calls.append(command)
        if command[:3] == ["gh", "pr", "view"]:
            assert command[3] == active_url
            return json.dumps({"state": "MERGED", "mergedAt": "2026-12-19T00:00:00Z"})
        assert command[:3] == ["gh", "pr", "list"]
        assert command[command.index("--search") + 1] == "task_open"
        return "[]"

    monkeypatch.setattr("mac.task_pr_reconcile._run_command", run)
    rc, report = _run(
        tmp_path,
        "task",
        "reconcile-merged-prs",
        str(tasks),
        "--repository",
        "example/project",
    )

    assert rc in (None, 0)
    assert len(calls) == 2
    assert report == {
        "schema": "mac.task_pr_reconcile.v1",
        "scanned_task_count": 3,
        "queried_pull_request_count": 1,
        "candidates": [
            {
                "task_id": "task_open",
                "task_state": "open",
                "pull_request_url": active_url,
                "merged_at": "2026-12-19T00:00:00Z",
            }
        ],
    }


@pytest.mark.parametrize("repository", [None, "example/project"])
def test_reconcile_terminal_only_file_never_invokes_github(tmp_path, monkeypatch, repository):
    tasks = tmp_path / "tasks.json"
    tasks.write_text(
        json.dumps(
            {
                "tasks": [
                    {
                        "id": f"task_{state}",
                        "state": state,
                        "description": "https://github.com/example/project/pull/1",
                    }
                    for state in ("completed", "cancelled", "COMPLETED", "CANCELLED")
                ]
            }
        ),
        encoding="utf-8",
    )

    def unexpected_query(command):
        pytest.fail(f"Terminal-only CLI input invoked GitHub: {command}")

    monkeypatch.setattr("mac.task_pr_reconcile._run_command", unexpected_query)
    args = ["task", "reconcile-merged-prs", str(tasks)]
    if repository:
        args.extend(["--repository", repository])
    rc, report = _run(tmp_path, *args)

    assert rc in (None, 0)
    assert report == {
        "schema": "mac.task_pr_reconcile.v1",
        "scanned_task_count": 4,
        "queried_pull_request_count": 0,
        "candidates": [],
    }
