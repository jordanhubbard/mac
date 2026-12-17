"""CLI coverage for the read-only merged-PR reconciliation report."""

from __future__ import annotations

import io
import json
import sys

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
