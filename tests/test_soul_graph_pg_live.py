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


@pytest.mark.parametrize("holdout_percent", [0, 100], ids=["treatment", "control"])
def test_stdio_notifications_commit_to_postgres_without_replies(
    soul_database, tmp_path, holdout_percent
):
    import subprocess
    import sys

    observer, dsn = soul_database
    before = observer.execute(
        "SELECT id, pinned, access_count FROM soul_nodes ORDER BY id"
    ).fetchall()
    messages = [
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "missing_tool"},
        },
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "soul_pin", "arguments": {"node_id": "child"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "tools/call",
            "params": {"name": "soul_splay", "arguments": {"node_id": "child"}},
        },
    ]
    env = {key: value for key, value in os.environ.items() if key in {"PATH", "LANG", "LC_ALL"}}
    env.update(
        HOME=str(tmp_path),
        XDG_CONFIG_HOME=str(tmp_path / ".config"),
        PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
        MAC_CONTACT_SURFACE_HOLDOUT_PERCENT=str(holdout_percent),
    )
    completed = subprocess.run(
        [
            sys.executable,
            "-u",
            "-m",
            "mac.soul_mcp",
            "--pg-url",
            dsn,
            "--agent",
            "agent-a",
        ],
        input="".join(json.dumps(message) + "\n" for message in messages),
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
        env=env,
    )
    assert completed.stderr == ""
    replies = [json.loads(line) for line in completed.stdout.splitlines()]
    assert [reply["id"] for reply in replies] == [0]
    result = replies[0]["result"]
    assert not result.get("isError"), result
    payload = json.loads(result["content"][0]["text"])
    assert payload["id"] == "child"
    after = observer.execute(
        "SELECT id, pinned, access_count FROM soul_nodes ORDER BY id"
    ).fetchall()
    assert after == [
        (node_id, True, count + 1) if node_id == "child" else (node_id, pinned, count)
        for node_id, pinned, count in before
    ]
    assert not (tmp_path / "soul.json").exists()


@pytest.mark.parametrize(
    "barrier_method", ["tools/call", "tools/list"], ids=["mutating-barrier", "read-only-barrier"]
)
@pytest.mark.parametrize("holdout_percent", [0, 100], ids=["treatment", "control"])
def test_notification_postgres_commit_is_visible_before_stdio_eof(
    soul_database, tmp_path, holdout_percent, barrier_method
):
    from queue import Queue
    import subprocess
    import sys
    import threading

    observer, dsn = soul_database
    before = observer.execute(
        "SELECT id, pinned, access_count FROM soul_nodes ORDER BY id"
    ).fetchall()
    env = {key: value for key, value in os.environ.items() if key in {"PATH", "LANG", "LC_ALL"}}
    env.update(
        HOME=str(tmp_path),
        XDG_CONFIG_HOME=str(tmp_path / ".config"),
        PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
        MAC_CONTACT_SURFACE_HOLDOUT_PERCENT=str(holdout_percent),
    )
    process = subprocess.Popen(
        [sys.executable, "-u", "-m", "mac.soul_mcp", "--pg-url", dsn, "--agent", "agent-a"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    replies = Queue()

    def read_replies():
        for line in process.stdout:
            replies.put(json.loads(line))

    reader = threading.Thread(target=read_replies, daemon=True)
    reader.start()
    try:
        messages = [
            {
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {"name": "soul_pin", "arguments": {"node_id": "child"}},
            },
            {
                "jsonrpc": "2.0",
                "id": "pg-commit-barrier",
                "method": barrier_method,
                **(
                    {"params": {"name": "soul_splay", "arguments": {"node_id": "child"}}}
                    if barrier_method == "tools/call"
                    else {}
                ),
            },
        ]
        for message in messages:
            process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()
        reply = replies.get(timeout=5)
        assert reply["id"] == "pg-commit-barrier"
        assert not reply["result"].get("isError"), reply
        if barrier_method == "tools/call":
            payload = json.loads(reply["result"]["content"][0]["text"])
            assert payload["id"] == "child"
        else:
            assert reply["result"]["tools"]
        assert process.poll() is None
        assert not process.stdin.closed
        # A separate connection sees committed writes while the server is
        # waiting for another message, not just after EOF/shutdown flushing.
        after = observer.execute(
            "SELECT id, pinned, access_count FROM soul_nodes ORDER BY id"
        ).fetchall()
        assert after == [
            (node_id, True, count + (barrier_method == "tools/call"))
            if node_id == "child"
            else (node_id, pinned, count)
            for node_id, pinned, count in before
        ]
        assert not (tmp_path / "soul.json").exists()
        process.stdin.close()
        assert process.wait(timeout=5) == 0
        assert process.stderr.read() == ""
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        process.stdin.close()
        reader.join(timeout=5)
        process.stdout.close()
        process.stderr.close()
    assert not reader.is_alive()
    assert replies.empty()
