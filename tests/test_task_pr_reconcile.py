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
