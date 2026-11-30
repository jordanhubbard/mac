"""Tests for Q52 cross-agent synthesis seeder."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, call

import pytest


# ---------------------------------------------------------------------------
# Helpers / stubs
# ---------------------------------------------------------------------------


def _make_node(node_id: str, agent: str, content: str, tags: list[str]) -> dict:
    return {"id": node_id, "agent": agent, "content": content, "tags": tags}


def _make_candidate(term: str, agent_a: str, agent_b: str) -> dict:
    return {
        "term": term,
        "agents": [agent_a, agent_b],
        "node_a": _make_node(
            f"node_{agent_a}_1", agent_a, f"Content from {agent_a}", [term, "fleet"]
        ),
        "node_b": _make_node(
            f"node_{agent_b}_1", agent_b, f"Content from {agent_b}", [term, "fleet"]
        ),
    }


# ---------------------------------------------------------------------------
# Unit: synthesis content shape
# ---------------------------------------------------------------------------


class TestSynthesisContent:
    def test_synthesis_content_cites_both_agents(self):
        """Synthesis content must name both source agents."""
        from mac.q52_cross_agent_synthesis import write_synthesis_node_and_edges

        cand = _make_candidate("theorem", "bullwinkle", "natasha")

        # Capture the INSERT call
        mock_conn = MagicMock()
        mock_cur = mock_conn.cursor.return_value.__enter__.return_value
        # First execute (INSERT INTO soul_nodes) returns a row
        mock_cur.fetchone.side_effect = [{"id": "q52_synth_abc"}, None, None, []]
        # Second cur.execute (fleet_memory) returns empty
        mock_cur.fetchall.return_value = []

        with patch("mac.q52_cross_agent_synthesis._connect", return_value=mock_conn):
            # We test content by inspecting the INSERT args
            # Collect all execute calls
            executions = []
            mock_cur.execute.side_effect = lambda sql, params=None: executions.append((sql, params))
            mock_cur.fetchone.side_effect = [{"id": "q52_synth_abc"}, None]
            mock_cur.fetchall.return_value = []

            write_synthesis_node_and_edges(mock_conn, cand, dry_run=False)

        # Find the soul_nodes INSERT
        insert_call = next(
            (p for sql, p in executions if sql and "INSERT INTO soul_nodes" in sql),
            None,
        )
        assert insert_call is not None, "Expected INSERT INTO soul_nodes"
        content = insert_call[1]  # second positional param
        assert "bullwinkle" in content
        assert "natasha" in content
        assert "theorem" in content
        assert "Q52 SYNTHESIS" in content

    def test_synthesis_uses_correct_relation(self):
        """soul_edges must use 'converges_with', which passes the check constraint."""
        from mac.q52_cross_agent_synthesis import write_synthesis_node_and_edges

        cand = _make_candidate("continuity", "bullwinkle", "natasha")

        executions: list[tuple] = []
        mock_conn = MagicMock()
        mock_cur = mock_conn.cursor.return_value.__enter__.return_value
        mock_cur.execute.side_effect = lambda sql, params=None: executions.append((sql, params))
        mock_cur.fetchone.side_effect = [{"id": "q52_synth_xyz"}, None]
        mock_cur.fetchall.return_value = []

        write_synthesis_node_and_edges(mock_conn, cand, dry_run=False)

        edge_calls = [
            (sql, params) for sql, params in executions if sql and "INSERT INTO soul_edges" in sql
        ]
        assert len(edge_calls) == 2, "Expected two soul_edge inserts (one per source)"
        for sql, _ in edge_calls:
            assert "converges_with" in sql

    def test_dry_run_writes_nothing(self):
        """Dry run must not call commit or execute any INSERTs."""
        from mac.q52_cross_agent_synthesis import write_synthesis_node_and_edges

        cand = _make_candidate("research", "bullwinkle", "natasha")

        mock_conn = MagicMock()
        result = write_synthesis_node_and_edges(mock_conn, cand, dry_run=True)

        assert result is None
        mock_conn.commit.assert_not_called()
        mock_conn.__enter__.return_value.cursor.assert_not_called()


# ---------------------------------------------------------------------------
# Unit: baseline measurement
# ---------------------------------------------------------------------------


class TestBaseline:
    def test_baseline_returns_expected_keys(self):
        """cross_agent_baseline must return the measurement dict shape."""
        from mac.q52_cross_agent_synthesis import cross_agent_baseline

        mock_conn = MagicMock()
        mock_cur = mock_conn.cursor.return_value.__enter__.return_value
        mock_cur.fetchone.side_effect = [{"n": 169}, {"n": 9}]
        mock_cur.fetchall.return_value = [
            {"agent": "natasha", "n": 2032},
            {"agent": "bullwinkle", "n": 1383},
        ]

        result = cross_agent_baseline(mock_conn)
        assert "soul_cross_agent_edges" in result
        assert "fleet_memory_cross_agent_edges" in result
        assert "per_agent_node_counts" in result
        assert result["soul_cross_agent_edges"] == 169
        assert result["fleet_memory_cross_agent_edges"] == 9


# ---------------------------------------------------------------------------
# Unit: candidate shape
# ---------------------------------------------------------------------------


class TestCandidateShape:
    def test_candidate_has_required_fields(self):
        """Candidate dict must have term, agents, node_a, node_b."""
        cand = _make_candidate("theorem", "bullwinkle", "natasha")
        assert "term" in cand
        assert "agents" in cand
        assert "node_a" in cand
        assert "node_b" in cand
        assert cand["node_a"]["agent"] != cand["node_b"]["agent"]

    def test_synthesis_node_id_is_deterministic_prefix(self):
        """Synthesis node IDs must start with 'q52_synth_'."""
        from mac.q52_cross_agent_synthesis import write_synthesis_node_and_edges

        cand = _make_candidate("measurement", "bullwinkle", "natasha")
        executions: list[tuple] = []
        mock_conn = MagicMock()
        mock_cur = mock_conn.cursor.return_value.__enter__.return_value
        mock_cur.execute.side_effect = lambda sql, params=None: executions.append((sql, params))
        mock_cur.fetchone.side_effect = [{"id": "captured"}, None]
        mock_cur.fetchall.return_value = []

        node_id = write_synthesis_node_and_edges(mock_conn, cand, dry_run=False)
        # The id is passed as first param of soul_nodes INSERT
        insert_call = next(
            (
                (sql, params)
                for sql, params in executions
                if sql and "INSERT INTO soul_nodes" in sql
            ),
            None,
        )
        assert insert_call is not None
        inserted_id = insert_call[1][0]  # first param
        assert inserted_id.startswith("q52_synth_"), f"Got: {inserted_id}"
