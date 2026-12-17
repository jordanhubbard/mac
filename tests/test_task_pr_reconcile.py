from mac.task_pr_reconcile import merged_pr_candidates, pull_request_urls


def test_pull_request_urls_only_extracts_explicit_github_pull_urls():
    task = {
        "description": "Fixed by https://github.com/jordanhubbard/mac/pull/1256; issue #99 is unrelated.",
        "evidence": [{"uri": "https://github.com/jordanhubbard/mac/pull/1240"}],
    }

    assert pull_request_urls(task) == [
        "https://github.com/jordanhubbard/mac/pull/1240",
        "https://github.com/jordanhubbard/mac/pull/1256",
    ]


def test_merged_pr_candidates_reports_only_active_tasks_with_merged_evidence():
    tasks = [
        {
            "id": "task_open",
            "state": "open",
            "description": "PR https://github.com/jordanhubbard/mac/pull/1256",
        },
        {
            "id": "task_done",
            "state": "completed",
            "description": "PR https://github.com/jordanhubbard/mac/pull/1256",
        },
        {
            "id": "task_unmerged",
            "state": "open",
            "description": "PR https://github.com/jordanhubbard/mac/pull/1257",
        },
    ]
    states = {
        "https://github.com/jordanhubbard/mac/pull/1256": {
            "state": "MERGED",
            "mergedAt": "2026-12-08T10:29:36Z",
        },
        "https://github.com/jordanhubbard/mac/pull/1257": {"state": "OPEN", "mergedAt": None},
    }

    assert merged_pr_candidates(tasks, states) == [
        {
            "task_id": "task_open",
            "task_state": "open",
            "pull_request_url": "https://github.com/jordanhubbard/mac/pull/1256",
            "merged_at": "2026-12-08T10:29:36Z",
        }
    ]


def test_query_pull_request_states_deduplicates_urls_and_reads_gh_json():
    from mac.task_pr_reconcile import query_pull_request_states

    calls = []

    def run(command):
        calls.append(command)
        return '{"state":"MERGED","mergedAt":"2026-12-08T10:29:36Z"}'

    url = "https://github.com/jordanhubbard/mac/pull/1256"
    assert query_pull_request_states([url, url], run=run) == {
        url: {"state": "MERGED", "mergedAt": "2026-12-08T10:29:36Z"}
    }
    assert calls == [["gh", "pr", "view", url, "--json", "state,mergedAt"]]


def test_reconcile_report_combines_task_discovery_with_pr_queries():
    from mac.task_pr_reconcile import reconcile_report

    tasks = [
        {
            "id": "task_open",
            "state": "open",
            "description": "PR https://github.com/jordanhubbard/mac/pull/1256",
        }
    ]

    report = reconcile_report(
        tasks,
        run=lambda command: '{"state":"MERGED","mergedAt":"2026-12-08T10:29:36Z"}',
    )

    assert report == {
        "schema": "mac.task_pr_reconcile.v1",
        "scanned_task_count": 1,
        "queried_pull_request_count": 1,
        "candidates": [
            {
                "task_id": "task_open",
                "task_state": "open",
                "pull_request_url": "https://github.com/jordanhubbard/mac/pull/1256",
                "merged_at": "2026-12-08T10:29:36Z",
            }
        ],
    }


def test_query_task_pull_requests_matches_exact_task_identity():
    from mac.task_pr_reconcile import query_task_pull_requests

    calls = []

    def run(command):
        calls.append(command)
        return '[{"url":"https://github.com/jordanhubbard/mac/pull/1259","state":"MERGED","mergedAt":"2026-12-08T14:25:31Z","body":"Fixes task_8705dfa91abc49088cd7a4a19af7aacf."},{"url":"https://github.com/jordanhubbard/mac/pull/1260","state":"MERGED","mergedAt":"2026-12-08T15:00:00Z","body":"Fixes task_8705dfa91abc49088cd7a4a19af7aacf_extra."}]'

    task_id = "task_8705dfa91abc49088cd7a4a19af7aacf"
    assert query_task_pull_requests(task_id, repository="jordanhubbard/mac", run=run) == [
        {
            "url": "https://github.com/jordanhubbard/mac/pull/1259",
            "state": "MERGED",
            "mergedAt": "2026-12-08T14:25:31Z",
            "body": f"Fixes {task_id}.",
        }
    ]
    assert calls == [
        [
            "gh",
            "pr",
            "list",
            "--repo",
            "jordanhubbard/mac",
            "--state",
            "merged",
            "--search",
            task_id,
            "--json",
            "url,state,mergedAt,body",
        ]
    ]


def test_reconcile_report_discovers_merged_pr_by_task_identity_without_embedded_url():
    from mac.task_pr_reconcile import reconcile_report

    task_id = "task_8705dfa91abc49088cd7a4a19af7aacf"

    def run(command):
        assert command[:3] == ["gh", "pr", "list"]
        return f"[{ {'url': 'https://github.com/jordanhubbard/mac/pull/1259', 'state': 'MERGED', 'mergedAt': '2026-12-08T14:25:31Z', 'body': f'Consolidates repair for {task_id}.'} }]".replace(
            "'", '"'
        )

    report = reconcile_report(
        [{"id": task_id, "state": "open", "description": "Transport is broken."}],
        repository="jordanhubbard/mac",
        run=run,
    )

    assert report["candidates"] == [
        {
            "task_id": task_id,
            "task_state": "open",
            "pull_request_url": "https://github.com/jordanhubbard/mac/pull/1259",
            "merged_at": "2026-12-08T14:25:31Z",
            "match_source": "task_identity",
        }
    ]


def test_task_reconcile_cli_reads_task_json_and_prints_report(tmp_path, monkeypatch, capsys):
    from mac import cli

    task_file = tmp_path / "tasks.json"
    task_file.write_text(
        '[{"id":"task_open","state":"open","description":"PR https://github.com/jordanhubbard/mac/pull/1256"}]'
    )
    monkeypatch.setattr(
        "mac.task_pr_reconcile._run_command",
        lambda command: '{"state":"MERGED","mergedAt":"2026-12-08T10:29:36Z"}',
    )

    cli.main(["task", "reconcile-merged-prs", str(task_file)])

    report = __import__("json").loads(capsys.readouterr().out)
    assert report["candidates"] == [
        {
            "task_id": "task_open",
            "task_state": "open",
            "pull_request_url": "https://github.com/jordanhubbard/mac/pull/1256",
            "merged_at": "2026-12-08T10:29:36Z",
        }
    ]


def test_task_reconcile_cli_accepts_task_list_envelope(tmp_path, monkeypatch, capsys):
    from mac import cli

    task_file = tmp_path / "tasks.json"
    task_file.write_text('{"tasks": [{"id": "task_open", "state": "open"}]}')
    monkeypatch.setattr("mac.task_pr_reconcile._run_command", lambda command: "[]")

    cli.main(
        [
            "task",
            "reconcile-merged-prs",
            str(task_file),
            "--repository",
            "jordanhubbard/mac",
        ]
    )

    report = __import__("json").loads(capsys.readouterr().out)
    assert report["scanned_task_count"] == 1
    assert report["candidates"] == []


def test_identity_discovery_is_not_hidden_by_unmerged_explicit_url():
    import json
    from mac.task_pr_reconcile import reconcile_report

    explicit = "https://github.com/example/project/pull/1"
    merged = "https://github.com/example/project/pull/2"
    calls = []

    def run(command):
        calls.append(command)
        if command[2] == "view":
            return json.dumps({"state": "OPEN", "mergedAt": None})
        return json.dumps(
            [
                {
                    "url": merged,
                    "state": "MERGED",
                    "mergedAt": "2026-12-15T00:00:00Z",
                    "body": "Fixes task_open.",
                }
            ]
        )

    report = reconcile_report(
        [{"id": "task_open", "state": "open", "description": explicit}],
        repository="example/project",
        run=run,
    )

    assert report["candidates"] == [
        {
            "task_id": "task_open",
            "task_state": "open",
            "pull_request_url": merged,
            "merged_at": "2026-12-15T00:00:00Z",
            "match_source": "task_identity",
        }
    ]
    assert len(calls) == 2


def test_identity_discovery_deduplicates_explicit_and_repeated_matches():
    import json
    from mac.task_pr_reconcile import reconcile_report

    explicit = "https://github.com/example/project/pull/1"
    discovered = "https://github.com/example/project/pull/2"

    def run(command):
        if command[2] == "view":
            return json.dumps({"state": "MERGED", "mergedAt": "2026-12-15T00:00:00Z"})
        return json.dumps(
            [
                {
                    "url": url,
                    "state": "MERGED",
                    "mergedAt": "2026-12-15T00:00:00Z",
                    "body": "Fixes task_open.",
                }
                for url in [explicit, discovered, discovered]
            ]
        )

    task = {"id": "task_open", "state": "open", "description": explicit}
    report = reconcile_report([task], repository="example/project", run=run)

    identities = [(c["task_id"], c["pull_request_url"]) for c in report["candidates"]]
    assert set(identities) == {("task_open", explicit), ("task_open", discovered)}
    assert identities.count(("task_open", discovered)) == 1


def test_reconcile_report_skips_terminal_task_github_queries():
    from mac.task_pr_reconcile import reconcile_report

    def unexpected_query(command):
        raise AssertionError(f"Terminal task triggered GitHub query: {command}")

    tasks = [
        {
            "id": f"task_{state}",
            "state": state,
            "description": "https://github.com/example/project/pull/1",
        }
        for state in ("completed", "cancelled", "COMPLETED")
    ]
    assert reconcile_report(iter(tasks), repository="example/project", run=unexpected_query) == {
        "schema": "mac.task_pr_reconcile.v1",
        "scanned_task_count": 3,
        "queried_pull_request_count": 0,
        "candidates": [],
    }


def test_reconcile_report_queries_only_active_explicit_urls():
    from mac.task_pr_reconcile import reconcile_report

    active_url = "https://github.com/example/project/pull/1"
    calls = []

    def run(command):
        calls.append(command)
        return '{"state": "MERGED", "mergedAt": "2026-12-15T00:00:00Z"}'

    tasks = [
        {
            "id": "task_done",
            "state": "completed",
            "description": "https://github.com/example/project/pull/2",
        },
        {"id": "task_open", "state": "open", "description": active_url},
        {"id": "task_shared", "state": "cancelled", "description": active_url},
    ]
    report = reconcile_report(iter(tasks), run=run)
    assert calls == [["gh", "pr", "view", active_url, "--json", "state,mergedAt"]]
    assert report["scanned_task_count"] == 3
    assert report["queried_pull_request_count"] == 1
    assert [c["task_id"] for c in report["candidates"]] == ["task_open"]
