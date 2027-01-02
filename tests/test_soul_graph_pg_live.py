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


def test_canonical_dedup_preserves_distinct_evidence_across_pg_reload(soul_database):
    from mac.soul_mcp import SoulTools

    observer, dsn = soul_database
    canonical = (
        "AXIOM hyperlinked memory every addressable thing gets its canonical ID on every mention"
    )
    observer.execute(
        "UPDATE soul_nodes SET content=%s, tags=%s WHERE id='peer'",
        (canonical, ["principle", "visibility:fleet-canonical"]),
    )
    evidence = (
        "Verified canonical memory retrieval after PostgreSQL query parameter repair. "
        "The regression preserves filtered vector neighbors and validates ranking."
    )
    graph = SoulGraphPG.from_pg(dsn, "agent-a", cross_agent=True)
    try:
        tools = SoulTools(graph)
        result = json.loads(
            tools.soul_add(evidence, id="coding-evidence", parents=["root"])["content"][0]["text"]
        )
        result = result.get("result", result)
        assert "deduped" not in result
        assert result["id"] == "coding-evidence"
        duplicate = json.loads(
            tools.soul_add(canonical + " always", pinned=True)["content"][0]["text"]
        )
        assert duplicate["deduped"] is True
        assert duplicate["existing_node"] == "peer"
        assert 0.7 <= duplicate["similarity"] <= 1.0
        graph.save_pg()
    finally:
        graph._pg_conn.close()

    assert observer.execute(
        "SELECT content, agent, parents FROM soul_nodes WHERE id='coding-evidence'"
    ).fetchone() == (evidence, "agent-a", ["root"])
    assert observer.execute("SELECT count(*) FROM soul_nodes").fetchone() == (4,)
    restored = SoulGraphPG.from_pg(dsn, "agent-a", cross_agent=True)
    try:
        assert restored.nodes["coding-evidence"].content == evidence
        assert restored.nodes["coding-evidence"].parents == ["root"]
        assert "coding-evidence" in restored.nodes["root"].children
        assert restored.nodes["peer"].access_count == 1
    finally:
        restored._pg_conn.close()


def test_exact_dedup_preserves_independent_provenance_across_pg_reload(soul_database):
    from mac.soul_mcp import SoulTools

    observer, dsn = soul_database
    content = "Independent observations share words but not provenance."
    ids = []
    for run in (1, 2):
        graph = SoulGraphPG.from_pg(dsn, "agent-a", cross_agent=True)
        try:
            tools = SoulTools(graph)
            for index, parent in enumerate(("root", "child")):
                result = json.loads(
                    tools.soul_add(
                        content, tags=["lesson", "visibility:private"], parents=[parent]
                    )["content"][0]["text"]
                )
                result = result.get("result", result)
                if run == 1:
                    assert "deduped" not in result
                    ids.append(result["id"])
                else:
                    assert result["existing_node"] == ids[index]
                    assert result["match"] == "normalized_content_and_attributes"
                    assert result["dedup_efficacy"]["exact_suppressed"] == index + 1
                    assert result["dedup_efficacy"]["canonical_suppressed"] == 0
            graph.save_pg()
        finally:
            graph._pg_conn.close()

        assert len(set(ids)) == 2
        assert observer.execute("SELECT count(*) FROM soul_nodes").fetchone() == (5,)
        for parent, node_id in zip(("root", "child"), ids):
            assert observer.execute(
                "SELECT content, agent, parents, access_count FROM soul_nodes WHERE id=%s",
                (node_id,),
            ).fetchone() == (content, "agent-a", [parent], run - 1)
            assert observer.execute(
                "SELECT parent_id, relation FROM soul_edges WHERE child_id=%s", (node_id,)
            ).fetchall() == [(parent, "child")]
        assert (
            observer.execute(
                "SELECT id FROM soul_nodes WHERE access_count <> 0 AND NOT (id = ANY(%s))",
                (ids,),
            ).fetchall()
            == []
        )


@pytest.mark.parametrize(
    "titles",
    [
        ["Observed constraint", "Verified exception"],
        ["", "   Verified exception   "],
        ["  " + "x" * 90, "Verified exception"],
    ],
    ids=["distinct", "empty-and-whitespace", "truncated"],
)
def test_exact_dedup_preserves_explicit_titles_across_pg_reload(soul_database, titles):
    from mac.soul_mcp import SoulTools

    observer, dsn = soul_database
    content = "Identical text may carry distinct explicit recall labels."
    normalized_titles = [title[:80].strip() for title in titles]
    ids = []
    for run in (1, 2):
        graph = SoulGraphPG.from_pg(dsn, "agent-a", cross_agent=True)
        try:
            tools = SoulTools(graph)
            if run == 2:
                assert [graph.nodes[node_id].title for node_id in ids] == normalized_titles
            for index, title in enumerate(titles):
                result = json.loads(
                    tools.soul_add(content, tags=["lesson", "visibility:private"], title=title)[
                        "content"
                    ][0]["text"]
                )
                result = result.get("result", result)
                if run == 1:
                    assert "deduped" not in result
                    ids.append(result["id"])
                else:
                    assert result["existing_node"] == ids[index]
                    assert result["match"] == "normalized_content_and_attributes"
                    assert result["dedup_efficacy"]["exact_suppressed"] == index + 1
                    assert result["dedup_efficacy"]["canonical_suppressed"] == 0
            graph.save_pg()
        finally:
            graph._pg_conn.close()

        assert len(set(ids)) == 2
        assert observer.execute("SELECT count(*) FROM soul_nodes").fetchone() == (5,)
        for title, node_id in zip(normalized_titles, ids):
            assert observer.execute(
                "SELECT content, metadata->>'title', agent, access_count FROM soul_nodes WHERE id=%s",
                (node_id,),
            ).fetchone() == (content, title, "agent-a", run - 1)
        assert (
            observer.execute(
                "SELECT id FROM soul_nodes WHERE access_count <> 0 AND NOT (id = ANY(%s))",
                (ids,),
            ).fetchall()
            == []
        )


@pytest.mark.parametrize("title", ["", "   Recall label   ", "  " + "x" * 90])
def test_explicit_title_replay_survives_pg_mcp_process_restart(soul_database, tmp_path, title):
    import subprocess
    import sys

    observer, dsn = soul_database
    content = "Explicit recall labels survive a complete database-backed process restart."
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "soul_add",
            "arguments": {
                "content": content,
                "title": title,
                "tags": ["lesson", "visibility:private"],
            },
        },
    }
    env = {
        key: value
        for key, value in os.environ.items()
        if key in {"PATH", "LANG", "LC_ALL", "SYSTEMROOT"}
    }
    env.update(
        HOME=str(tmp_path),
        HERMES_HOME=str(tmp_path / "hermes"),
        PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
    )
    node_id = None
    for run in (1, 2):
        completed = subprocess.run(
            [sys.executable, "-u", "-m", "mac.soul_mcp", "--pg-url", dsn, "--agent", "agent-a"],
            input=json.dumps(request) + "\n",
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
            env=env,
        )
        assert completed.stderr == ""
        replies = [json.loads(line) for line in completed.stdout.splitlines()]
        assert len(replies) == 1
        assert replies[0]["id"] == 1
        assert not replies[0]["result"].get("isError")
        result = json.loads(replies[0]["result"]["content"][0]["text"])
        result = result.get("result", result)
        if run == 1:
            assert "deduped" not in result
            node_id = result["id"]
        else:
            assert result["existing_node"] == node_id
            assert result["match"] == "normalized_content_and_attributes"
            assert result["dedup_efficacy"]["exact_suppressed"] == 1
            assert result["dedup_efficacy"]["canonical_suppressed"] == 0
        assert observer.execute("SELECT count(*) FROM soul_nodes").fetchone() == (4,)
        assert observer.execute(
            "SELECT content, metadata->>'title', agent, access_count FROM soul_nodes WHERE id=%s",
            (node_id,),
        ).fetchone() == (content, title[:80].strip(), "agent-a", run - 1)
        assert (
            observer.execute(
                "SELECT id FROM soul_nodes WHERE access_count <> 0 AND id <> %s",
                (node_id,),
            ).fetchall()
            == []
        )


@pytest.mark.parametrize("canonical_decoys", [False, True], ids=["private", "canonical"])
def test_canonical_candidate_starvation_survives_pg_mcp_restart(
    soul_database, tmp_path, canonical_decoys
):
    import subprocess
    import sys

    observer, dsn = soul_database
    vocabulary = "amber birch cedar delta ember fjord granite hazel indigo juniper"
    canonical = " ".join(vocabulary.split()[:8])
    graph = SoulGraphPG.from_pg(dsn, "agent-a")
    try:
        for number in range(3):
            graph.add(
                vocabulary
                + (
                    " quartz river spruce tundra umber violet willow xenon yarrow zircon"
                    if canonical_decoys
                    else ""
                ),
                node_id=f"decoy-{number}",
                tags=["visibility:fleet-canonical"] if canonical_decoys else [],
                pinned=True,
            )
        graph.add(
            canonical,
            node_id="canonical",
            tags=["visibility:fleet-canonical"],
            pinned=True,
        )
        graph.save_pg()
    finally:
        graph._pg_conn.close()

    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "soul_add",
            "arguments": {"content": vocabulary, "id": "candidate", "tags": ["lesson"]},
        },
    }
    env = {
        key: value
        for key, value in os.environ.items()
        if key in {"PATH", "LANG", "LC_ALL", "SYSTEMROOT"}
    }
    env.update(
        HOME=str(tmp_path),
        HERMES_HOME=str(tmp_path / "hermes"),
        PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
    )
    for expected_touches in (1, 2):
        completed = subprocess.run(
            [sys.executable, "-u", "-m", "mac.soul_mcp", "--pg-url", dsn, "--agent", "agent-a"],
            input=json.dumps(request) + "\n",
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
            env=env,
        )
        assert completed.stderr == ""
        replies = [json.loads(line) for line in completed.stdout.splitlines()]
        assert [reply["id"] for reply in replies] == [1]
        assert not replies[0]["result"].get("isError")
        result = json.loads(replies[0]["result"]["content"][0]["text"])
        result = result.get("result", result)
        assert result.get("deduped") is True
        assert result["existing_node"] == "canonical"
        assert result["similarity"] == 0.8
        assert result["dedup_efficacy"]["canonical_suppressed"] == 1
        assert observer.execute("SELECT count(*) FROM soul_nodes").fetchone() == (7,)
        assert observer.execute(
            "SELECT content, agent, access_count FROM soul_nodes WHERE id='canonical'"
        ).fetchone() == (canonical, "agent-a", expected_touches)
        assert (
            observer.execute(
                "SELECT id FROM soul_nodes WHERE access_count <> 0 AND id <> 'canonical'"
            ).fetchall()
            == []
        )


def test_distinct_explicit_titles_remain_distinct_across_pg_mcp_restart(soul_database, tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys

    observer, dsn = soul_database
    content = "One observation can have distinct explicit recall labels."
    titles = ["Audit label", "Recall label"]
    requests = [
        {
            "jsonrpc": "2.0",
            "id": number,
            "method": "tools/call",
            "params": {
                "name": "soul_add",
                "arguments": {
                    "content": content,
                    "title": title,
                    "tags": ["lesson", "visibility:private"],
                },
            },
        }
        for number, title in enumerate(titles, 1)
    ]
    env = {
        key: value
        for key, value in os.environ.items()
        if key in {"PATH", "LANG", "LC_ALL", "SYSTEMROOT"}
    }
    env.update(
        HOME=str(tmp_path),
        HERMES_HOME=str(tmp_path / "hermes"),
        PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
    )
    minted = []
    for run in (1, 2):
        completed = subprocess.run(
            [sys.executable, "-u", "-m", "mac.soul_mcp", "--pg-url", dsn, "--agent", "agent-a"],
            input="\n".join(json.dumps(request) for request in requests) + "\n",
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
            env=env,
        )
        assert completed.stderr == ""
        replies = [json.loads(line) for line in completed.stdout.splitlines()]
        assert [reply["id"] for reply in replies] == [1, 2]
        for index, reply in enumerate(replies):
            assert not reply["result"].get("isError")
            result = json.loads(reply["result"]["content"][0]["text"])
            result = result.get("result", result)
            if run == 1:
                assert "deduped" not in result
                minted.append(result["id"])
                assert result["title"] == titles[index]
                assert result["dedup_efficacy"]["minted"] == index + 1
            else:
                assert result["existing_node"] == minted[index]
                assert result["match"] == "normalized_content_and_attributes"
                assert result["dedup_efficacy"]["exact_suppressed"] == index + 1
                assert result["dedup_efficacy"]["canonical_suppressed"] == 0
        assert len(set(minted)) == 2
        assert observer.execute("SELECT count(*) FROM soul_nodes").fetchone() == (5,)
        for node_id, title in zip(minted, titles):
            assert observer.execute(
                "SELECT content, metadata->>'title', agent, access_count FROM soul_nodes WHERE id=%s",
                (node_id,),
            ).fetchone() == (content, title, "agent-a", run - 1)
        assert (
            observer.execute(
                "SELECT id FROM soul_nodes WHERE access_count <> 0 AND NOT (id = ANY(%s))",
                (minted,),
            ).fetchall()
            == []
        )
