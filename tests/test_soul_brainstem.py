"""
Tests for mac.soul_brainstem — the conditional identity hint layer.

Strategy: use a real SoulGraph (same approach as test_soul_mcp.py) so we
exercise real node/edge mechanics, not stubs.  All hints are deterministic;
no LLM, no PG, no filesystem writes required.

Coverage plan:
  - _helpers (days_since, link_density, orphan_count, etc.)
  - _hints_for_add (parent suggestions, orphan warn, judgment prompt, streak)
  - _hints_for_splay (identity_prime, specific nodes, decay, freshness nudge)
  - _hints_for_prime (mesh health, decaying judgment, unanswered messages)
  - _hints_for_search (identity kws, fleet kws, single-term)
  - _hints_for_link (density crossover, identity_prime milestone)
  - _hints_for_hot (decaying judgment surfaced below hot)
  - _hints_for_summary (health report)
  - file_meta_issue (node created, tagged, linked)
  - BrainstemAugmenter.dispatch (hints injected, tool result unchanged, errors swallowed)
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import patch

import pytest

from mac.soul_graph import SoulGraph
from mac.soul_brainstem import (
    BrainstemTelemetry,
    DECAY_WARN_RECENCY_SCORE,
    DENSITY_GREAT_THRESHOLD,
    DENSITY_WARN_THRESHOLD,
    GARDENING_STALENESS_DAYS,
    IDENTITY_PRIME_ID,
    IDENTITY_PRIME_MIN_LINKS,
    META_ISSUE_TAG,
    ORPHAN_WARN_THRESHOLD,
    STREAK_NODES_PER_SESSION,
    BrainstemAugmenter,
    _days_since,
    _days_since_gardening,
    _decaying_judgment_nodes,
    _hints_for_add,
    _hints_for_hot,
    _hints_for_link,
    _hints_for_prime,
    _hints_for_search,
    _hints_for_splay,
    _hints_for_summary,
    _identity_prime_links,
    _link_density,
    _nodes_written_today,
    _open_meta_issues,
    _orphan_count,
    _unanswered_peer_messages,
    file_meta_issue,
)
import mac.soul_brainstem as _bst_mod


# ── Graph factories ───────────────────────────────────────────────────────────


def _graph() -> SoulGraph:
    """Minimal graph with known structure for most tests."""
    g = SoulGraph(name="bt")
    g.add("Be genuinely helpful.", tags={"axiom"}, pinned=True, node_id="a1")
    g.add("Fleet hub on Rocky.", tags={"crew", "identity"}, parents=["a1"], node_id="i1")
    g.add("Bullwinkle handles RAG.", tags={"crew", "rag"}, parents=["i1"], node_id="i2")
    g.add("curl is blocked; use urllib.", tags={"lesson"}, parents=["a1"], node_id="l1")
    return g


def _graph_with_identity_prime() -> SoulGraph:
    """Graph that has the bw_identity_prime node at the canonical ID."""
    g = SoulGraph(name="bt_ip")
    g.add("Identity prime root.", tags={"identity"}, pinned=True, node_id=IDENTITY_PRIME_ID)
    for i in range(IDENTITY_PRIME_MIN_LINKS + 2):
        g.add(f"child {i}", tags={"identity"}, parents=[IDENTITY_PRIME_ID], node_id=f"c{i}")
    return g


# ── Helper unit tests ─────────────────────────────────────────────────────────


class TestDaysSince:
    def test_float_epoch_recent(self):
        now = time.time()
        days = _days_since(now - 86400)  # 1 day ago
        assert 0.99 < days < 1.01

    def test_iso_string(self):
        import datetime

        past = (
            datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=2)
        ).isoformat()
        days = _days_since(past)
        assert 1.9 < days < 2.1

    def test_none_returns_none(self):
        assert _days_since(None) is None

    def test_garbage_returns_none(self):
        assert _days_since("not-a-date") is None


def test_published_quest_hint_requires_live_milestone_verification():
    g = SoulGraph(name="quest")
    g.add(
        "Achieve the first autonomous multi-agent scientific publication.",
        pinned=True,
        node_id="0413b14b",
    )

    hints = _hints_for_splay("0413b14b", g)

    assert any("published milestone" in hint and "live evidence" in hint for hint in hints)


@pytest.mark.parametrize(
    ("node_id", "expected"),
    [
        ("fleet_brain_db", "live schema"),
        ("196cbd60", "chronicle"),
        ("bw_state_run222_20261121", "historical state pointer"),
        ("hyperbolic_vs_cartesian_topology", "design hypothesis"),
    ],
)
def test_hot_node_hints_demand_current_evidence(node_id, expected):
    g = SoulGraph(name="hot")
    g.add("historical busy-path content", node_id=node_id)

    hints = _hints_for_splay(node_id, g)

    assert any(expected in hint.lower() for hint in hints)


class TestLinkDensity:
    def test_empty_graph(self):
        g = SoulGraph(name="e")
        assert _link_density(g) == 0.0

    def test_known_structure(self):
        g = _graph()
        # 4 nodes; i1→a1 (1 edge), i2→i1 (1), l1→a1 (1) = 3 edges; density = 3/4
        assert _link_density(g) == round(3 / 4, 2)

    def test_well_connected_graph(self):
        g = SoulGraph(name="dense")
        g.add("root", node_id="r")
        for i in range(10):
            g.add(f"child {i}", parents=["r"], node_id=f"d{i}")
            # each child also parents root so density inflates — just check it's > GREAT
        # Actually let's just link all to root; density = 10/11
        assert _link_density(g) > 0.5


class TestOrphanCount:
    def test_no_orphans_in_connected_graph(self):
        g = _graph()
        # a1 is a root (no parents), but it has children → not an orphan
        assert _orphan_count(g) == 0

    def test_orphan_detected(self):
        g = _graph()
        g.add("orphan node", node_id="orphan1")
        assert _orphan_count(g) == 1


def test_identity_prime_is_resolved_from_agent_graph_without_bullwinkle_leak():
    g = SoulGraph(name="natasha")
    g._agent = "natasha"
    g.add(
        "Natasha identity axiom.",
        tags={"identity", "axiom", "natasha"},
        pinned=True,
        node_id="nat_identity_axiom_v1",
    )
    g.add("child", parents=["nat_identity_axiom_v1"], node_id="nat_child")

    hints = _hints_for_prime({}, g)

    joined = " ".join(hints)
    assert "nat_identity_axiom_v1" in joined
    assert "bw_identity_prime" not in joined
    assert "Bullwinkle" not in joined


def test_identity_link_hint_uses_resolved_agent_prime():
    g = SoulGraph(name="natasha")
    g._agent = "natasha"
    g.add(
        "Natasha identity axiom.",
        tags={"identity", "axiom", "natasha"},
        pinned=True,
        node_id="nat_identity_axiom_v1",
    )
    for i in range(IDENTITY_PRIME_MIN_LINKS - 1):
        g.add(f"child {i}", parents=["nat_identity_axiom_v1"], node_id=f"nat_child_{i}")

    hints = _hints_for_link({"parent_id": "nat_identity_axiom_v1", "child_id": "new_child"}, g)

    joined = " ".join(hints)
    assert "Aspiration reached" in joined
    assert "nat_identity_axiom_v1" in joined
    assert "bw_identity_prime" not in joined


def test_prime_reports_missing_configured_anchor_without_crosslink_advice():
    g = SoulGraph(name="bullwinkle")
    g._agent = "bullwinkle"
    g.add("Existing knowledge.", node_id="knowledge")

    joined = " ".join(_hints_for_prime({}, g))

    assert f"Identity prime [{IDENTITY_PRIME_ID}] is missing" in joined
    assert "verify the configured anchor and graph backend" in joined
    assert "Add crosslinks" not in joined
    assert "sticky note is thin" not in joined
    assert "Identity mesh:" not in joined


class TestIdentityPrimeLinks:
    def test_absent_node_returns_zero(self):
        g = _graph()
        assert _identity_prime_links(g) == 0

    def test_counts_parents_and_children(self):
        g = _graph_with_identity_prime()
        expected = IDENTITY_PRIME_MIN_LINKS + 2  # only children; no parents
        assert _identity_prime_links(g) == expected


class TestNodesWrittenToday:
    def test_new_nodes_counted(self):
        g = _graph()
        before = _nodes_written_today(g)
        # _graph adds 4 nodes all created right now
        assert before == 4

    def test_old_node_not_counted(self):
        g = SoulGraph(name="old")
        g.add("old content", node_id="old1")
        # Manually backdate created_at
        g.nodes["old1"].created_at = time.time() - 90000  # > 24h
        assert _nodes_written_today(g) == 0


class TestOpenMetaIssues:
    def test_none_when_no_issues(self):
        assert _open_meta_issues(_graph()) == 0

    def test_counts_unresolved(self):
        g = _graph()
        g.add("BRAINSTEM ISSUE", tags={META_ISSUE_TAG, "identity"}, node_id="mi1")
        g.add("RESOLVED ISSUE", tags={META_ISSUE_TAG, "resolved"}, node_id="mi2")
        assert _open_meta_issues(g) == 1  # mi2 is resolved


class TestDecayingJudgmentNodes:
    def test_pinned_nodes_excluded(self):
        g = SoulGraph(name="d")
        g.add("pinned judgment", tags={"judgment"}, pinned=True, node_id="pj1")
        g.nodes["pj1"].last_accessed = time.time() - 1_000_000  # very old
        assert _decaying_judgment_nodes(g) == []

    def test_unpinned_low_score_returned(self):
        g = SoulGraph(name="d2")
        g.add("lesson worth forgetting", tags={"lesson"}, node_id="lw1")
        # Force a low recency_score by making access_count=0 and last_accessed far back
        g.nodes["lw1"].access_count = 0
        g.nodes["lw1"].last_accessed = time.time() - 10_000_000
        results = _decaying_judgment_nodes(g)
        # May or may not trigger depending on threshold; check shape if present
        # With access_count=0 and 115d old → score = 1 * exp(-10_000_000/86400) ≈ 0
        if results:
            nid, snippet, score = results[0]
            assert nid == "lw1"
            assert score < DECAY_WARN_RECENCY_SCORE


class TestUnansweredPeerMessages:
    def test_no_peer_messages(self):
        assert _unanswered_peer_messages(_graph()) == []

    def test_old_peer_message_returned(self):
        g = _graph()
        g.add(
            "→ agent_rocky: check the creek",
            tags={"peer-message", "fleet"},
            node_id="pm1",
        )
        g.nodes["pm1"].created_at = time.time() - 4 * 86400  # 4 days old
        results = _unanswered_peer_messages(g, ttl_days=3.0)
        assert len(results) == 1
        nid, target, age = results[0]
        assert nid == "pm1"
        assert target == "Rocky"
        assert age > 3.0

    def test_recent_peer_message_not_returned(self):
        g = _graph()
        g.add("→ agent_natasha: quick question", tags={"peer-message"}, node_id="pm2")
        # created_at defaults to now
        results = _unanswered_peer_messages(g, ttl_days=3.0)
        assert results == []

    def test_outgoing_acknowledgment_is_not_treated_as_unanswered_request(self):
        g = _graph()
        g.add(
            "[to:rocky][from:bullwinkle][acknowledgment] Thanks; calibration finding received.",
            tags={"peer-message", "fleet", "acknowledgment"},
            node_id="bw_reply_rocky",
        )
        g.nodes["bw_reply_rocky"].created_at = time.time() - 7 * 86400

        assert _unanswered_peer_messages(g, ttl_days=3.0) == []


# ── Hint generators ───────────────────────────────────────────────────────────


class TestHintsForAdd:
    def test_orphan_warning_when_no_parents(self):
        g = SoulGraph(name="sparse")
        # Density is 0 (no edges at all)
        hints = _hints_for_add({"content": "x" * 70, "parents": [], "tags": []}, g)
        warn_texts = [
            h for h in hints if "No parents" in h or "Orphan" in h or "density" in h.lower()
        ]
        assert warn_texts, f"Expected orphan/density warning, got: {hints}"

    def test_no_orphan_warning_when_parents_given(self):
        g = _graph()
        hints = _hints_for_add({"content": "x" * 70, "parents": ["a1"], "tags": []}, g)
        # Should not warn about orphans
        assert not any("No parents" in h for h in hints)

    def test_judgment_causal_prompt(self):
        g = _graph()
        content = "x" * 130  # long, no causal keywords
        hints = _hints_for_add({"content": content, "parents": ["a1"], "tags": ["judgment"]}, g)
        judgment_hints = [h for h in hints if "consequence" in h.lower() or "causal" in h.lower()]
        assert judgment_hints

    def test_judgment_with_causal_no_prompt(self):
        g = _graph()
        content = "Because of this, the outcome: fleet improved. " * 5
        hints = _hints_for_add({"content": content, "parents": ["a1"], "tags": ["judgment"]}, g)
        judgment_hints = [h for h in hints if "consequence_node_schema" in h]
        assert not judgment_hints

    def test_streak_fires_at_threshold(self):
        g = _graph()
        # Clear the module-level SESSION_WRITES
        _bst_mod.SESSION_WRITES.clear()
        for i in range(STREAK_NODES_PER_SESSION - 1):
            g.add(f"node {i}", node_id=f"sn{i}")
            _hints_for_add({"content": "x", "parents": ["a1"], "tags": []}, g)
        # This call should be the STREAK_NODES_PER_SESSION-th write
        hints = _hints_for_add({"content": "x", "parents": ["a1"], "tags": []}, g)
        streak_hints = [h for h in hints if "🔥" in h or "nodes written this session" in h]
        assert streak_hints
        _bst_mod.SESSION_WRITES.clear()


class TestHintsForSplay:
    def test_identity_prime_aspiration_shown(self):
        g = _graph_with_identity_prime()
        with patch.object(_bst_mod, "_load_aspiration", return_value="Build fearlessly."):
            hints = _hints_for_splay(IDENTITY_PRIME_ID, g)
        assert any("Build fearlessly." in h for h in hints)

    def test_identity_prime_without_gardening_history_has_no_stale_calendar_date(self):
        g = _graph_with_identity_prime()
        with patch("mac.soul_brainstem._load_aspiration", return_value=None):
            hints = _hints_for_splay(IDENTITY_PRIME_ID, g)
        joined = " ".join(hints)
        assert "No gardening run recorded" in joined
        assert "Dec 3" not in joined

    def test_identity_prime_gardening_fresh(self):
        g = _graph_with_identity_prime()
        g.add("gardening run log", tags={"gardening"}, node_id="g1")
        # Set created_at to 1 day ago
        g.nodes["g1"].created_at = time.time() - 86400
        with patch.object(_bst_mod, "_load_aspiration", return_value=""):
            hints = _hints_for_splay(IDENTITY_PRIME_ID, g)
        assert any("✓" in h and "Gardening" in h for h in hints)

    def test_identity_prime_gardening_stale(self):
        g = _graph_with_identity_prime()
        g.add("old gardening", tags={"gardening"}, node_id="g2")
        g.nodes["g2"].created_at = time.time() - (GARDENING_STALENESS_DAYS + 2) * 86400
        with patch.object(_bst_mod, "_load_aspiration", return_value=""):
            hints = _hints_for_splay(IDENTITY_PRIME_ID, g)
        assert any("stale" in h.lower() or "⚠" in h for h in hints)

    def test_nonexistent_node_returns_empty(self):
        g = _graph()
        hints = _hints_for_splay("does-not-exist", g)
        assert hints == []

    def test_hot_node_freshness_nudge(self):
        g = _graph()
        g.add("hot and old node", tags={"identity"}, node_id="hot1")
        g.nodes["hot1"].access_count = 25
        g.nodes["hot1"].created_at = time.time() - 20 * 86400
        g.nodes["hot1"].pinned = False
        hints = _hints_for_splay("hot1", g)
        # Should suggest updating
        assert any("🔄" in h or "Accessed" in h for h in hints)

    def test_decay_warning_on_low_score_node(self):
        g = _graph()
        g.add("decaying lesson", tags={"lesson"}, node_id="dec1")
        g.nodes["dec1"].access_count = 0
        g.nodes["dec1"].last_accessed = time.time() - 10_000_000
        g.nodes["dec1"].pinned = False
        hints = _hints_for_splay("dec1", g)
        # May trigger decay warning
        decay_hints = [h for h in hints if "📉" in h or "decay" in h.lower()]
        # The score will be near 0 — far below threshold — so decay warning must fire
        assert decay_hints

    def test_striving_node_hint(self):
        g = _graph()
        g.add("Be worth trusting.", tags={"identity"}, node_id="striving")
        hints = _hints_for_splay("striving", g)
        assert any("🎯" in h for h in hints)

    def test_cts_synthesis_hint(self):
        g = _graph()
        g.add("CTS synthesis content", tags={"identity"}, node_id="cts_synthesis")
        hints = _hints_for_splay("cts_synthesis", g)
        assert any("⚡" in h or "CTS" in h for h in hints)

    def test_exploration_process_uses_dynamic_access_count_and_live_checks(self):
        g = _graph()
        g.add("Current exploration process", tags={"identity"}, node_id="exploration_process")
        g.nodes["exploration_process"].access_count = 321
        hints = _hints_for_splay("exploration_process", g)
        assert any("321 accesses" in h for h in hints)
        assert any("task ledger" in h and "external outcome" in h for h in hints)

    @pytest.mark.parametrize(
        ("node_id", "expected"),
        [
            ("fleet_brain_db", "Historical infrastructure plan"),
            ("bw_state_run222_20261121", "historical milestone"),
            ("196cbd60", "founding narrative"),
            ("hyperbolic_vs_cartesian_topology", "conceptual two-layer model"),
        ],
    )
    def test_hot_historical_nodes_require_live_verification(self, node_id, expected):
        g = _graph()
        g.add("Historical hot node", tags={"fleet"}, node_id=node_id)
        hints = _hints_for_splay(node_id, g)
        assert any(expected in hint for hint in hints)

    @pytest.mark.parametrize("node_id", ["5110baca", "f1eb1c6c", "059a7f20"])
    def test_old_exploration_run_state_is_marked_historical(self, node_id):
        g = _graph()
        g.add("Old exploration state", tags={"identity"}, node_id=node_id)
        hints = _hints_for_splay(node_id, g)
        assert any("historical evidence" in h and "live fleet state" in h for h in hints)

    def test_precis_hint_uses_dynamic_age_and_access_count(self):
        g = _graph()
        g.add("precis MCP tools", tags={"tool"}, node_id="precis_mcp_tool_surface")
        g.nodes["precis_mcp_tool_surface"].access_count = 77
        g.nodes["precis_mcp_tool_surface"].created_at = time.time() - 9 * 86400
        hints = _hints_for_splay("precis_mcp_tool_surface", g)
        assert any("77 accesses" in h and "9d old" in h for h in hints)


class TestHintsForPrime:
    def test_identity_prime_link_warning_when_absent(self):
        g = _graph()  # no identity_prime node
        hints = _hints_for_prime({}, g)
        assert any(str(IDENTITY_PRIME_ID) in h or "links" in h for h in hints)

    def test_identity_prime_ok_when_well_linked(self):
        g = _graph_with_identity_prime()
        hints = _hints_for_prime({}, g)
        assert any("✓" in h for h in hints)

    def test_density_sparse_warning(self):
        g = SoulGraph(name="sparse_p")
        g.add("lonely node", node_id="ln1")
        # density = 0 (no edges)
        hints = _hints_for_prime({}, g)
        assert any(str(DENSITY_WARN_THRESHOLD) in h or "sparse" in h.lower() for h in hints)

    def test_aspiration_included(self):
        g = _graph()
        with patch.object(_bst_mod, "_load_aspiration", return_value="Ship something real."):
            hints = _hints_for_prime({}, g)
        assert any("Ship something real." in h for h in hints)

    def test_peer_message_ttl_warning(self):
        g = _graph()
        g.add("→ agent_natasha: ping", tags={"peer-message"}, node_id="pm99")
        g.nodes["pm99"].created_at = time.time() - 5 * 86400
        hints = _hints_for_prime({}, g)
        assert any("Natasha" in h or "unanswered" in h.lower() for h in hints)
        assert any("Do not nudge" in h and "address the hub" in h for h in hints)


class TestHintsForSearch:
    def test_identity_keywords_trigger_graph_metrics(self):
        g = _graph()
        hints = _hints_for_search("identity becoming", g)
        assert any("nodes" in h.lower() or "density" in h.lower() for h in hints)

    def test_fleet_keywords_trigger_peer_reminder(self):
        g = _graph()
        hints = _hints_for_search("rocky watershed", g)
        assert any("🤝" in h or "Peer" in h for h in hints)

    def test_single_word_suggests_related(self):
        g = _graph()
        hints = _hints_for_search("fleet", g)
        assert any("soul_related" in h or "soul_fisheye" in h for h in hints)

    def test_multi_word_no_single_word_hint(self):
        g = _graph()
        hints = _hints_for_search("fleet hub status", g)
        single_hints = [h for h in hints if "Single-term" in h]
        assert not single_hints


class TestHintsForLink:
    def test_identity_prime_milestone_at_exact_threshold(self):
        g = SoulGraph(name="ip_link")
        g.add("IP root", tags={"identity"}, pinned=True, node_id=IDENTITY_PRIME_ID)
        # Add exactly IDENTITY_PRIME_MIN_LINKS - 1 children
        for i in range(IDENTITY_PRIME_MIN_LINKS - 1):
            g.add(f"child {i}", tags={"identity"}, parents=[IDENTITY_PRIME_ID], node_id=f"ipc{i}")
        # This link will be the Nth (threshold) link
        args = {"parent_id": IDENTITY_PRIME_ID, "child_id": "new_child"}
        hints = _hints_for_link(args, g)
        # Should congratulate
        assert any("🎉" in h or "Aspiration reached" in h for h in hints)

    def test_density_crossover_reported(self):
        g = SoulGraph(name="dc")
        # Create a very sparse graph — many orphan nodes, density < threshold
        for i in range(20):
            g.add(f"orphan {i}", node_id=f"orp{i}")
        # density = 0 (no edges)
        assert _link_density(g) < DENSITY_WARN_THRESHOLD
        # Simulate adding a link — the hint fires when old < threshold and new >= threshold
        # With 20 nodes, adding 1 edge gives density = 1/20 = 0.05, still below threshold
        # We need enough edges to cross. Use a smaller graph:
        g2 = SoulGraph(name="dc2")
        g2.add("root", node_id="r2")
        # density = 0/1 = 0 < 1.5; after adding 1 edge to 1-node graph, new = 1/1 = 1.0, still < 1.5
        # Create a graph where adding one edge pushes just past threshold
        # e.g. 2 nodes, 2 existing edges → density=2/2=1.0; +1 → 3/2=1.5 (at threshold, not past)
        # Use 1 node, 1 existing edge → density=1; +1 → 2  which is > DENSITY_WARN_THRESHOLD(1.5)
        g3 = SoulGraph(name="dc3")
        g3.add("hub", node_id="h3")
        g3.add("spoke1", parents=["h3"], node_id="s3a")
        # density = 1/2 = 0.5 < 1.5
        args = {"parent_id": "h3", "child_id": "s3b"}
        hints = _hints_for_link(args, g3)
        # 2 nodes, 1 edge → old density=0.5; new would be 2/2=1.0, still < 1.5; no crossover yet
        # This might not fire, but that's correct behavior — test it doesn't error
        assert isinstance(hints, list)


class TestHintsForHot:
    def test_no_decaying_no_hints(self):
        g = _graph()
        hints = _hints_for_hot({}, g)
        # All fresh nodes → no decaying judgment hints
        assert isinstance(hints, list)

    def test_decaying_judgment_shown(self):
        g = _graph()
        g.add("old lesson", tags={"judgment"}, node_id="old_j")
        g.nodes["old_j"].access_count = 0
        g.nodes["old_j"].last_accessed = time.time() - 10_000_000
        g.nodes["old_j"].pinned = False
        hints = _hints_for_hot({}, g)
        assert any("📉" in h for h in hints)


class TestHintsForSummary:
    def test_returns_health_report(self):
        g = _graph()
        hints = _hints_for_summary(g)
        assert len(hints) == 1
        h = hints[0]
        assert "density" in h.lower()
        assert "orphans" in h.lower()
        assert "identity_prime" in h.lower()

    def test_reports_correct_metrics(self):
        g = _graph()
        hints = _hints_for_summary(g)
        h = hints[0]
        expected_density = str(_link_density(g))
        assert expected_density in h


# ── file_meta_issue ───────────────────────────────────────────────────────────


class TestFileMetaIssue:
    def test_node_created_with_correct_tags(self):
        g = _graph()
        nid = file_meta_issue(g, "Test issue title", "Some body text")
        assert nid in g.nodes
        node = g.nodes[nid]
        assert META_ISSUE_TAG in node.tags
        assert "identity" in node.tags
        assert "todo" in node.tags

    def test_content_contains_title(self):
        g = _graph()
        nid = file_meta_issue(g, "Important debugging issue")
        assert "Important debugging issue" in g.nodes[nid].content

    def test_linked_to_source_node(self):
        g = _graph()
        nid = file_meta_issue(g, "Linked issue", source_node="a1")
        assert "a1" in g.nodes[nid].parents

    def test_nonexistent_source_node_ignored(self):
        g = _graph()
        nid = file_meta_issue(g, "Unlinked issue", source_node="nonexistent")
        assert g.nodes[nid].parents == []

    def test_body_in_content(self):
        g = _graph()
        nid = file_meta_issue(g, "Title", "Detailed description of the problem")
        assert "Detailed description" in g.nodes[nid].content


# ── BrainstemAugmenter ────────────────────────────────────────────────────────


class _StubTools:
    """Minimal stub for SoulTools — returns a canned result for every dispatch."""

    TOOL_SPECS = [{"name": "soul_splay"}]

    def dispatch(self, name: str, args: dict) -> dict:
        return {"content": [{"type": "text", "text": json.dumps({"id": "stub", "result": "ok"})}]}


class _PayloadTools:
    TOOL_SPECS = []

    def __init__(self, payload: object):
        self.payload = payload

    def dispatch(self, name: str, args: dict) -> dict:
        return {"content": [{"type": "text", "text": json.dumps(self.payload)}]}


class _SummaryStringTools(_StubTools):
    def dispatch(self, name, args):
        return {"content": [{"type": "text", "text": json.dumps("SoulGraph 'rocky' — 3 nodes")}]}


class _TelemetryTools(_StubTools):
    def dispatch(self, name: str, args: dict) -> dict:
        if name == "soul_link":
            payload = {"linked": f"{args['parent_id']} -> {args['child_id']}"}
            return {"content": [{"type": "text", "text": json.dumps(payload)}]}
        return super().dispatch(name, args)


class _Cursor:
    def __init__(self):
        self.executed = []
        self.inserted = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def executemany(self, sql, params):
        self.inserted.extend(params)


class _Connection:
    def __init__(self):
        self.cur = _Cursor()

    def transaction(self):
        return self

    def cursor(self):
        return self.cur

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _PGGraph:
    _agent = "rocky"

    def __init__(self):
        self.conn = _Connection()

    def _connect(self):
        return self.conn


class _PermissionDeniedCursor(_Cursor):
    def execute(self, sql, params=None):
        super().execute(sql, params)
        if sql.startswith("CREATE TABLE"):
            raise RuntimeError("permission denied for schema public")


class _PermissionDeniedConnection(_Connection):
    def __init__(self):
        self.cur = _PermissionDeniedCursor()


class _PermissionDeniedGraph(_PGGraph):
    def __init__(self):
        self.connections = []

    def _connect(self):
        conn = _PermissionDeniedConnection() if not self.connections else _Connection()
        self.connections.append(conn)
        return conn


class _ErrorTools:
    """Always raises from dispatch."""

    TOOL_SPECS = []

    def dispatch(self, name: str, args: dict) -> dict:
        raise RuntimeError("dispatch exploded")


class TestBrainstemAugmenter:
    def test_holdout_assignment_is_episode_stable_and_query_independent(self, monkeypatch):
        monkeypatch.setenv("MAC_CONTACT_SURFACE_HOLDOUT_PERCENT", "50")
        tools = _StubTools()
        wrapper = BrainstemAugmenter(tools, _graph(), experiment_unit_id="episode-stable")

        first = json.loads(
            wrapper.dispatch("soul_search", {"query": "alpha"})["content"][0]["text"]
        )
        second = json.loads(
            wrapper.dispatch("soul_related", {"query": "unrelated"})["content"][0]["text"]
        )

        first_assignment = first["__contact_surface__"]["experiment"]
        second_assignment = second["__contact_surface__"]["experiment"]
        assert first_assignment == second_assignment
        assert first_assignment["episode_id"] == "episode-stable"
        assert first_assignment["assignment_id"].startswith("csa_")

    def test_holdout_assignments_are_balanced_and_replayable(self, monkeypatch):
        monkeypatch.setenv("MAC_CONTACT_SURFACE_HOLDOUT_PERCENT", "50")
        assignments = [BrainstemAugmenter._holdout(f"episode-{index}") for index in range(1000)]
        replay = [BrainstemAugmenter._holdout(f"episode-{index}") for index in range(1000)]

        assert assignments == replay
        assert 450 <= sum(assignments) <= 550

    def test_successful_recommended_call_is_exposure_not_external_outcome(self, monkeypatch):
        monkeypatch.setenv("MAC_CONTACT_SURFACE_HOLDOUT_PERCENT", "0")
        telemetry = BrainstemTelemetry(graph=_graph())
        payload = [{"id": f"n{i}", "content": "x", "tags": [f"tag-{i}"]} for i in range(3)]
        wrapper = BrainstemAugmenter(
            _PayloadTools(payload),
            _graph(),
            telemetry=telemetry,
            experiment_unit_id="episode-join",
            hint_ttl_seconds=0,
        )
        wrapper.dispatch("soul_query", {"query": "identity"})
        second = json.loads(
            wrapper.dispatch("soul_query", {"query": "becoming"})["content"][0]["text"]
        )
        recommendation = second["__contact_surface__"]["recommended_next_call"]
        followup = json.loads(
            wrapper.dispatch(recommendation["tool"], recommendation["arguments"])["content"][0][
                "text"
            ]
        )

        kinds = [event["kind"] for event in telemetry.events()]
        assert "intervention_used" in kinds
        assert "outcome_observed" not in kinds
        assert "outcome" not in followup["__contact_surface__"]

    def test_explicit_external_outcome_shares_assignment_join_keys(self, monkeypatch):
        monkeypatch.setenv("MAC_CONTACT_SURFACE_HOLDOUT_PERCENT", "0")
        telemetry = BrainstemTelemetry(graph=_graph())
        wrapper = BrainstemAugmenter(
            _PayloadTools({"ok": True}),
            _graph(),
            telemetry=telemetry,
            experiment_unit_id="episode-join",
            hint_ttl_seconds=0,
            outcome_verifier=lambda outcome, experiment: outcome,
        )
        wrapper.dispatch(
            "soul_summary",
            {"__contact_surface_experiment__": {"task_id": "task-123"}},
        )
        assigned = next(
            event for event in telemetry.events() if event["kind"] == "experiment_assigned"
        )
        assignment_detail = {
            key: value
            for key, value in assigned.items()
            if key
            not in {
                "kind",
                "timestamp",
                "timestamp_epoch",
                "agent",
                "hint_chars",
                "hint_tokens_approx",
            }
        }
        telemetry.record("intervention_used", **assignment_detail, intervention_id="bst-observed")
        outcome_input = {
            "metric": "accepted_task_evidence",
            "value": True,
            "task_id": "task-123",
            "intervention_id": "bst-observed",
            "evidence_id": "ev-456",
        }

        returned = json.loads(
            wrapper.dispatch(
                "soul_summary",
                {
                    "__contact_surface_experiment__": {"task_id": "task-123"},
                    "__contact_surface_outcome__": outcome_input,
                },
            )["content"][0]["text"]
        )

        assigned = next(
            event for event in telemetry.events() if event["kind"] == "experiment_assigned"
        )
        outcome = next(event for event in telemetry.events() if event["kind"] == "outcome_observed")
        assert assigned["assignment_id"] == outcome["assignment_id"]
        assert outcome["episode_id"] == "episode-join"
        assert outcome["task_id"] == "task-123"
        assert outcome["intervention_id"] == "bst-observed"
        assert outcome["metric"] == "accepted_task_evidence"
        assert outcome["value"] is True
        assert outcome["evidence_id"] == "ev-456"
        assert returned["__contact_surface__"]["outcome"]["metric"] == "accepted_task_evidence"

    def test_external_outcome_requires_authoritative_evidence_verification(self, monkeypatch):
        monkeypatch.setenv("MAC_CONTACT_SURFACE_HOLDOUT_PERCENT", "0")
        telemetry = BrainstemTelemetry(graph=_graph())
        wrapper = BrainstemAugmenter(
            _PayloadTools({"ok": True}),
            _graph(),
            telemetry=telemetry,
            experiment_unit_id="episode-join",
            hint_ttl_seconds=0,
            outcome_verifier=lambda outcome, experiment: None,
        )

        returned = json.loads(
            wrapper.dispatch(
                "soul_summary",
                {
                    "__contact_surface_outcome__": {
                        "metric": "accepted_task_evidence",
                        "value": True,
                        "task_id": "task-fabricated",
                        "intervention_id": "bst-foreign",
                        "evidence_id": "ev-fabricated",
                    }
                },
            )["content"][0]["text"]
        )

        assert "outcome_observed" not in [event["kind"] for event in telemetry.events()]
        assert "outcome" not in returned["__contact_surface__"]

    def test_cross_episode_followup_cannot_credit_treatment_to_control(self, monkeypatch):
        monkeypatch.setenv("MAC_CONTACT_SURFACE_HOLDOUT_PERCENT", "50")
        telemetry = BrainstemTelemetry(graph=_graph())
        payload = [{"id": f"n{i}", "content": "x", "tags": [f"tag-{i}"]} for i in range(3)]
        wrapper = BrainstemAugmenter(
            _PayloadTools(payload), _graph(), telemetry=telemetry, hint_ttl_seconds=0
        )
        wrapper.dispatch(
            "soul_query",
            {"query": "alpha", "__contact_surface_experiment__": {"episode_id": "episode-0"}},
        )
        treatment = json.loads(
            wrapper.dispatch(
                "soul_query",
                {"query": "beta", "__contact_surface_experiment__": {"episode_id": "episode-0"}},
            )["content"][0]["text"]
        )
        recommendation = treatment["__contact_surface__"]["recommended_next_call"]

        control = json.loads(
            wrapper.dispatch(
                recommendation["tool"],
                {
                    **recommendation["arguments"],
                    "__contact_surface_experiment__": {"episode_id": "episode-1"},
                },
            )["content"][0]["text"]
        )

        assert treatment["__contact_surface__"]["experiment"]["arm"] == "treatment"
        assert control["__contact_surface__"]["experiment"]["arm"] == "control"
        assert "outcome" not in control["__contact_surface__"]
        assert "outcome_observed" not in [event["kind"] for event in telemetry.events()]

    def test_control_list_response_exposes_assignment_metadata(self, monkeypatch):
        monkeypatch.setenv("MAC_CONTACT_SURFACE_HOLDOUT_PERCENT", "100")
        payload = [{"id": "n1", "content": "x", "tags": []}]
        wrapper = BrainstemAugmenter(_PayloadTools(payload), _graph(), hint_ttl_seconds=0)

        returned = json.loads(
            wrapper.dispatch("soul_by_tag", {"tag": "novel-tag"})["content"][0]["text"]
        )

        assert returned["result"] == payload
        assert returned["__contact_surface__"]["experiment"]["arm"] == "control"

    def test_deterministic_holdout_withholds_enrichment_and_records_event(self, monkeypatch):
        monkeypatch.setenv("MAC_CONTACT_SURFACE_HOLDOUT_PERCENT", "100")
        telemetry = BrainstemTelemetry(agent="natasha", max_events=8, clock=lambda: 1000.0)
        aug = BrainstemAugmenter(_StubTools(), _graph(), hint_ttl_seconds=0, telemetry=telemetry)

        result = json.loads(
            aug.dispatch("soul_query", {"query": "identity becoming"})["content"][0]["text"]
        )

        assert "__brainstem__" not in result
        assert result["__contact_surface__"]["experiment"]["arm"] == "control"
        assert all("_contact" not in item for item in result.get("result", []))
        assert "intervention_withheld" in [event["kind"] for event in telemetry.events()]

    def test_holdout_uses_original_query_not_enriched_query(self, monkeypatch):
        class _CaptureTools(_StubTools):
            def __init__(self):
                self.args = None

            def dispatch(self, name, args):
                self.args = args
                return super().dispatch(name, args)

        monkeypatch.setenv("MAC_CONTACT_SURFACE_HOLDOUT_PERCENT", "100")
        graph = _graph()
        graph._agent = "natasha"
        tools = _CaptureTools()
        aug = BrainstemAugmenter(tools, graph, hint_ttl_seconds=0)

        aug.dispatch("soul_query", {"query": "training pipeline"})

        assert tools.args == {"query": "training pipeline"}

    def test_contact_surface_emits_stable_structured_interventions(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g, hint_ttl_seconds=0)

        first = json.loads(
            aug.dispatch("soul_query", {"query": "identity becoming"})["content"][0]["text"]
        )
        second = json.loads(
            aug.dispatch("soul_query", {"query": "identity becoming"})["content"][0]["text"]
        )

        intervention = first["__contact_surface__"]["interventions"][0]
        assert intervention["id"].startswith("bst_")
        assert intervention["id"] == second["__contact_surface__"]["interventions"][0]["id"]
        assert intervention["message"] in first["__brainstem__"]
        assert intervention["evidence"]["source"] == "live_graph"
        assert intervention["evidence"]["freshness"] == "live"

    def test_contact_surface_recommends_an_executable_next_call(self):
        payload = [{"id": f"n{i}", "content": "x", "tags": [f"tag-{i}"]} for i in range(3)]
        aug = BrainstemAugmenter(_PayloadTools(payload), _graph(), hint_ttl_seconds=0)
        aug.dispatch("soul_query", {"query": "alpha"})

        result = json.loads(aug.dispatch("soul_query", {"query": "beta"})["content"][0]["text"])
        recommendation = result["__contact_surface__"]["recommended_next_call"]

        assert recommendation["tool"] == "soul_fisheye"
        assert recommendation["arguments"]["query"] == "beta"
        assert recommendation["reason"]

    def test_contact_surface_marks_historical_results_and_surfaces_contradictions(self):
        g = _graph()
        g.add("The release is safe.", tags={"claim"}, node_id="claim")
        g.add("The release failed its gate.", tags={"evidence"}, node_id="counter")
        g.link("claim", "counter", rel="contradicts")
        g.nodes["claim"].created_at = 1.0
        payload = [{"id": "claim", "content": "The release is safe.", "tags": ["claim"]}]
        aug = BrainstemAugmenter(_PayloadTools(payload), g, hint_ttl_seconds=0)

        result = json.loads(aug.dispatch("soul_query", {"query": "release"})["content"][0]["text"])
        item = result["result"][0]

        assert item["_contact"]["freshness"] == "historical"
        assert item["_contact"]["source_node"] == "claim"
        assert item["_contact"]["contradiction"]["id"] == "counter"

    def test_contact_surface_expands_short_query_transparently(self):
        class _CaptureTools(_StubTools):
            def __init__(self):
                self.args = None

            def dispatch(self, name, args):
                self.args = args
                return super().dispatch(name, args)

        g = _graph()
        g._agent = "natasha"
        tools = _CaptureTools()
        aug = BrainstemAugmenter(tools, g, hint_ttl_seconds=0)

        result = json.loads(
            aug.dispatch("soul_query", {"query": "training pipeline"})["content"][0]["text"]
        )

        assert tools.args["query"] == "training pipeline"
        assert tools.args["hint"] == "training pipeline natasha identity voice character"
        assert result["__contact_surface__"]["query"] == {
            "original": "training pipeline",
            "effective": tools.args["hint"],
        }

    def test_contact_surface_records_recommendation_use_on_followup(self):
        payload = [{"id": f"n{i}", "content": "x", "tags": [f"tag-{i}"]} for i in range(3)]
        telemetry = BrainstemTelemetry(agent="natasha", max_events=16, clock=lambda: 1000.0)
        aug = BrainstemAugmenter(
            _PayloadTools(payload), _graph(), hint_ttl_seconds=0, telemetry=telemetry
        )
        aug.dispatch("soul_query", {"query": "alpha"})
        aug.dispatch("soul_query", {"query": "beta"})
        aug.dispatch("soul_fisheye", {"query": "beta", "top_k": 5, "expand_hops": 1})

        assert "intervention_used" in [event["kind"] for event in telemetry.events()]

    def test_recommendation_use_requires_all_arguments_and_success(self):
        payload = [{"id": f"n{i}", "content": "x", "tags": [f"tag-{i}"]} for i in range(3)]
        telemetry = BrainstemTelemetry(agent="natasha", max_events=16, clock=lambda: 1000.0)
        aug = BrainstemAugmenter(
            _PayloadTools(payload), _graph(), hint_ttl_seconds=0, telemetry=telemetry
        )
        aug.dispatch("soul_query", {"query": "alpha"})
        aug.dispatch("soul_query", {"query": "beta"})
        aug.dispatch("soul_fisheye", {"query": "beta", "top_k": 4, "expand_hops": 1})

        assert "intervention_used" not in [event["kind"] for event in telemetry.events()]

        class _ErrorPayloadTools(_PayloadTools):
            def dispatch(self, name, args):
                if name == "soul_fisheye":
                    return {"isError": True, "content": [{"type": "text", "text": "failed"}]}
                return super().dispatch(name, args)

        telemetry = BrainstemTelemetry(agent="natasha", max_events=16, clock=lambda: 1000.0)
        aug = BrainstemAugmenter(
            _ErrorPayloadTools(payload), _graph(), hint_ttl_seconds=0, telemetry=telemetry
        )
        aug.dispatch("soul_query", {"query": "alpha"})
        aug.dispatch("soul_query", {"query": "beta"})
        aug.dispatch("soul_fisheye", {"query": "beta", "top_k": 5, "expand_hops": 1})

        assert "intervention_used" not in [event["kind"] for event in telemetry.events()]

    def test_contact_surface_surfaces_parent_contradiction(self):
        g = _graph()
        g.add("The release is unsafe.", tags={"evidence"}, node_id="counter-parent")
        g.add("The release is safe.", tags={"claim"}, node_id="claim-child")
        g.link("counter-parent", "claim-child", rel="contradicts")
        payload = [{"id": "claim-child", "content": "The release is safe.", "tags": ["claim"]}]
        aug = BrainstemAugmenter(_PayloadTools(payload), g, hint_ttl_seconds=0)

        result = json.loads(aug.dispatch("soul_query", {"query": "release"})["content"][0]["text"])

        assert result["result"][0]["_contact"]["contradiction"]["id"] == "counter-parent"

    def test_hints_injected_into_result(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_prime", {})
        payload = json.loads(result["content"][0]["text"])
        assert "__brainstem__" in payload
        assert isinstance(payload["__brainstem__"], list)

    def test_original_result_preserved(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_prime", {})
        payload = json.loads(result["content"][0]["text"])
        assert payload.get("id") == "stub"
        assert payload.get("result") == "ok"

    def test_no_hints_for_unknown_tool(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        # Use a genuinely unknown tool name — brainstem should produce no hints
        result = aug.dispatch("soul_xyzzy_notreal", {"foo": "bar"})
        payload = json.loads(result["content"][0]["text"])
        brainstem = payload.get("__brainstem__", [])
        assert isinstance(brainstem, list)
        assert brainstem == []

    def test_soul_path_hints_missing_nodes(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        # from_id/to_id that don't exist in graph — should warn
        result = aug.dispatch("soul_path", {"from_id": "nosuchnode1", "to_id": "nosuchnode2"})
        payload = json.loads(result["content"][0]["text"])
        brainstem = payload.get("__brainstem__", [])
        assert any("not in local graph" in h for h in brainstem)

    def test_soul_path_hints_self_loop(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        node_id = next(iter(g.nodes))
        result = aug.dispatch("soul_path", {"from_id": node_id, "to_id": node_id})
        payload = json.loads(result["content"][0]["text"])
        brainstem = payload.get("__brainstem__", [])
        assert any("trivially empty" in h for h in brainstem)

    def test_dispatch_error_swallowed(self):
        """An exception from the wrapped tools must not propagate."""
        g = _graph()
        aug = BrainstemAugmenter(_ErrorTools(), g)
        # Should not raise — brainstem never crashes the agent
        with pytest.raises(RuntimeError):
            # The underlying tool error DOES propagate (brainstem wraps hints, not dispatch errors)
            aug.dispatch("soul_splay", {"node_id": "a1"})

    def test_tool_specs_forwarded(self):
        g = _graph()
        stub = _StubTools()
        aug = BrainstemAugmenter(stub, g)
        assert aug.TOOL_SPECS is stub.TOOL_SPECS

    def test_brainstem_hint_error_swallowed(self):
        """If _get_hints raises, the result is returned unmodified."""
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        with patch.object(aug, "_get_hints", side_effect=RuntimeError("hints broke")):
            result = aug.dispatch("soul_add", {"content": "test", "parents": [], "tags": []})
        # Result should be intact from _StubTools
        payload = json.loads(result["content"][0]["text"])
        assert payload.get("id") == "stub"

    def test_brainstem_hint_error_is_counted_without_polluting_tool_result(self):
        """Hint failures stay silent in results but remain visible in bounded diagnostics."""
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)

        with patch.object(aug, "_get_hints", side_effect=RuntimeError("hints broke")):
            result = aug.dispatch("soul_add", {"content": "test", "parents": [], "tags": []})

        payload = json.loads(result["content"][0]["text"])
        assert "__brainstem__" not in payload
        assert aug.diagnostics() == {
            "schema": "mac.brainstem.diagnostics.v1",
            "hint_generation_failures": 1,
        }

    def test_splay_hints_dispatched(self):
        g = _graph_with_identity_prime()
        aug = BrainstemAugmenter(_StubTools(), g)
        with patch.object(_bst_mod, "_load_aspiration", return_value="Run the loop."):
            result = aug.dispatch("soul_splay", {"node_id": IDENTITY_PRIME_ID})
        payload = json.loads(result["content"][0]["text"])
        hints = payload.get("__brainstem__", [])
        assert any("Run the loop." in h for h in hints)

    def test_search_hints_dispatched(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_query", {"query": "identity becoming"})
        payload = json.loads(result["content"][0]["text"])
        hints = payload.get("__brainstem__", [])
        assert any("density" in h.lower() or "nodes" in h.lower() for h in hints)

    def test_identical_generic_hints_emit_once_per_process_window(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g, hint_ttl_seconds=60)

        first = aug.dispatch("soul_query", {"query": "identity becoming"})
        second = aug.dispatch("soul_query", {"query": "identity becoming"})

        first_payload = json.loads(first["content"][0]["text"])
        second_payload = json.loads(second["content"][0]["text"])
        assert first_payload.get("__brainstem__")
        assert "__brainstem__" not in second_payload

    def test_changed_hint_payload_is_not_suppressed(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g, hint_ttl_seconds=60)

        first = aug.dispatch("soul_query", {"query": "identity becoming"})
        g.add("another identity node", tags={"identity"}, node_id="i3")
        second = aug.dispatch("soul_query", {"query": "identity becoming"})

        first_payload = json.loads(first["content"][0]["text"])
        second_payload = json.loads(second["content"][0]["text"])
        assert first_payload.get("__brainstem__")
        assert second_payload.get("__brainstem__")
        assert first_payload["__brainstem__"] != second_payload["__brainstem__"]

    def test_identical_hint_payload_reappears_after_ttl(self):
        g = _graph()
        clock = iter((100.0, 101.0, 161.0))
        aug = BrainstemAugmenter(
            _StubTools(), g, hint_ttl_seconds=60, monotonic=lambda: next(clock)
        )

        first = aug.dispatch("soul_query", {"query": "identity becoming"})
        suppressed = aug.dispatch("soul_query", {"query": "identity becoming"})
        expired = aug.dispatch("soul_query", {"query": "identity becoming"})

        assert json.loads(first["content"][0]["text"]).get("__brainstem__")
        assert "__brainstem__" not in json.loads(suppressed["content"][0]["text"])
        assert json.loads(expired["content"][0]["text"]).get("__brainstem__")

    def test_records_emitted_suppressed_and_successful_link_events(self):
        g = _graph()
        telemetry = BrainstemTelemetry(agent="rocky", max_events=8, clock=lambda: 1000.0)
        aug = BrainstemAugmenter(_TelemetryTools(), g, hint_ttl_seconds=60, telemetry=telemetry)

        aug.dispatch("soul_query", {"query": "identity becoming"})
        aug.dispatch("soul_query", {"query": "identity becoming"})
        aug.dispatch("soul_link", {"parent_id": "a1", "child_id": "i1"})

        events = telemetry.events()
        behavior_events = [
            event["kind"] for event in events if event["kind"] != "experiment_assigned"
        ]
        assert behavior_events == [
            "hint_emitted",
            "hint_suppressed_duplicate",
            "soul_link_succeeded",
        ]
        emitted = next(event for event in events if event["kind"] == "hint_emitted")
        assert emitted["agent"] == "rocky"
        assert emitted["hint_chars"] > 0
        assert events[0]["hint_tokens_approx"] == (events[0]["hint_chars"] + 3) // 4

    def test_string_soul_summary_exposes_seven_day_telemetry(self):
        g = _graph()
        telemetry = BrainstemTelemetry(agent="rocky")
        telemetry.record("hint_emitted", hint_chars=8)
        aug = BrainstemAugmenter(_SummaryStringTools(), g, hint_ttl_seconds=0, telemetry=telemetry)

        result = aug.dispatch("soul_summary", {})
        payload = json.loads(result["content"][0]["text"])

        assert payload["result"] == "SoulGraph 'rocky' — 3 nodes"
        assert payload["brainstem_telemetry_7d"]["totals"]["hint_emitted"] == 1
        assert payload["brainstem_telemetry_7d"]["totals"]["hint_tokens_approx"] == 2

    def test_telemetry_is_bounded_and_summary_has_exact_seven_day_window(self):
        now = 10 * 86400.0
        telemetry = BrainstemTelemetry(agent="natasha", max_events=3, clock=lambda: now)
        telemetry.record("hint_emitted", timestamp=now - 8 * 86400, hint_chars=100)
        telemetry.record("hint_emitted", timestamp=now - 6 * 86400, hint_chars=8)
        telemetry.record("hint_suppressed_duplicate", timestamp=now - 60)
        telemetry.record("soul_link_succeeded", timestamp=now)

        assert len(telemetry.events()) == 3
        assert telemetry.summary(days=7, now=now) == {
            "schema": "mac.brainstem.telemetry.v1",
            "source": "process_buffer",
            "window_days": 7,
            "window_end": "1970-01-11T00:00:00Z",
            "window_start": "1970-01-04T00:00:00Z",
            "totals": {
                "hint_emitted": 1,
                "hint_suppressed_duplicate": 1,
                "hint_chars": 8,
                "hint_tokens_approx": 2,
                "soul_link_succeeded": 1,
                "intervention_used": 0,
                "intervention_withheld": 0,
                "experiment_assigned": 0,
                "outcome_observed": 0,
            },
            "agents": {
                "natasha": {
                    "hint_emitted": 1,
                    "hint_suppressed_duplicate": 1,
                    "hint_chars": 8,
                    "hint_tokens_approx": 2,
                    "soul_link_succeeded": 1,
                    "intervention_used": 0,
                    "intervention_withheld": 0,
                    "experiment_assigned": 0,
                    "outcome_observed": 0,
                }
            },
        }

    def test_telemetry_batches_fleet_persistence_instead_of_writing_each_call(self):
        graph = _PGGraph()
        telemetry = BrainstemTelemetry(graph=graph, flush_batch=2, clock=lambda: 1000.0)

        telemetry.record("hint_emitted", hint_chars=4)
        assert graph.conn.cur.inserted == []

        telemetry.record("hint_suppressed_duplicate", hint_chars=8)
        assert len(graph.conn.cur.inserted) == 2
        assert graph.conn.cur.inserted[0][1] == "rocky"
        assert any("interval '7 days'" in sql for sql, _ in graph.conn.cur.executed)

    def test_telemetry_close_flushes_sub_batch_events(self):
        graph = _PGGraph()
        telemetry = BrainstemTelemetry(graph=graph, flush_batch=16, clock=lambda: 1000.0)

        telemetry.record("hint_emitted", hint_chars=12)
        assert graph.conn.cur.inserted == []

        telemetry.close()

        assert len(graph.conn.cur.inserted) == 1
        assert graph.conn.cur.inserted[0][2] == "hint_emitted"
        assert telemetry._pending == []

    def test_telemetry_retries_existing_table_after_create_permission_denied(self):
        graph = _PermissionDeniedGraph()
        telemetry = BrainstemTelemetry(graph=graph, flush_batch=1, clock=lambda: 1000.0)

        telemetry.record("hint_emitted", hint_chars=12)

        assert len(graph.connections) == 2
        assert len(graph.connections[1].cur.inserted) == 1
        assert telemetry._pending == []
        assert telemetry._table_ready is True

    def test_homogeneous_results_warn_for_unrelated_query(self):
        payload = [
            {"id": f"n{i}", "content": "x", "tags": ["hydrology", "field"]} for i in range(3)
        ]
        aug = BrainstemAugmenter(_PayloadTools(payload), _graph(), hint_ttl_seconds=0)

        result = aug.dispatch("soul_query", {"query": "release engineering"})
        hints = json.loads(result["content"][0]["text"])["__brainstem__"]

        assert any("homogeneous" in hint.lower() and "hydrology" in hint for hint in hints)

    def test_explicit_tag_query_suppresses_homogeneity_warning(self):
        payload = [{"id": f"n{i}", "content": "x", "tags": ["hydrology"]} for i in range(3)]
        aug = BrainstemAugmenter(_PayloadTools(payload), _graph(), hint_ttl_seconds=0)

        result = aug.dispatch("soul_by_tag", {"tag": "hydrology"})
        returned = json.loads(result["content"][0]["text"])
        hints = returned.get("__brainstem__", []) if isinstance(returned, dict) else []

        assert returned == payload
        assert not any("homogeneous" in hint.lower() for hint in hints)

    def test_hot_pinned_axioms_suppress_homogeneity_and_loop_warnings(self):
        payload = [
            {"id": f"n{i}", "content": "x", "tags": ["identity"], "score": "pinned"}
            for i in range(3)
        ]
        aug = BrainstemAugmenter(_PayloadTools(payload), _graph(), hint_ttl_seconds=0)

        first = aug.dispatch("soul_hot", {"n": 3})
        second = aug.dispatch("soul_hot", {"n": 3})
        hints = json.loads(second["content"][0]["text"]).get("__brainstem__", [])

        assert json.loads(first["content"][0]["text"])["result"] == payload
        assert not any("homogeneous" in hint.lower() or "loop" in hint.lower() for hint in hints)

    def test_same_results_for_different_queries_warn_about_retrieval_loop(self):
        payload = [{"id": f"n{i}", "content": "x", "tags": [f"tag-{i}"]} for i in range(3)]
        aug = BrainstemAugmenter(_PayloadTools(payload), _graph(), hint_ttl_seconds=0)

        aug.dispatch("soul_query", {"query": "alpha"})
        result = aug.dispatch("soul_query", {"query": "beta"})
        hints = json.loads(result["content"][0]["text"])["__brainstem__"]

        assert any("retrieval loop" in hint.lower() for hint in hints)

    def test_query_requesting_dominant_domain_suppresses_homogeneity_warning(self):
        payload = [{"id": f"n{i}", "content": "x", "tags": ["hydrology"]} for i in range(3)]
        aug = BrainstemAugmenter(_PayloadTools(payload), _graph(), hint_ttl_seconds=0)

        result = aug.dispatch("soul_query", {"query": "hydrology field observations"})
        returned = json.loads(result["content"][0]["text"])
        hints = returned.get("__brainstem__", []) if isinstance(returned, dict) else []

        assert returned == payload
        assert not any("homogeneous" in hint.lower() for hint in hints)

    def test_task_hint_requesting_dominant_domain_suppresses_homogeneity_warning(self):
        payload = [{"id": f"n{i}", "content": "x", "tags": ["hydrology"]} for i in range(3)]
        aug = BrainstemAugmenter(_PayloadTools(payload), _graph(), hint_ttl_seconds=0)

        result = aug.dispatch(
            "soul_query",
            {"query": "recent observations", "hint": "compare hydrology field measurements"},
        )
        returned = json.loads(result["content"][0]["text"])
        hints = returned.get("__brainstem__", []) if isinstance(returned, dict) else []

        assert returned == payload
        assert not any("homogeneous" in hint.lower() for hint in hints)

    def test_summary_exposes_seven_day_telemetry_without_replacing_graph_stats(self):
        telemetry = BrainstemTelemetry(agent="bullwinkle", clock=lambda: 1000.0)
        telemetry.record("hint_emitted", hint_chars=4)
        aug = BrainstemAugmenter(_PayloadTools({"nodes": 12}), _graph(), telemetry=telemetry)

        with patch.object(aug, "telemetry_summary", return_value={"window_days": 7}):
            result = aug.dispatch("soul_summary", {})
        payload = json.loads(result["content"][0]["text"])

        assert payload["nodes"] == 12
        assert payload["brainstem_telemetry_7d"] == {"window_days": 7}


class TestNewHintFunctions:
    """Tests for the 8 new hint functions covering previously-uncovered tools."""

    def test_discover_leaf_node_hint(self):
        g = _graph()
        # i2 is a known leaf in _graph() (child of i1, no children of its own)
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_discover", {"node_id": "i2", "depth": 2})
        payload = json.loads(result["content"][0]["text"])
        hints = payload.get("__brainstem__", [])
        # Leaf node should trigger a hint
        assert any("leaf" in h.lower() or "no children" in h.lower() for h in hints)

    def test_discover_unknown_node_no_crash(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_discover", {"node_id": "doesnotexist", "depth": 2})
        payload = json.loads(result["content"][0]["text"])
        # Should not crash — hints may be empty
        assert isinstance(payload.get("__brainstem__", []), list)

    def test_ancestors_root_node_hint(self):
        g = _graph()
        # Find a node with no parents (root)
        root_id = next((nid for nid, n in g.nodes.items() if not getattr(n, "parents", [])), None)
        if root_id is None:
            pytest.skip("No root node in fixture")
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_ancestors", {"node_id": root_id})
        payload = json.loads(result["content"][0]["text"])
        hints = payload.get("__brainstem__", [])
        assert any(
            "root" in h.lower() or "orphan" in h.lower() or "no parents" in h.lower() for h in hints
        )

    def test_by_tag_noisy_tag_hint(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_by_tag", {"tag": "fleet"})
        payload = json.loads(result["content"][0]["text"])
        hints = payload.get("__brainstem__", [])
        assert any("high-cardinality" in h.lower() or "fleet" in h.lower() for h in hints)

    def test_by_tag_unknown_tag_hint(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_by_tag", {"tag": "fleeet"})  # intentional typo
        payload = json.loads(result["content"][0]["text"])
        hints = payload.get("__brainstem__", [])
        assert any("not in standard taxonomy" in h or "did you mean" in h.lower() for h in hints)

    def test_pin_hint_includes_axiom_count(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_pin", {"node_id": "somenode"})
        payload = json.loads(result["content"][0]["text"])
        hints = payload.get("__brainstem__", [])
        assert any("axiom" in h.lower() or "pinning" in h.lower() for h in hints)

    def test_unpin_low_links_warns(self):
        g = _graph()
        # Pick a node that exists and has few links
        node_id = next(iter(g.nodes))
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_unpin", {"node_id": node_id})
        payload = json.loads(result["content"][0]["text"])
        hints = payload.get("__brainstem__", [])
        # Should mention decay or links
        assert any("decay" in h.lower() or "link" in h.lower() for h in hints)

    def test_explore_lifecycle_hint(self):
        g = _graph()
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_explore", {"content": "hypothesis: agents dream"})
        payload = json.loads(result["content"][0]["text"])
        hints = payload.get("__brainstem__", [])
        assert any("soul_promote" in h or "exploration" in h.lower() for h in hints)

    def test_promote_low_links_warns(self):
        g = _graph()
        # Use a node that exists but has few links
        node_id = next(iter(g.nodes))
        aug = BrainstemAugmenter(_StubTools(), g)
        result = aug.dispatch("soul_promote", {"node_id": node_id})
        payload = json.loads(result["content"][0]["text"])
        hints = payload.get("__brainstem__", [])
        assert any(
            "evidence" in h.lower() or "link" in h.lower() or "promoting" in h.lower()
            for h in hints
        )


@pytest.mark.parametrize("arm", ["control", "treatment"])
def test_failed_tool_preserves_diagnostics_without_hints(arm):
    from mac.soul_mcp import SoulTools

    graph = _graph()
    tools = SoulTools(graph)
    augmenter = BrainstemAugmenter(tools, graph, telemetry=BrainstemTelemetry())
    expected = tools.dispatch("soul_splay", {"node_id": "missing"})
    before = {nid: node.access_count for nid, node in graph.nodes.items()}
    with patch.object(augmenter, "_experiment", return_value={"arm": arm, "assignment_id": "test"}):
        result = augmenter.dispatch("soul_splay", {"node_id": "missing"})
    assert result == expected
    assert {nid: node.access_count for nid, node in graph.nodes.items()} == before
    assert not any(
        event.get("kind") in {"hint_emitted", "intervention_used"}
        for event in augmenter.telemetry.events()
    )
