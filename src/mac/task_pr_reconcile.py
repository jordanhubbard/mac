"""Find active MAC tasks whose explicit GitHub pull request evidence merged."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Iterable, Mapping
from typing import Any

_PULL_URL = re.compile(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/pull/[0-9]+")
_TERMINAL_STATES = {"completed", "cancelled"}


def _walk_strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for child in value.values():
            yield from _walk_strings(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _walk_strings(child)


def pull_request_urls(task: Mapping[str, Any]) -> list[str]:
    """Return sorted, unique, explicit GitHub pull request URLs in a task record."""
    return sorted(
        {match.group(0) for text in _walk_strings(task) for match in _PULL_URL.finditer(text)}
    )


def merged_pr_candidates(
    tasks: Iterable[Mapping[str, Any]],
    pull_request_states: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Return active task/PR pairs whose queried pull request is merged."""
    candidates: list[dict[str, Any]] = []
    for task in tasks:
        state = str(task.get("state") or "").lower()
        if state in _TERMINAL_STATES:
            continue
        for url in pull_request_urls(task):
            pull_request = pull_request_states.get(url) or {}
            if str(pull_request.get("state") or "").upper() != "MERGED":
                continue
            candidates.append(
                {
                    "task_id": task.get("id"),
                    "task_state": state,
                    "pull_request_url": url,
                    "merged_at": pull_request.get("mergedAt"),
                }
            )
    return candidates


def query_pull_request_states(urls: Iterable[str], *, run=None) -> dict[str, dict[str, Any]]:
    """Query GitHub once per unique pull request URL."""
    execute = run or _run_command
    states: dict[str, dict[str, Any]] = {}
    for url in sorted(set(urls)):
        states[url] = json.loads(execute(["gh", "pr", "view", url, "--json", "state,mergedAt"]))
    return states


def _has_exact_task_identity(text: str, task_id: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9_]){re.escape(task_id)}(?![A-Za-z0-9_])", text) is not None


def query_task_pull_requests(task_id: str, *, repository: str, run=None) -> list[dict[str, Any]]:
    """Return merged pull requests whose body names the exact task identity."""
    execute = run or _run_command
    pull_requests = json.loads(
        execute(
            [
                "gh",
                "pr",
                "list",
                "--repo",
                repository,
                "--state",
                "merged",
                "--search",
                task_id,
                "--json",
                "url,state,mergedAt,body",
            ]
        )
    )
    return [
        pull_request
        for pull_request in pull_requests
        if _has_exact_task_identity(str(pull_request.get("body") or ""), task_id)
    ]


def _run_command(command: list[str]) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def reconcile_report(
    tasks: Iterable[Mapping[str, Any]], *, repository: str | None = None, run=None
) -> dict[str, Any]:
    """Build a read-only reconciliation report for the supplied task records."""
    records = list(tasks)
    active_records = [
        task for task in records if str(task.get("state") or "").lower() not in _TERMINAL_STATES
    ]
    urls = [url for task in active_records for url in pull_request_urls(task)]
    states = query_pull_request_states(urls, run=run)
    candidates = merged_pr_candidates(active_records, states)
    matched = {(candidate["task_id"], candidate["pull_request_url"]) for candidate in candidates}
    if repository:
        for task in active_records:
            state = str(task.get("state") or "").lower()
            task_id = str(task.get("id") or "")
            if not task_id:
                continue
            for pull_request in query_task_pull_requests(task_id, repository=repository, run=run):
                url = str(pull_request.get("url") or "")
                if (task_id, url) in matched:
                    continue
                matched.add((task_id, url))
                candidates.append(
                    {
                        "task_id": task_id,
                        "task_state": state,
                        "pull_request_url": url,
                        "merged_at": pull_request.get("mergedAt"),
                        "match_source": "task_identity",
                    }
                )
    return {
        "schema": "mac.task_pr_reconcile.v1",
        "scanned_task_count": len(records),
        "queried_pull_request_count": len(states),
        "candidates": candidates,
    }
