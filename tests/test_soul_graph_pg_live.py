"""A loaded soul graph must not pin vacuum while a model keeps it in memory."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import uuid
import time

import psycopg
from psycopg.pq import TransactionStatus
import pytest

from mac.soul_graph_pg import SoulGraphPG
from mac.test_support import test_dsn as pg_test_dsn
from tests.pg_worker_databases import WorkerDatabases


def _source_identity() -> dict[str, str]:
    source = Path(__file__).resolve()
    return {
        "path": "tests/test_soul_graph_pg_live.py",
        "sha256": "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest(),
        "prepared_head": os.environ.get("MAC_TASK_REPO_BASE_SHA", "unknown")[:40],
    }


def _write_failure_diagnostic(workspace: Path, payload: dict) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    target = workspace / "soul-graph-pg-failure.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n")
    temporary.replace(target)


def _retain_failed_observation(workspace: Path, observation: tuple, expected: tuple, payload: dict):
    if observation != expected:
        _write_failure_diagnostic(workspace, payload)
    assert observation == expected


@pytest.fixture
def soul_database(request):
    databases = WorkerDatabases(pg_test_dsn())
    request.addfinalizer(databases.close)
    dsn = databases.create()
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("""
            CREATE TABLE soul_nodes (
                id text PRIMARY KEY, content text, tags text[], parents text[],
                pinned boolean, score float8 DEFAULT 0,
                created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now(),
                last_accessed timestamptz DEFAULT now(), access_count integer DEFAULT 0,
                metadata jsonb DEFAULT '{}', agent text);
            CREATE TABLE soul_edges (
                parent_id text, child_id text, relation text,
                PRIMARY KEY (parent_id,child_id,relation));
            INSERT INTO soul_nodes(id,content,tags,parents,pinned,agent) VALUES
                ('root','Root observation',ARRAY['test'],ARRAY[]::text[],true,'agent-a'),
                ('child','Child observation',ARRAY['test'],ARRAY['root'],false,'agent-a'),
                ('peer','Peer observation',ARRAY['test'],ARRAY[]::text[],false,'agent-b');
            INSERT INTO soul_edges VALUES ('root','child','supports');
        """)
        yield conn, dsn


@pytest.mark.parametrize("cross_agent", [False, True])
def test_loaded_graph_releases_snapshot_and_remains_writable(soul_database, cross_agent):
    observer, dsn = soul_database
    graph = SoulGraphPG.from_pg(dsn, "agent-a", cross_agent=cross_agent)
    try:
        assert set(graph.nodes) == ({"root", "child", "peer"} if cross_agent else {"root", "child"})
        assert graph.nodes["child"].metadata["parent_rels"]["root"] == "supports"
        client_status = graph._pg_conn.info.transaction_status
        assert client_status == TransactionStatus.IDLE
        expected = ("idle", None, None)
        # pg_stat_activity is reported asynchronously from the backend, so the
        # observer can briefly see a stale xact_start after the client already
        # sees IDLE (#1225). Poll briefly; keep the first observation so a real
        # failure still reports exactly what was seen first.
        deadline = time.monotonic() + 5
        first = None
        while True:
            observed_at = datetime.now(timezone.utc)
            row = observer.execute(
                """SELECT state, backend_xmin, xact_start, backend_start, state_change
                   FROM pg_stat_activity WHERE pid=%s""",
                (graph._pg_conn.info.backend_pid,),
            ).fetchone()
            first = first or (observed_at, row)
            if tuple(row[:3]) == expected or time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        state, xmin, started, backend_start, state_change = row
        observation = (state, xmin, started)
        first_observed_at, first_row = first
        if observation != expected:
            settings = dict(
                observer.execute(
                    """SELECT name, setting FROM pg_settings
                       WHERE name IN ('server_version_num', 'track_activities',
                                      'track_activity_query_size') ORDER BY name"""
                ).fetchall()
            )
            diagnostic = {
                "schema": "mac.soul_graph_pg_failure.v1",
                "assertion": {
                    "expected": list(expected),
                    "observed": list(observation),
                    "parameter": {"cross_agent": cross_agent},
                },
                "first_observation": {
                    "observed_at": first_observed_at.isoformat(),
                    "first_row": [first_row[0], first_row[1], first_row[2]],
                    "final_observed_at": observed_at.isoformat(),
                    "backend_pid": graph._pg_conn.info.backend_pid,
                    "backend_start": backend_start,
                    "state_change": state_change,
                    "client_transaction_status": client_status.name,
                },
                "runtime": {
                    "postgresql": settings,
                    "psycopg": psycopg.__version__,
                    "python": platform.python_version(),
                },
                "source": _source_identity(),
            }
        else:
            diagnostic = {}
        _retain_failed_observation(
            Path(os.environ.get("MAC_TASK_WORKSPACE", Path.cwd())),
            observation,
            expected,
            diagnostic,
        )
        # The retained connection still groups node and edge writes and commits
        # them together; the fix must not turn each save statement into autocommit.
        assert not graph._pg_conn.autocommit
        node = graph.add("New observation", parents=["root"], node_id="new-node")
        assert graph.save_pg() == 2
        assert graph._pg_conn.info.transaction_status == TransactionStatus.IDLE
        assert observer.execute(
            "SELECT content FROM soul_nodes WHERE id=%s", (node.id,)
        ).fetchone() == ("New observation",)
        assert observer.execute(
            "SELECT relation FROM soul_edges WHERE child_id='new-node'"
        ).fetchone() == ("child",)
    finally:
        graph._pg_conn.close()


def test_failed_observation_remains_failed_and_is_retained(tmp_path):
    observed = ("idle", None, "2026-11-30T11:59:24.307051Z")
    expected = ("idle", None, None)
    payload = {
        "assertion": {"observed": list(observed), "expected": list(expected)},
        "first_observation": {"client_transaction_status": "IDLE"},
    }

    with pytest.raises(AssertionError):
        _retain_failed_observation(tmp_path, observed, expected, payload)

    retained = json.loads((tmp_path / "soul-graph-pg-failure.json").read_text())
    assert retained["assertion"] == payload["assertion"]


def test_failed_load_closes_its_database_connection(soul_database):
    observer, dsn = soul_database
    observer.execute("DROP TABLE soul_edges")
    application = "soul-load-failure-" + uuid.uuid4().hex
    dsn += "&application_name=" + application
    # Keep the exception traceback alive so GC cannot accidentally hide a leaked
    # connection from an incomplete load.
    with pytest.raises(psycopg.errors.UndefinedTable) as failure:
        SoulGraphPG.from_pg(dsn, "agent-a")
    assert failure.value
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        count = observer.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE application_name=%s", (application,)
        ).fetchone()[0]
        if count == 0:
            break
        time.sleep(0.01)
    else:
        raise AssertionError("failed load retained its database connection")


@pytest.mark.parametrize("backend_mode", ["hybrid", "local-fallback", "recovery"])
@pytest.mark.parametrize("holdout_percent", [0, 100], ids=["treatment", "control"])
def test_hybrid_stdio_commits_touches_to_real_postgres(
    soul_database, tmp_path, holdout_percent, backend_mode
):
    import subprocess
    import sys
    import threading
    from queue import Empty, Queue

    observer, dsn = soul_database
    script = """
import runpy
from mac import semantic_world_search as search

calls = 0

def fixture_search(query, *, limit, db_url, token=""):
    global calls
    calls += 1
    assert query == "child"
    assert limit == 1
    assert not token
    if BACKEND_MODE == "local-fallback" or (BACKEND_MODE == "recovery" and calls == 2):
        raise RuntimeError("fixture search backend temporarily unavailable")
    return [search.SearchResult(
        id="child", agent="agent-a", content="Child observation",
        tags=["test"], score=0.25, method="hybrid", rank=1,
    )]

search.hybrid_search = fixture_search
runpy.run_module("mac.soul_mcp", run_name="__main__")
""".replace("BACKEND_MODE", repr(backend_mode))
    env = {key: value for key, value in os.environ.items() if key in {"PATH", "LANG", "LC_ALL"}}
    env.update(
        HOME=str(tmp_path),
        XDG_CONFIG_HOME=str(tmp_path / ".config"),
        PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
        MAC_CONTACT_SURFACE_HOLDOUT_PERCENT=str(holdout_percent),
    )
    process = subprocess.Popen(
        [sys.executable, "-u", "-c", script, "--pg-url", dsn, "--agent", "agent-a"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    replies = Queue()

    def read_replies():
        for line in process.stdout:
            replies.put(line)

    reader = threading.Thread(target=read_replies, daemon=True)
    reader.start()
    try:
        request_ids = [1, 2, 3] if backend_mode == "recovery" else [1, 2]
        for request_id in request_ids:
            request = {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {
                    "name": "soul_search",
                    "arguments": {
                        "query": "child",
                        "limit": 1,
                    },
                },
            }
            process.stdin.write(json.dumps(request) + "\n")
            process.stdin.flush()
            try:
                reply = json.loads(replies.get(timeout=10))
            except Empty:
                pytest.fail("PG search response did not arrive before stdin EOF")
            assert reply["id"] == request_id
            assert reply["jsonrpc"] == "2.0"
            result = reply["result"]
            assert not result.get("isError"), result
            fallback_expected = backend_mode == "local-fallback" or (
                backend_mode == "recovery" and request_id == 2
            )
            if fallback_expected:
                assert result["_hybrid_unavailable"] == (
                    "fixture search backend temporarily unavailable"
                )
            else:
                assert "_hybrid_unavailable" not in result
            payload = json.loads(result["content"][0]["text"])
            if isinstance(payload, dict):
                payload = payload["result"]
            if fallback_expected:
                assert [hit["id"] for hit in payload] == ["child"]
                assert payload[0]["content"] == "Child observation"
                assert payload[0]["tags"] == ["test"]
            else:
                assert [
                    {key: hit[key] for key in ("id", "agent", "score", "method", "rank")}
                    for hit in payload
                ] == [
                    {
                        "id": "child",
                        "agent": "agent-a",
                        "score": 0.25,
                        "method": "hybrid",
                        "rank": 1,
                    }
                ]
            assert process.poll() is None
            assert not process.stdin.closed
            assert observer.execute(
                "SELECT id, access_count, agent FROM soul_nodes ORDER BY id"
            ).fetchall() == [
                ("child", request_id, "agent-a"),
                ("peer", 0, "agent-b"),
                ("root", 0, "agent-a"),
            ]
        process.stdin.close()
        assert process.wait(timeout=10) == 0
        assert process.stderr.read() == ""
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)
        process.stdin.close()
        reader.join(timeout=5)
        process.stdout.close()
        process.stderr.close()
    assert not reader.is_alive()
    assert replies.empty()

    # A fresh CLI process must read the committed counts, not just retain them
    # in the original in-memory graph. No JSON backup participates in restart.
    restarted = subprocess.run(
        [sys.executable, "-u", "-c", script, "--pg-url", dsn, "--agent", "agent-a"],
        input="\n".join(
            json.dumps(request)
            for request in [
                {
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {
                        "name": "soul_search",
                        "arguments": {"query": "child", "limit": 1},
                    },
                },
            ]
        )
        + "\n",
        capture_output=True,
        text=True,
        timeout=10,
        env=env,
        check=True,
    )
    assert restarted.stderr == ""
    restarted_replies = [json.loads(line) for line in restarted.stdout.splitlines()]
    assert [reply["id"] for reply in restarted_replies] == [11]
    for reply in restarted_replies:
        assert reply["jsonrpc"] == "2.0"
        assert not reply["result"].get("isError"), reply
    # The next search persists the increment on top of the prior process,
    # proving load/save roundtrip rather than only database writes.
    result = restarted_replies[0]["result"]
    if backend_mode == "local-fallback":
        assert result["_hybrid_unavailable"] == "fixture search backend temporarily unavailable"
    else:
        assert "_hybrid_unavailable" not in result
    payload = json.loads(result["content"][0]["text"])
    if isinstance(payload, dict):
        payload = payload["result"]
    assert [hit["id"] for hit in payload] == ["child"]
    assert observer.execute(
        "SELECT id, access_count, agent FROM soul_nodes ORDER BY id"
    ).fetchall() == [
        ("child", len(request_ids) + 1, "agent-a"),
        ("peer", 0, "agent-b"),
        ("root", 0, "agent-a"),
    ]


@pytest.mark.parametrize("backend_mode", ["hybrid", "local-fallback", "private-fallback"])
@pytest.mark.parametrize("holdout_percent", [0, 100], ids=["treatment", "control"])
def test_cross_agent_search_commits_peer_touch_without_claiming_authorship(
    soul_database, tmp_path, holdout_percent, backend_mode
):
    import subprocess
    import sys

    observer, dsn = soul_database
    script = """
import runpy
from mac import semantic_world_search as search

def fixture_search(query, *, limit, db_url, token=""):
    assert query == "peer"
    assert limit == 1
    assert not token
    if BACKEND_MODE != "hybrid":
        raise RuntimeError("fixture peer search backend temporarily unavailable")
    return [search.SearchResult(
        id="peer", agent="agent-b", content="Peer observation",
        tags=["test"], score=0.25, method="hybrid", rank=1,
    )]

search.hybrid_search = fixture_search
runpy.run_module("mac.soul_mcp", run_name="__main__")
""".replace("BACKEND_MODE", repr(backend_mode))
    env = {key: value for key, value in os.environ.items() if key in {"PATH", "LANG", "LC_ALL"}}
    env.update(
        HOME=str(tmp_path),
        XDG_CONFIG_HOME=str(tmp_path / ".config"),
        PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
        MAC_CONTACT_SURFACE_HOLDOUT_PERCENT=str(holdout_percent),
    )
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "soul_search",
            "arguments": {"query": "peer", "limit": 1},
        },
    }
    # Each invocation reloads from Postgres; no JSON backup participates.
    for request_id in (1, 2):
        request["id"] = request_id
        completed = subprocess.run(
            [
                sys.executable,
                "-u",
                "-c",
                script,
                "--pg-url",
                dsn,
                "--agent",
                "agent-a",
                *([] if backend_mode == "private-fallback" else ["--cross-agent"]),
            ],
            input=json.dumps(request) + "\n",
            capture_output=True,
            text=True,
            timeout=10,
            env=env,
            check=True,
        )
        assert completed.stderr == ""
        replies = [json.loads(line) for line in completed.stdout.splitlines()]
        assert len(replies) == 1
        assert replies[0]["id"] == request_id
        result = replies[0]["result"]
        assert not result.get("isError"), result
        if backend_mode != "hybrid":
            assert result["_hybrid_unavailable"] == (
                "fixture peer search backend temporarily unavailable"
            )
        else:
            assert "_hybrid_unavailable" not in result
        payload = json.loads(result["content"][0]["text"])
        if isinstance(payload, dict):
            payload = payload["result"]
        if backend_mode == "private-fallback":
            assert payload == []
        else:
            assert [hit["id"] for hit in payload] == ["peer"]
        if backend_mode == "hybrid":
            assert payload[0]["agent"] == "agent-b"
        elif backend_mode == "local-fallback":
            assert payload[0]["content"] == "Peer observation"
        assert observer.execute(
            "SELECT id, access_count, agent FROM soul_nodes ORDER BY id"
        ).fetchall() == [
            ("child", 0, "agent-a"),
            ("peer", 0 if backend_mode == "private-fallback" else request_id, "agent-b"),
            ("root", 0, "agent-a"),
        ]
