"""Unit tests for mac.semantic_world_search.

Unit tests mock database and HTTP calls. The FTS integration test uses
the configured test PostgreSQL with an isolated, automatically removed schema.
"""

from __future__ import annotations

import json
import sys
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers to build a fake psycopg environment
# ---------------------------------------------------------------------------


def _make_psycopg_mock(rows: list[dict]) -> tuple[MagicMock, MagicMock]:
    """Return a (psycopg_mod, conn_mock) pair that returns *rows* from fetchall."""
    cur = MagicMock()
    cur.__enter__ = lambda s: s
    cur.__exit__ = MagicMock(return_value=False)
    cur.fetchall.return_value = rows

    conn = MagicMock()
    conn.__enter__ = lambda s: s
    conn.__exit__ = MagicMock(return_value=False)
    conn.cursor.return_value = cur

    psycopg_mod = MagicMock()
    psycopg_mod.connect.return_value = conn

    return psycopg_mod, conn


def _sws():
    """Return a freshly-imported (or already imported) semantic_world_search module."""
    from mac import semantic_world_search  # noqa: PLC0415

    return semantic_world_search


# ---------------------------------------------------------------------------
# SearchResult
# ---------------------------------------------------------------------------


class TestSearchResult:
    def test_short_includes_rank_and_id(self):
        from mac.semantic_world_search import SearchResult

        r = SearchResult(
            id="abc123",
            agent="bullwinkle",
            content="Hello world",
            tags=["fleet"],
            score=0.9,
            method="fts",
            rank=1,
        )
        s = r.short()
        assert "[1]" in s
        assert "abc123" in s
        assert "bullwinkle" in s
        assert "fleet" in s

    def test_short_truncates_long_content(self):
        from mac.semantic_world_search import SearchResult

        long_content = "x" * 200
        r = SearchResult(
            id="x",
            agent="a",
            content=long_content,
            tags=[],
            score=1.0,
            method="fts",
            rank=1,
        )
        assert len(r.short()) < 300  # much shorter than the content

    def test_method_field_recorded(self):
        from mac.semantic_world_search import SearchResult

        r = SearchResult(id="n", agent="a", content="c", tags=[], score=0.5, method="hybrid")
        assert r.method == "hybrid"


# ---------------------------------------------------------------------------
# fts_search
# ---------------------------------------------------------------------------


class TestFtsSearch:
    def test_returns_search_results(self):
        rows = [
            {
                "id": "node1",
                "agent": "bullwinkle",
                "content": "soul graph node",
                "tags": ["fleet"],
                "rank_score": 0.8,
            },
            {
                "id": "node2",
                "agent": "rocky",
                "content": "consequence engine",
                "tags": ["tool"],
                "rank_score": 0.4,
            },
        ]
        psycopg_mock, _ = _make_psycopg_mock(rows)

        sws = _sws()
        with (
            patch.object(sws, "psycopg", psycopg_mock),
            patch.object(sws, "_HAS_PSYCOPG", True),
        ):
            results = sws.fts_search("soul graph", db_url="postgresql://test/db")

        assert len(results) == 2
        assert results[0].id == "node1"
        assert results[0].method == "fts"
        assert results[0].rank == 1
        assert results[1].rank == 2
        assert results[0].score == pytest.approx(0.8)

    def test_empty_tags_normalized(self):
        rows = [{"id": "n", "agent": "a", "content": "c", "tags": None, "rank_score": 0.1}]
        psycopg_mock, _ = _make_psycopg_mock(rows)

        with (
            patch.object(_sws(), "psycopg", psycopg_mock),
            patch.object(_sws(), "_HAS_PSYCOPG", True),
        ):
            results = _sws().fts_search("anything", db_url="postgresql://test/db")

        assert results[0].tags == []

    def test_raises_when_psycopg_unavailable(self):
        sws = _sws()
        with patch.object(sws, "_HAS_PSYCOPG", False):
            with pytest.raises(RuntimeError, match="psycopg not available"):
                sws.fts_search("query", db_url="postgresql://test/db")

    def test_agent_filter_applied(self):
        """When agent= is passed, the query should include the agent."""
        cur = MagicMock()
        cur.__enter__ = lambda s: s
        cur.__exit__ = MagicMock(return_value=False)
        cur.fetchall.return_value = []
        conn = MagicMock()
        conn.cursor.return_value = cur
        psycopg_mock = MagicMock()
        psycopg_mock.connect.return_value = conn

        sws = _sws()
        with patch.object(sws, "psycopg", psycopg_mock), patch.object(sws, "_HAS_PSYCOPG", True):
            sws.fts_search("query", db_url="postgresql://test/db", agent="bullwinkle")

        # Should have been called with agent in params
        call_args = cur.execute.call_args
        assert "bullwinkle" in call_args[0][1]


# ---------------------------------------------------------------------------
# _embed
# ---------------------------------------------------------------------------


class TestEmbed:
    def test_returns_vector_on_success(self):
        fake_vec = [0.1] * 1536
        fake_response = json.dumps({"data": [{"embedding": fake_vec}]}).encode()

        import urllib.request

        mock_resp = MagicMock()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        mock_resp.read.return_value = fake_response

        with patch.object(urllib.request, "urlopen", return_value=mock_resp):
            vec = _sws()._embed("test query", "http://hub:8789", "tok_abc")

        assert len(vec) == 1536
        assert vec[0] == pytest.approx(0.1)

    def test_raises_on_http_error(self):
        import urllib.error
        import urllib.request

        with patch.object(
            urllib.request,
            "urlopen",
            side_effect=urllib.error.HTTPError(
                "http://hub/v1/embeddings", 403, "Forbidden", {}, None
            ),
        ):
            with pytest.raises(RuntimeError, match="403"):
                _sws()._embed("query", "http://hub:8789", "bad_tok")


# ---------------------------------------------------------------------------
# hybrid_search — fallback path
# ---------------------------------------------------------------------------


class TestHybridSearchFallback:
    def test_falls_back_to_fts_when_semantic_raises(self):
        """hybrid_search should return FTS results when semantic_search raises."""
        fts_rows = [
            {
                "id": "n1",
                "agent": "bw",
                "content": "fleet soul graph",
                "tags": ["fleet"],
                "rank_score": 0.9,
            },
        ]
        psycopg_mock, _ = _make_psycopg_mock(fts_rows)

        sws = _sws()
        with (
            patch.object(sws, "psycopg", psycopg_mock),
            patch.object(sws, "_HAS_PSYCOPG", True),
            patch.object(sws, "semantic_search", side_effect=RuntimeError("No token")),
        ):
            results = sws.hybrid_search("soul graph", db_url="postgresql://test/db", limit=5)

        assert len(results) >= 1
        assert all(r.method == "fts" for r in results)

    def test_hybrid_merges_fts_and_semantic(self):
        """When both paths succeed, hybrid_search should merge and re-rank."""
        from mac.semantic_world_search import SearchResult

        fts_result = SearchResult(
            id="n1", agent="bw", content="soul", tags=[], score=0.8, method="fts", rank=1
        )
        sem_result = SearchResult(
            id="n2", agent="bw", content="graph", tags=[], score=0.9, method="semantic", rank=1
        )
        overlap_sem = SearchResult(
            id="n1", agent="bw", content="soul", tags=[], score=0.7, method="semantic", rank=2
        )

        sws = _sws()
        with (
            patch.object(sws, "fts_search", return_value=[fts_result]),
            patch.object(sws, "semantic_search", return_value=[sem_result, overlap_sem]),
        ):
            results = sws.hybrid_search("soul graph", db_url="postgresql://test/db", limit=5)

        ids = [r.id for r in results]
        # Both n1 and n2 should appear
        assert "n1" in ids
        assert "n2" in ids
        # All should be tagged hybrid
        assert all(r.method == "hybrid" for r in results)
        # Ranks should be 1-indexed sequential
        assert [r.rank for r in results] == list(range(1, len(results) + 1))

    def test_reciprocal_rank_fusion_prefers_overlap(self):
        """A node that appears in both FTS and semantic results should rank higher."""
        from mac.semantic_world_search import SearchResult

        overlap_id = "shared"
        fts_results = [
            SearchResult(
                id=overlap_id,
                agent="bw",
                content="overlap",
                tags=[],
                score=0.5,
                method="fts",
                rank=1,
            ),
            SearchResult(
                id="fts_only",
                agent="bw",
                content="fts only",
                tags=[],
                score=0.4,
                method="fts",
                rank=2,
            ),
        ]
        sem_results = [
            SearchResult(
                id=overlap_id,
                agent="bw",
                content="overlap",
                tags=[],
                score=0.6,
                method="semantic",
                rank=1,
            ),
            SearchResult(
                id="sem_only",
                agent="bw",
                content="sem only",
                tags=[],
                score=0.5,
                method="semantic",
                rank=2,
            ),
        ]

        sws = _sws()
        with (
            patch.object(sws, "fts_search", return_value=fts_results),
            patch.object(sws, "semantic_search", return_value=sem_results),
        ):
            results = sws.hybrid_search("test", db_url="postgresql://test/db", limit=5)

        # Overlap should be rank 1
        assert results[0].id == overlap_id


# ---------------------------------------------------------------------------
# Constants / module structure
# ---------------------------------------------------------------------------


class TestModuleStructure:
    def test_default_constants_set(self):
        sws = _sws()
        assert sws.DEFAULT_DB_URL.startswith("postgresql://")
        assert sws.DEFAULT_HUB_URL.startswith("http://")
        assert sws.EMBEDDING_MODEL == "azure/openai/text-embedding-3-small"
        assert sws.EMBEDDING_DIMS == 1536

    def test_all_public_functions_present(self):
        sws = _sws()
        for fn in ("fts_search", "semantic_search", "hybrid_search"):
            assert callable(getattr(sws, fn)), f"{fn} not callable"

    def test_search_result_dataclass_fields(self):
        from mac.semantic_world_search import SearchResult
        import dataclasses

        field_names = {f.name for f in dataclasses.fields(SearchResult)}
        assert {"id", "agent", "content", "tags", "score", "method", "rank", "extra"} == field_names


def test_search_works_without_undeclared_legacy_driver():
    """FTS supports psycopg3 without importing the legacy psycopg2 driver."""
    import subprocess

    script = r"""
import importlib.abc
import sys
from unittest.mock import MagicMock, patch

import psycopg
from psycopg.rows import dict_row

class BlockLegacyDriver(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'psycopg2' or fullname.startswith('psycopg2.'):
            raise ModuleNotFoundError(fullname)

sys.meta_path.insert(0, BlockLegacyDriver())
from mac.semantic_world_search import fts_search, semantic_search

conn = MagicMock()
conn.cursor.return_value.__enter__.return_value.fetchall.return_value = [
    {'id': 'n1', 'agent': 'a', 'content': 'fleet memory', 'tags': [], 'rank_score': 0.7}
]
with patch.object(psycopg, 'connect', return_value=conn) as connect:
    results = fts_search('fleet', db_url='postgresql://test/db')
    assert [r.id for r in results] == ['n1']
    connect.assert_called_once_with('postgresql://test/db', row_factory=dict_row)
conn.close.assert_called_once_with()

conn.reset_mock()
conn.cursor.return_value.__enter__.return_value.fetchall.return_value = [
    {'id': 'n2', 'agent': 'a', 'content': 'vector hit', 'tags': None, 'similarity': 0.9}
]
with patch.object(psycopg, 'connect', return_value=conn) as connect:
    with patch('mac.semantic_world_search._embed', return_value=[0.1]):
        results = semantic_search('fleet', db_url='postgresql://test/db', token='test')
    assert [r.id for r in results] == ['n2']
    assert results[0].tags == []
    assert results[0].method == 'semantic'
    connect.assert_called_once_with('postgresql://test/db', row_factory=dict_row)
conn.close.assert_called_once_with()
"""
    completed = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=10
    )
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize("agent", [None, "target_agent"])
def test_psycopg3_fts_retrieves_real_postgres_rows(agent):
    import uuid

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from mac.test_support import test_dsn

    schema = "fts_driver_" + uuid.uuid4().hex
    base_dsn = test_dsn()
    with psycopg.connect(base_dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(
                sql.SQL(
                    "CREATE TABLE {}.soul_nodes (id text, agent text, content text, "
                    "tags text[], search_vec tsvector)"
                ).format(sql.Identifier(schema))
            )
            conn.execute(
                sql.SQL(
                    "INSERT INTO {}.soul_nodes VALUES "
                    "(%s, %s, %s, %s, to_tsvector(%s)), "
                    "(%s, %s, %s, %s, to_tsvector(%s)), "
                    "(%s, %s, %s, %s, to_tsvector(%s))"
                ).format(sql.Identifier(schema)),
                (
                    "other",
                    "other_agent",
                    "fleet memory",
                    [],
                    "fleet memory",
                    "target",
                    "target_agent",
                    "fleet retrieval",
                    ["retrieval"],
                    "fleet retrieval",
                    "null_tags",
                    "target_agent",
                    "fleet operations",
                    None,
                    "fleet operations",
                ),
            )
            scoped_dsn = make_conninfo(base_dsn, options=f"-csearch_path={schema},public")
            results = _sws().fts_search("fleet", agent=agent, limit=5, db_url=scoped_dsn)
            assert {r.id for r in results} == (
                {"target", "null_tags"} if agent else {"other", "target", "null_tags"}
            )
            assert [r.rank for r in results] == list(range(1, len(results) + 1))
            assert all(r.method == "fts" and r.score > 0 for r in results)
            if agent:
                assert all(r.agent == agent for r in results)
            assert next(r for r in results if r.id == "null_tags").tags == []
            limited = _sws().fts_search("retrieval", agent=agent, limit=1, db_url=scoped_dsn)
            assert len(limited) == 1 and limited[0].id == "target"
            assert limited[0].content == "fleet retrieval"
            assert limited[0].tags == ["retrieval"]
            assert _sws().fts_search("nonexistentlexeme", db_url=scoped_dsn) == []
            assert [r.score for r in results] == sorted((r.score for r in results), reverse=True)
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.parametrize("limit", [1, 3])
def test_psycopg3_semantic_retrieves_real_pgvector_rows(limit):
    """The production-sized vector query returns dict rows through psycopg3."""
    import uuid

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from mac.test_support import test_dsn

    schema = "semantic_driver_" + uuid.uuid4().hex
    base_dsn = test_dsn()
    with psycopg.connect(base_dsn, autocommit=True) as conn:
        if not conn.execute(
            "SELECT 1 FROM pg_available_extensions WHERE name = %s", ("vector",)
        ).fetchone():
            pytest.skip("test PostgreSQL does not provide pgvector")
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(
                sql.SQL(
                    "CREATE TABLE {}.soul_nodes (id text, agent text, content text, "
                    "tags text[], embedding public.vector(1536))"
                ).format(sql.Identifier(schema))
            )
            query_vec = [1.0] + [0.0] * 1535
            far_vec = [0.0, 1.0] + [0.0] * 1534
            with conn.cursor() as cur:
                cur.executemany(
                    sql.SQL("INSERT INTO {}.soul_nodes VALUES (%s, %s, %s, %s, %s)").format(
                        sql.Identifier(schema)
                    ),
                    [
                        (
                            "near",
                            "target_agent",
                            "near target",
                            ["retrieval"],
                            json.dumps(query_vec),
                        ),
                        ("far", "other_agent", "far target", None, json.dumps(far_vec)),
                        ("unembedded", "target_agent", "not indexed", [], None),
                    ],
                )
            scoped_dsn = make_conninfo(base_dsn, options=f"-csearch_path={schema},public")
            with patch.object(_sws(), "_embed", return_value=query_vec):
                results = _sws().semantic_search(
                    "neighbors", limit=limit, db_url=scoped_dsn, token="test"
                )
            assert [r.id for r in results] == (["near"] if limit == 1 else ["near", "far"])
            assert [r.rank for r in results] == list(range(1, len(results) + 1))
            assert all(r.method == "semantic" for r in results)
            assert results[0].score == pytest.approx(1.0)
            assert results[0].agent == "target_agent"
            assert results[0].content == "near target"
            assert results[0].tags == ["retrieval"]
            if limit > 1:
                assert results[1].score == pytest.approx(0.0)
                assert results[1].tags == []
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.parametrize("limit", [1, 3])
def test_psycopg3_hybrid_fuses_real_postgres_search_paths(limit):
    """Real FTS and vector rows contribute their ranks to one fused result."""
    import uuid

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from mac.test_support import test_dsn

    schema = "hybrid_driver_" + uuid.uuid4().hex
    base_dsn = test_dsn()
    with psycopg.connect(base_dsn, autocommit=True) as conn:
        if not conn.execute(
            "SELECT 1 FROM pg_available_extensions WHERE name = %s", ("vector",)
        ).fetchone():
            pytest.skip("test PostgreSQL does not provide pgvector")
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(
                sql.SQL(
                    "CREATE TABLE {}.soul_nodes (id text, agent text, content text, "
                    "tags text[], search_vec tsvector, embedding public.vector(1536))"
                ).format(sql.Identifier(schema))
            )
            query_vec = [1.0] + [0.0] * 1535
            overlap_vec = [1.0, 0.1] + [0.0] * 1534
            with conn.cursor() as cur:
                cur.executemany(
                    sql.SQL(
                        "INSERT INTO {}.soul_nodes VALUES "
                        "(%s, %s, %s, %s, to_tsvector('english', %s), %s)"
                    ).format(sql.Identifier(schema)),
                    [
                        (
                            "overlap",
                            "test_agent",
                            "fleet fleet fleet",
                            ["retrieval"],
                            "fleet fleet fleet",
                            json.dumps(overlap_vec),
                        ),
                        (
                            "semantic_only",
                            "test_agent",
                            "paraphrase",
                            None,
                            "paraphrase",
                            json.dumps(query_vec),
                        ),
                        ("fts_only", "test_agent", "fleet", [], "fleet", None),
                        ("neither", "test_agent", "unindexed", [], "unindexed", None),
                    ],
                )
            scoped_dsn = make_conninfo(base_dsn, options=f"-csearch_path={schema},public")
            with patch.object(_sws(), "_embed", return_value=query_vec):
                results = _sws().hybrid_search(
                    "fleet", limit=limit, db_url=scoped_dsn, token="test"
                )
            assert [r.id for r in results] == ["overlap", "semantic_only", "fts_only"][:limit]
            assert [r.rank for r in results] == list(range(1, len(results) + 1))
            assert all(r.method == "hybrid" for r in results)
            assert results[0].score == pytest.approx(0.4 / 61 + 0.6 / 62)
            assert results[0].content == "fleet fleet fleet"
            assert results[0].tags == ["retrieval"]
            if limit > 1:
                assert results[1].score == pytest.approx(0.6 / 61)
                assert results[1].tags == []
                assert results[2].score == pytest.approx(0.4 / 62)
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.parametrize("limit", [1, 3])
def test_hybrid_http_outage_returns_real_postgres_fts(limit, capsys):
    # An actual HTTP 503 must preserve real FTS ranking and limits.
    import threading
    import uuid
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from mac.test_support import test_dsn

    requests = []

    class UnavailableEmbedding(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(
                (
                    self.path,
                    self.headers.get("Authorization"),
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            self.send_response(503)
            self.end_headers()
            self.wfile.write(b"embedding maintenance")

        def log_message(self, *args):
            pass

    schema = "hybrid_outage_" + uuid.uuid4().hex
    base_dsn = test_dsn()
    with psycopg.connect(base_dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(
                sql.SQL(
                    "CREATE TABLE {}.soul_nodes (id text, agent text, content text, "
                    "tags text[], search_vec tsvector)"
                ).format(sql.Identifier(schema))
            )
            with conn.cursor() as cur:
                cur.executemany(
                    sql.SQL(
                        "INSERT INTO {}.soul_nodes VALUES "
                        "(%s, %s, %s, %s, to_tsvector('english', %s))"
                    ).format(sql.Identifier(schema)),
                    [
                        (
                            "strong",
                            "test_agent",
                            "fleet fleet fleet",
                            ["retrieval"],
                            "fleet fleet fleet",
                        ),
                        ("weak", "test_agent", "fleet", None, "fleet"),
                        ("miss", "test_agent", "unrelated", [], "unrelated"),
                    ],
                )
            scoped_dsn = make_conninfo(base_dsn, options=f"-csearch_path={schema},public")
            with HTTPServer(("127.0.0.1", 0), UnavailableEmbedding) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    results = _sws().hybrid_search(
                        "fleet",
                        limit=limit,
                        db_url=scoped_dsn,
                        hub_url=f"http://127.0.0.1:{server.server_port}",
                        token="outage-test-token",
                    )
                finally:
                    server.shutdown()
                    thread.join(timeout=5)
                assert not thread.is_alive()
            assert [r.id for r in results] == ["strong", "weak"][:limit]
            assert [r.rank for r in results] == list(range(1, len(results) + 1))
            assert all(r.method == "fts" and r.score > 0 for r in results)
            assert results[0].content == "fleet fleet fleet"
            assert results[0].tags == ["retrieval"]
            if limit > 1:
                assert results[1].tags == []
                assert results[0].score > results[1].score
            assert requests == [
                (
                    "/v1/embeddings",
                    "Bearer outage-test-token",
                    {"model": _sws().EMBEDDING_MODEL, "input": "fleet", "dimensions": 1536},
                )
            ]
            stderr = capsys.readouterr().err
            assert "semantic path unavailable" in stderr
            assert "503" in stderr and "embedding maintenance" in stderr
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.parametrize("limit", [1, 3])
def test_search_cli_fuses_real_http_embeddings_and_postgres(limit):
    """A fresh CLI process traverses HTTP JSON, pgvector, FTS and JSON output."""
    import subprocess
    import threading
    import uuid
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from mac.test_support import test_dsn

    vector = [1.0] + [0.0] * 1535
    requests = []

    class EmbeddingHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(
                (
                    self.path,
                    self.headers.get("Authorization"),
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            payload = json.dumps({"data": [{"embedding": vector}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    schema = "search_cli_" + uuid.uuid4().hex
    base_dsn = test_dsn()
    with psycopg.connect(base_dsn, autocommit=True) as conn:
        if not conn.execute(
            "SELECT 1 FROM pg_available_extensions WHERE name = %s", ("vector",)
        ).fetchone():
            pytest.skip("test PostgreSQL does not provide pgvector")
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(
                sql.SQL(
                    "CREATE TABLE {}.soul_nodes (id text, agent text, content text, "
                    "tags text[], search_vec tsvector, embedding public.vector(1536))"
                ).format(sql.Identifier(schema))
            )
            with conn.cursor() as cur:
                cur.executemany(
                    sql.SQL(
                        "INSERT INTO {}.soul_nodes VALUES "
                        "(%s, %s, %s, %s, to_tsvector('english', %s), %s)"
                    ).format(sql.Identifier(schema)),
                    [
                        (
                            "overlap",
                            "test_agent",
                            "fleet fleet",
                            ["retrieval"],
                            "fleet fleet",
                            json.dumps([1.0, 0.1] + [0.0] * 1534),
                        ),
                        (
                            "semantic_only",
                            "test_agent",
                            "paraphrase",
                            None,
                            "paraphrase",
                            json.dumps(vector),
                        ),
                        ("fts_only", "test_agent", "fleet", [], "fleet", None),
                    ],
                )
            scoped_dsn = make_conninfo(base_dsn, options=f"-csearch_path={schema},public")
            with HTTPServer(("127.0.0.1", 0), EmbeddingHandler) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    completed = subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "mac.semantic_world_search",
                            "fleet",
                            "--json",
                            "--limit",
                            str(limit),
                            "--db-url",
                            scoped_dsn,
                            "--hub-url",
                            f"http://127.0.0.1:{server.server_port}",
                            "--token",
                            "cli-test-token",
                        ],
                        capture_output=True,
                        text=True,
                        timeout=20,
                    )
                finally:
                    server.shutdown()
                    thread.join(timeout=5)
                assert not thread.is_alive()
            assert completed.returncode == 0, completed.stderr
            assert completed.stderr == ""
            results = json.loads(completed.stdout)
            assert [r["id"] for r in results] == ["overlap", "semantic_only", "fts_only"][:limit]
            assert [r["rank"] for r in results] == list(range(1, len(results) + 1))
            assert all(r["method"] == "hybrid" and r["agent"] == "test_agent" for r in results)
            assert results[0]["score"] == pytest.approx(0.4 / 61 + 0.6 / 62)
            assert results[0]["tags"] == ["retrieval"]
            assert results[0]["content"] == "fleet fleet"
            if limit > 1:
                assert results[1]["tags"] == []
                assert results[1]["score"] == pytest.approx(0.6 / 61)
                assert results[2]["score"] == pytest.approx(0.4 / 62)
            assert requests == [
                (
                    "/v1/embeddings",
                    "Bearer cli-test-token",
                    {"model": _sws().EMBEDDING_MODEL, "input": "fleet", "dimensions": 1536},
                )
            ]
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.parametrize("search_name", ["fts_search", "semantic_search"])
def test_psycopg3_search_closes_connection_after_query_error(search_name):
    """Failed SQL must not leak a database connection or hide the cause."""
    import psycopg

    sws = _sws()
    driver, conn = _make_psycopg_mock([])
    failure = psycopg.OperationalError("query failed")
    conn.cursor.return_value.execute.side_effect = failure
    with (
        patch.object(sws, "psycopg", driver),
        patch.object(sws, "_HAS_PSYCOPG", True),
        patch.object(sws, "_embed", return_value=[1.0]),
    ):
        kwargs = {"db_url": "postgresql://test/db"}
        if search_name == "semantic_search":
            kwargs["token"] = "test-token"
        with pytest.raises(psycopg.OperationalError) as caught:
            getattr(sws, search_name)("fleet", **kwargs)
    assert caught.value is failure
    conn.close.assert_called_once_with()


@pytest.mark.parametrize("failure_stage", ["fetchall", "cursor"])
@pytest.mark.parametrize("search_name", ["fts_search", "semantic_search"])
def test_psycopg3_search_closes_connection_after_cursor_failure(search_name, failure_stage):
    """Failed SQL must not leak a database connection or hide the cause."""
    import psycopg

    sws = _sws()
    driver, conn = _make_psycopg_mock([])
    failure = psycopg.OperationalError("query failed")
    if failure_stage == "cursor":
        conn.cursor.side_effect = failure
    else:
        getattr(conn.cursor.return_value, failure_stage).side_effect = failure
    with (
        patch.object(sws, "psycopg", driver),
        patch.object(sws, "_HAS_PSYCOPG", True),
        patch.object(sws, "_embed", return_value=[1.0]),
    ):
        kwargs = {"db_url": "postgresql://test/db"}
        if search_name == "semantic_search":
            kwargs["token"] = "test-token"
        with pytest.raises(psycopg.OperationalError) as caught:
            getattr(sws, search_name)("fleet", **kwargs)
    assert caught.value is failure
    conn.close.assert_called_once_with()


@pytest.mark.parametrize("search_name", ["fts_search", "semantic_search"])
def test_search_closes_real_postgres_connection_after_sql_error(search_name):
    """A real missing-table error escapes unchanged without an open connection."""
    import uuid

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from mac.test_support import test_dsn

    schema = "search_error_" + uuid.uuid4().hex
    base_dsn = test_dsn()
    connections = []
    connect = psycopg.connect

    def track_connection(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connections.append(connection)
        return connection

    with connect(base_dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            scoped_dsn = make_conninfo(base_dsn, options=f"-csearch_path={schema}")
            with (
                patch.object(_sws().psycopg, "connect", side_effect=track_connection),
                patch.object(_sws(), "_embed", return_value=[1.0]),
            ):
                kwargs = {"db_url": scoped_dsn}
                if search_name == "semantic_search":
                    kwargs["token"] = "test-token"
                with pytest.raises(psycopg.errors.UndefinedTable) as caught:
                    getattr(_sws(), search_name)("fleet", **kwargs)
            assert caught.value.sqlstate == "42P01"
            assert len(connections) == 1
            assert connections[0].closed
        finally:
            for connection in connections:
                connection.close()
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.parametrize("limit", [1, 3])
def test_search_cli_http_outage_preserves_fts_json(limit):
    # CLI stdout remains valid FTS JSON while HTTP diagnostics go to stderr.
    import os
    import subprocess
    import threading
    import uuid
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from mac.test_support import test_dsn

    requests = []

    class UnavailableEmbedding(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(
                (
                    self.path,
                    self.headers.get("Authorization"),
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            self.send_response(503)
            self.end_headers()
            self.wfile.write(b"embedding maintenance")

        def log_message(self, *args):
            pass

    schema = "hybrid_outage_" + uuid.uuid4().hex
    base_dsn = test_dsn()
    with psycopg.connect(base_dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(
                sql.SQL(
                    "CREATE TABLE {}.soul_nodes (id text, agent text, content text, "
                    "tags text[], search_vec tsvector)"
                ).format(sql.Identifier(schema))
            )
            with conn.cursor() as cur:
                cur.executemany(
                    sql.SQL(
                        "INSERT INTO {}.soul_nodes VALUES "
                        "(%s, %s, %s, %s, to_tsvector('english', %s))"
                    ).format(sql.Identifier(schema)),
                    [
                        (
                            "strong",
                            "test_agent",
                            "fleet fleet fleet",
                            ["retrieval"],
                            "fleet fleet fleet",
                        ),
                        ("weak", "test_agent", "fleet", None, "fleet"),
                        ("miss", "test_agent", "unrelated", [], "unrelated"),
                    ],
                )
            scoped_dsn = make_conninfo(base_dsn, options=f"-csearch_path={schema},public")
            with HTTPServer(("127.0.0.1", 0), UnavailableEmbedding) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    completed = subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "mac.semantic_world_search",
                            "fleet",
                            "--json",
                            "--limit",
                            str(limit),
                            "--db-url",
                            scoped_dsn,
                            "--hub-url",
                            f"http://127.0.0.1:{server.server_port}",
                            "--token",
                            "outage-test-token",
                        ],
                        capture_output=True,
                        text=True,
                        timeout=20,
                        env={**os.environ, "NO_PROXY": "127.0.0.1"},
                    )
                finally:
                    server.shutdown()
                    thread.join(timeout=5)
                assert not thread.is_alive()
            assert completed.returncode == 0, completed.stderr
            results = json.loads(completed.stdout)
            assert [r["id"] for r in results] == ["strong", "weak"][:limit]
            assert [r["rank"] for r in results] == list(range(1, len(results) + 1))
            assert all(r["method"] == "fts" and r["score"] > 0 for r in results)
            assert results[0]["content"] == "fleet fleet fleet"
            assert results[0]["tags"] == ["retrieval"]
            if limit > 1:
                assert results[1]["tags"] == []
                assert results[0]["score"] > results[1]["score"]
            assert requests == [
                (
                    "/v1/embeddings",
                    "Bearer outage-test-token",
                    {"model": _sws().EMBEDDING_MODEL, "input": "fleet", "dimensions": 1536},
                )
            ]
            stderr = completed.stderr
            assert "semantic path unavailable" in stderr
            assert "503" in stderr and "embedding maintenance" in stderr
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_hybrid_fusion_preserves_backend_results():
    from dataclasses import asdict
    from mac.semantic_world_search import SearchResult

    fts = SearchResult(
        id="shared",
        agent="a",
        content="original",
        tags=["fleet"],
        score=0.8,
        method="fts",
        rank=1,
    )
    semantic = SearchResult(
        id="shared",
        agent="a",
        content="original",
        tags=["fleet"],
        score=0.9,
        method="semantic",
        rank=2,
    )
    before = [asdict(fts), asdict(semantic)]
    sws = _sws()
    with (
        patch.object(sws, "fts_search", return_value=[fts]),
        patch.object(sws, "semantic_search", return_value=[semantic]),
    ):
        first = sws.hybrid_search("query")
        second = sws.hybrid_search("query")

    assert [asdict(fts), asdict(semantic)] == before
    assert first[0] is not fts
    assert second[0] is not first[0]
    assert first[0].score == pytest.approx(0.4 / 61 + 0.6 / 62)
    assert first[0].method == "hybrid"
    assert first[0].rank == 1
    assert asdict(first[0]) == asdict(second[0])


def test_hybrid_fallback_preserves_backend_results():
    from dataclasses import asdict
    from mac.semantic_world_search import SearchResult

    original = SearchResult(
        id="fts",
        agent="a",
        content="original",
        tags=[],
        score=0.8,
        method="fts",
        rank=7,
    )
    before = asdict(original)
    sws = _sws()
    with (
        patch.object(sws, "fts_search", return_value=[original]),
        patch.object(sws, "semantic_search", side_effect=RuntimeError("offline")),
    ):
        results = sws.hybrid_search("query")

    assert asdict(original) == before
    assert results[0] is not original
    assert results[0].rank == 1
    assert results[0].score == 0.8
    assert results[0].method == "fts"


@pytest.mark.parametrize("limit", [1, 2])
@pytest.mark.parametrize("outage", [False, True])
def test_pg_search_mcp_stdio_persists_touch(limit, outage, tmp_path):
    import os
    import subprocess
    import threading
    import uuid
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from mac.test_support import test_dsn

    vector = [1.0] + [0.0] * 1535
    requests = []

    class Embeddings(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(
                (
                    self.path,
                    self.headers.get("Authorization"),
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            body = (
                b"embedding maintenance"
                if outage
                else json.dumps({"data": [{"embedding": vector}]}).encode()
            )
            self.send_response(503 if outage else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    database = "mcp_search_" + uuid.uuid4().hex
    base_dsn = test_dsn()
    dsn = make_conninfo(base_dsn, dbname=database)
    with psycopg.connect(base_dsn, autocommit=True) as admin:
        if not admin.execute(
            "SELECT 1 FROM pg_available_extensions WHERE name = %s", ("vector",)
        ).fetchone():
            pytest.skip("test PostgreSQL does not provide pgvector")
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        try:
            with psycopg.connect(dsn, autocommit=True) as setup:
                setup.execute("CREATE EXTENSION vector")
                setup.execute(
                    "CREATE TABLE soul_nodes (id text PRIMARY KEY, content text, tags text[], "
                    "parents text[], pinned boolean, score float8, created_at timestamptz, "
                    "updated_at timestamptz, last_accessed timestamptz, access_count int, "
                    "metadata jsonb, agent text, search_vec tsvector, embedding vector(1536))"
                )
                setup.execute(
                    "CREATE TABLE soul_edges (parent_id text, child_id text, relation text)"
                )
                with setup.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO soul_nodes VALUES (%s, %s, %s, %s, false, 1, now(), "
                        "now(), now(), 0, %s, %s, to_tsvector(%s), %s)",
                        [
                            (
                                "overlap",
                                "fleet fleet",
                                ["retrieval"],
                                [],
                                "{}",
                                "test_agent",
                                "fleet fleet",
                                json.dumps([1.0, 0.1] + [0.0] * 1534),
                            ),
                            (
                                "semantic_only",
                                "paraphrase",
                                None,
                                [],
                                "{}",
                                "test_agent",
                                "paraphrase",
                                json.dumps(vector),
                            ),
                            ("fts_only", "fleet", [], [], "{}", "test_agent", "fleet", None),
                        ],
                    )
            rpc = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "soul_search",
                        "arguments": {"query": "fleet", "limit": limit, "token": "mcp-test-token"},
                    },
                },
            ]
            with HTTPServer(("127.0.0.1", 0), Embeddings) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    env = dict(
                        os.environ,
                        MAC_HUB_URL=f"http://127.0.0.1:{server.server_port}",
                        HERMES_HOME=str(tmp_path),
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
                            "test_agent",
                        ],
                        input="\n".join(json.dumps(r) for r in rpc) + "\n",
                        capture_output=True,
                        text=True,
                        timeout=20,
                        env=env,
                    )
                finally:
                    server.shutdown()
                    thread.join(timeout=5)
                assert not thread.is_alive()
            assert completed.returncode == 0, completed.stderr
            if outage:
                assert "semantic path unavailable" in completed.stderr
                assert "503" in completed.stderr
                assert "embedding maintenance" in completed.stderr
            else:
                assert completed.stderr == ""
            replies = [json.loads(line) for line in completed.stdout.splitlines()]
            assert [r["id"] for r in replies] == [1, 2, 3]
            assert replies[0]["result"]["serverInfo"]["name"] == "mac-soul"
            specs = [s for s in replies[1]["result"]["tools"] if s["name"] == "soul_search"]
            assert len(specs) == 1
            assert specs[0]["inputSchema"]["required"] == ["query"]
            result = replies[2]["result"]
            assert not result.get("isError"), result
            assert "_hybrid_unavailable" not in result, result
            hits = json.loads(result["content"][0]["text"])
            if isinstance(hits, dict):
                hits = hits["result"]
            expected_ids = ["overlap", "fts_only"] if outage else ["overlap", "semantic_only"]
            assert [r["id"] for r in hits] == expected_ids[:limit]
            assert [r["rank"] for r in hits] == list(range(1, limit + 1))
            expected_method = "fts" if outage else "hybrid"
            assert all(r["method"] == expected_method and r["agent"] == "test_agent" for r in hits)
            if outage:
                assert all(r["score"] > 0 for r in hits)
                if limit == 2:
                    assert hits[0]["score"] > hits[1]["score"]
            else:
                assert hits[0]["score"] == pytest.approx(0.4 / 61 + 0.6 / 62, abs=1e-6)
            assert hits[0]["content"] == "fleet fleet"
            assert hits[0]["tags"] == ["retrieval"]
            if limit == 2:
                assert hits[1]["tags"] == []
                if not outage:
                    assert hits[1]["score"] == pytest.approx(0.6 / 61, abs=1e-6)
                assert hits[1]["content"] == ("fleet" if outage else "paraphrase")
            assert requests == [
                (
                    "/v1/embeddings",
                    "Bearer mcp-test-token",
                    {"model": _sws().EMBEDDING_MODEL, "input": "fleet", "dimensions": 1536},
                )
            ]
            with psycopg.connect(dsn) as verify:
                touches = dict(verify.execute("SELECT id, access_count FROM soul_nodes").fetchall())
            assert touches == {
                node: int(node in [r["id"] for r in hits])
                for node in ("overlap", "semantic_only", "fts_only")
            }
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))


@pytest.mark.parametrize("agent", [None, "test_agent"])
def test_semantic_agent_filter_binds_parameters_in_sql_order(agent):
    sws = _sws()
    driver, connection = _make_psycopg_mock([])
    with (
        patch.object(sws, "psycopg", driver),
        patch.object(sws, "_HAS_PSYCOPG", True),
        patch.object(sws, "_embed", return_value=[0.1, 0.2]),
    ):
        assert (
            sws.semantic_search(
                "retrieval",
                agent=agent,
                limit=3,
                db_url="postgresql://test/db",
                token="test_token",
            )
            == []
        )
    sql, params = connection.cursor.return_value.execute.call_args.args
    if agent:
        assert sql.index("AND agent = %s") < sql.index("ORDER BY embedding <=> %s::vector")
    else:
        assert "AND agent = %s" not in sql
    assert params == ["[0.1,0.2]"] + ([agent] if agent else []) + ["[0.1,0.2]", 3]
    connection.close.assert_called_once()


@pytest.mark.parametrize("agent", [None, "target_agent"])
def test_semantic_agent_filter_returns_real_pgvector_neighbors(agent):
    """Execute real vector SQL: filtering must precede similarity ordering."""
    import uuid

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    from mac.test_support import test_dsn

    schema = "search_neighbors_" + uuid.uuid4().hex
    base_dsn = test_dsn()
    with psycopg.connect(base_dsn, autocommit=True) as conn:
        available = conn.execute(
            "SELECT 1 FROM pg_available_extensions WHERE name = %s", ("vector",)
        ).fetchone()
        if not available:
            pytest.skip("test PostgreSQL does not provide the pgvector extension")
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(
                sql.SQL(
                    "CREATE TABLE {}.soul_nodes "
                    "(id text, agent text, content text, tags text[], embedding public.vector(2))"
                ).format(sql.Identifier(schema))
            )
            conn.execute(
                sql.SQL(
                    "INSERT INTO {}.soul_nodes VALUES "
                    "(%s, %s, %s, %s, %s), "
                    "(%s, %s, %s, %s, %s), "
                    "(%s, %s, %s, %s, %s)"
                ).format(sql.Identifier(schema)),
                (
                    "other",
                    "other_agent",
                    "other exact match",
                    [],
                    "[1,0]",
                    "near",
                    "target_agent",
                    "near target",
                    ["retrieval"],
                    "[1,0.1]",
                    "far",
                    "target_agent",
                    "far target",
                    [],
                    "[0,1]",
                ),
            )
            scoped_dsn = make_conninfo(base_dsn, options=f"-csearch_path={schema},public")
            with patch.object(_sws(), "_embed", return_value=[1.0, 0.0]):
                results = _sws().semantic_search(
                    "neighbors", agent=agent, limit=3, db_url=scoped_dsn, token="test"
                )
            assert [r.id for r in results] == (
                ["near", "far"] if agent else ["other", "near", "far"]
            )
            assert [r.rank for r in results] == list(range(1, len(results) + 1))
            assert all(r.method == "semantic" for r in results)
            assert results[-1].score == pytest.approx(0.0)
            if agent:
                assert all(r.agent == agent for r in results)
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.parametrize("limit", [1, 3])
def test_filtered_hybrid_keeps_vector_matches_and_excludes_other_agents(limit):
    """Filtered vector errors must not silently degrade hybrid results to FTS."""
    import uuid

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from mac.test_support import test_dsn

    schema = "filtered_hybrid_" + uuid.uuid4().hex
    base_dsn = test_dsn()
    with psycopg.connect(base_dsn, autocommit=True) as conn:
        if not conn.execute(
            "SELECT 1 FROM pg_available_extensions WHERE name = %s", ("vector",)
        ).fetchone():
            pytest.skip("test PostgreSQL does not provide pgvector")
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(
                sql.SQL(
                    "CREATE TABLE {}.soul_nodes (id text, agent text, content text, "
                    "tags text[], search_vec tsvector, embedding public.vector(1536))"
                ).format(sql.Identifier(schema))
            )
            query_vec = [1.0] + [0.0] * 1535
            overlap_vec = [1.0, 0.1] + [0.0] * 1534
            with conn.cursor() as cur:
                cur.executemany(
                    sql.SQL(
                        "INSERT INTO {}.soul_nodes VALUES "
                        "(%s, %s, %s, %s, to_tsvector('english', %s), %s)"
                    ).format(sql.Identifier(schema)),
                    [
                        (
                            "overlap",
                            "test_agent",
                            "fleet fleet fleet",
                            ["retrieval"],
                            "fleet fleet fleet",
                            json.dumps(overlap_vec),
                        ),
                        (
                            "semantic_only",
                            "test_agent",
                            "paraphrase",
                            None,
                            "paraphrase",
                            json.dumps(query_vec),
                        ),
                        ("fts_only", "test_agent", "fleet", [], "fleet", None),
                        (
                            "distractor",
                            "other_agent",
                            "fleet fleet fleet fleet",
                            [],
                            "fleet fleet fleet fleet",
                            json.dumps(query_vec),
                        ),
                    ],
                )
            scoped_dsn = make_conninfo(base_dsn, options=f"-csearch_path={schema},public")
            with patch.object(_sws(), "_embed", return_value=query_vec):
                results = _sws().hybrid_search(
                    "fleet", agent="test_agent", limit=limit, db_url=scoped_dsn, token="test"
                )
            assert [r.id for r in results] == ["overlap", "semantic_only", "fts_only"][:limit]
            assert [r.rank for r in results] == list(range(1, len(results) + 1))
            assert all(r.method == "hybrid" and r.agent == "test_agent" for r in results)
            assert results[0].score == pytest.approx(0.4 / 61 + 0.6 / 62)
            assert results[0].content == "fleet fleet fleet"
            assert results[0].tags == ["retrieval"]
            if limit > 1:
                assert results[1].score == pytest.approx(0.6 / 61)
                assert results[1].tags == []
                assert results[2].score == pytest.approx(0.4 / 62)
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.parametrize("limit", [1, 3])
def test_filtered_cli_uses_http_embedding_and_real_pgvector(limit):
    """CLI agent scoping survives real HTTP, SQL, fusion, and JSON serialization."""
    import uuid
    import os
    import subprocess
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from mac.test_support import test_dsn

    schema = "filtered_hybrid_" + uuid.uuid4().hex
    base_dsn = test_dsn()
    with psycopg.connect(base_dsn, autocommit=True) as conn:
        if not conn.execute(
            "SELECT 1 FROM pg_available_extensions WHERE name = %s", ("vector",)
        ).fetchone():
            pytest.skip("test PostgreSQL does not provide pgvector")
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            conn.execute(
                sql.SQL(
                    "CREATE TABLE {}.soul_nodes (id text, agent text, content text, "
                    "tags text[], search_vec tsvector, embedding public.vector(1536))"
                ).format(sql.Identifier(schema))
            )
            query_vec = [1.0] + [0.0] * 1535
            overlap_vec = [1.0, 0.1] + [0.0] * 1534
            with conn.cursor() as cur:
                cur.executemany(
                    sql.SQL(
                        "INSERT INTO {}.soul_nodes VALUES "
                        "(%s, %s, %s, %s, to_tsvector('english', %s), %s)"
                    ).format(sql.Identifier(schema)),
                    [
                        (
                            "overlap",
                            "test_agent",
                            "fleet fleet fleet",
                            ["retrieval"],
                            "fleet fleet fleet",
                            json.dumps(overlap_vec),
                        ),
                        (
                            "semantic_only",
                            "test_agent",
                            "paraphrase",
                            None,
                            "paraphrase",
                            json.dumps(query_vec),
                        ),
                        ("fts_only", "test_agent", "fleet", [], "fleet", None),
                        (
                            "distractor",
                            "other_agent",
                            "fleet fleet fleet fleet",
                            [],
                            "fleet fleet fleet fleet",
                            json.dumps(query_vec),
                        ),
                    ],
                )
            scoped_dsn = make_conninfo(base_dsn, options=f"-csearch_path={schema},public")
            requests = []

            class EmbeddingHandler(BaseHTTPRequestHandler):
                def do_POST(self):
                    requests.append(
                        (
                            self.path,
                            self.headers.get("Authorization"),
                            json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                        )
                    )
                    body = json.dumps({"data": [{"embedding": query_vec}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, *_args):
                    pass

            server = ThreadingHTTPServer(("127.0.0.1", 0), EmbeddingHandler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                completed = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "mac.semantic_world_search",
                        "fleet",
                        "--agent",
                        "test_agent",
                        "--limit",
                        str(limit),
                        "--db-url",
                        scoped_dsn,
                        "--hub-url",
                        f"http://127.0.0.1:{server.server_port}",
                        "--token",
                        "test_cli_token",
                        "--json",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=20,
                    env={**os.environ, "NO_PROXY": "127.0.0.1"},
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)
            assert not thread.is_alive()
            assert completed.returncode == 0, completed.stderr
            assert completed.stderr == ""
            assert requests == [
                (
                    "/v1/embeddings",
                    "Bearer test_cli_token",
                    {"model": _sws().EMBEDDING_MODEL, "input": "fleet", "dimensions": 1536},
                )
            ]
            results = json.loads(completed.stdout)
            assert [r["id"] for r in results] == ["overlap", "semantic_only", "fts_only"][:limit]
            assert [r["rank"] for r in results] == list(range(1, len(results) + 1))
            assert all(r["method"] == "hybrid" and r["agent"] == "test_agent" for r in results)
            assert results[0]["score"] == pytest.approx(0.4 / 61 + 0.6 / 62)
            assert results[0]["content"] == "fleet fleet fleet"
            assert results[0]["tags"] == ["retrieval"]
            if limit > 1:
                assert results[1]["score"] == pytest.approx(0.6 / 61)
                assert results[1]["tags"] == []
                assert results[2]["score"] == pytest.approx(0.4 / 62)
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_mcp_integration_skips_without_optional_pgvector(tmp_path):
    """Stock PostgreSQL must not fail an optional vector integration probe."""
    import psycopg

    admin = MagicMock()
    admin.execute.return_value.fetchone.return_value = None
    with patch.object(psycopg, "connect") as connect:
        connect.return_value.__enter__.return_value = admin
        with pytest.raises(pytest.skip.Exception, match="pgvector"):
            test_pg_search_mcp_stdio_persists_touch(1, False, tmp_path)

    assert admin.execute.call_count == 1
    assert "pg_available_extensions" in admin.execute.call_args.args[0]
