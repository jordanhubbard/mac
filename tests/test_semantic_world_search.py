"""Unit tests for mac.semantic_world_search.

Most database and HTTP calls are mocked. The pgvector neighbor regression
uses the configured test PostgreSQL when the vector extension is available.
"""

from __future__ import annotations

import json
import sys
import types
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers to build a fake psycopg2 environment
# ---------------------------------------------------------------------------


def _make_psycopg2_mock(rows: list[dict]) -> tuple[MagicMock, MagicMock]:
    """Return a (psycopg2_mod, conn_mock) pair that returns *rows* from fetchall."""
    cur = MagicMock()
    cur.__enter__ = lambda s: s
    cur.__exit__ = MagicMock(return_value=False)
    cur.fetchall.return_value = rows

    conn = MagicMock()
    conn.__enter__ = lambda s: s
    conn.__exit__ = MagicMock(return_value=False)
    conn.cursor.return_value = cur

    extras_mod = types.SimpleNamespace(RealDictCursor=dict)

    psycopg2_mod = MagicMock()
    psycopg2_mod.connect.return_value = conn
    psycopg2_mod.extras = extras_mod

    return psycopg2_mod, conn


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
        psycopg2_mock, _ = _make_psycopg2_mock(rows)

        with patch.dict(
            sys.modules, {"psycopg2": psycopg2_mock, "psycopg2.extras": psycopg2_mock.extras}
        ):
            sws = _sws()
            # Patch the module-level psycopg2 reference
            with (
                patch.object(sws, "psycopg2", psycopg2_mock),
                patch.object(sws, "_HAS_PSYCOPG2", True),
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
        psycopg2_mock, _ = _make_psycopg2_mock(rows)

        with (
            patch.object(_sws(), "psycopg2", psycopg2_mock),
            patch.object(_sws(), "_HAS_PSYCOPG2", True),
        ):
            results = _sws().fts_search("anything", db_url="postgresql://test/db")

        assert results[0].tags == []

    def test_raises_when_psycopg2_unavailable(self):
        sws = _sws()
        with patch.object(sws, "_HAS_PSYCOPG2", False):
            with pytest.raises(RuntimeError, match="psycopg2 not available"):
                sws.fts_search("query", db_url="postgresql://test/db")

    def test_agent_filter_applied(self):
        """When agent= is passed, the query should include the agent."""
        cur = MagicMock()
        cur.__enter__ = lambda s: s
        cur.__exit__ = MagicMock(return_value=False)
        cur.fetchall.return_value = []
        conn = MagicMock()
        conn.cursor.return_value = cur
        psycopg2_mock = MagicMock()
        psycopg2_mock.connect.return_value = conn
        psycopg2_mock.extras = types.SimpleNamespace(RealDictCursor=dict)

        sws = _sws()
        with patch.object(sws, "psycopg2", psycopg2_mock), patch.object(sws, "_HAS_PSYCOPG2", True):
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
        psycopg2_mock, _ = _make_psycopg2_mock(fts_rows)

        sws = _sws()
        with (
            patch.object(sws, "psycopg2", psycopg2_mock),
            patch.object(sws, "_HAS_PSYCOPG2", True),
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


@pytest.mark.parametrize("agent", [None, "test_agent"])
def test_semantic_agent_filter_binds_parameters_in_sql_order(agent):
    sws = _sws()
    driver, connection = _make_psycopg2_mock([])
    with (
        patch.object(sws, "psycopg2", driver),
        patch.object(sws, "_HAS_PSYCOPG2", True),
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


@pytest.mark.parametrize("limit", [0, -1, True, False, 1.5, "2", None])
def test_fts_rejects_invalid_limits_before_database(limit):
    sws = _sws()
    driver, connection = _make_psycopg2_mock([])
    with patch.object(sws, "psycopg2", driver), patch.object(sws, "_HAS_PSYCOPG2", True):
        with pytest.raises(ValueError, match="^limit must be a positive integer$"):
            sws.fts_search("fleet", limit=limit, db_url="postgresql://unused/test")
    driver.connect.assert_not_called()


@pytest.mark.parametrize("limit", [0, -1, True, False, 1.5, "2", None])
def test_semantic_rejects_invalid_limits_before_embedding(limit):
    sws = _sws()
    driver, connection = _make_psycopg2_mock([])
    with (
        patch.object(sws, "psycopg2", driver),
        patch.object(sws, "_HAS_PSYCOPG2", True),
        patch.object(sws, "_embed", return_value=[0.1, 0.2]) as embed,
    ):
        with pytest.raises(ValueError, match="^limit must be a positive integer$"):
            sws.semantic_search(
                "fleet", limit=limit, db_url="postgresql://unused/test", token="fixture"
            )
    embed.assert_not_called()
    driver.connect.assert_not_called()


@pytest.mark.parametrize("limit", [0, -1, True, False, 1.5, "2", None])
def test_hybrid_rejects_invalid_limits_before_either_search(limit):
    sws = _sws()
    with (
        patch.object(sws, "fts_search", return_value=[]) as fts,
        patch.object(sws, "semantic_search", return_value=[]) as semantic,
    ):
        with pytest.raises(ValueError, match="^limit must be a positive integer$"):
            sws.hybrid_search("fleet", limit=limit, db_url="postgresql://unused/test")
    fts.assert_not_called()
    semantic.assert_not_called()


@pytest.mark.parametrize("limit", ["0", "-1"])
def test_cli_rejects_nonpositive_limit_as_usage_error(limit):
    import os
    import subprocess

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "mac.semantic_world_search",
            "fleet",
            "--limit",
            limit,
            "--db-url",
            "postgresql://127.0.0.1:1/unused",
        ],
        capture_output=True,
        text=True,
        timeout=5,
        env={**os.environ, "PYTHONPATH": "src"},
    )
    assert completed.returncode == 2, completed.stderr
    assert "limit must be a positive integer" in completed.stderr
    assert "Traceback" not in completed.stderr
    assert completed.stdout == ""
