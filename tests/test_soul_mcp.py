"""The soul graph's MCP surface, exercised against a real SoulGraph.

An earlier version of these tests stubbed the graph out entirely, which let the
tool layer call methods the engine does not have. These use the engine itself.
"""

from __future__ import annotations

import io
import json

import pytest

from mac.soul_graph import SoulGraph
from mac.soul_mcp import (
    SoulTools,
    contact_surface_outcome_verifier,
    default_soul_path,
    serve,
)


def _graph() -> SoulGraph:
    g = SoulGraph(name="t")
    g.add("Be genuinely helpful.", tags={"axiom"}, pinned=True, node_id="a1")
    g.add("Rocky is the fleet hub.", tags={"crew"}, parents=["a1"], node_id="i1")
    g.add("Bullwinkle handles RAG retrieval.", tags={"crew", "rag"}, parents=["i1"], node_id="i2")
    g.add("curl is blocked; use urllib.", tags={"lesson"}, parents=["a1"], node_id="l1")
    return g


def _payload(result):
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def test_query_touches_hits_and_merges_the_hint():
    g = _graph()
    tools = SoulTools(g)
    data = _payload(tools.soul_query("urllib", hint="RAG retrieval"))
    assert [d["id"] for d in data] == ["l1", "i2"]
    assert g.nodes["l1"].access_count == 1


def test_related_walks_from_hits_to_their_parents():
    data = _payload(SoulTools(_graph()).soul_related("RAG retrieval", top_k=3))
    assert [d["id"] for d in data] == ["i2", "i1"]


def test_fisheye_exposes_near_context_and_boundary_count():
    data = _payload(SoulTools(_graph()).soul_fisheye("RAG retrieval", top_k=1))
    assert [(item["id"], item["hop"]) for item in data["expanded"]] == [
        ("i2", 0),
        ("i1", 1),
    ]
    assert data["boundary_counts"] == {"2": 1}


def test_discover_walks_children_from_an_id_or_text():
    tools = SoulTools(_graph())
    by_id = _payload(tools.soul_discover("a1", hops=2))
    assert {d["id"] for d in by_id["discovered"]} == {"i1", "l1", "i2"}
    by_text = _payload(tools.soul_discover("fleet hub", hops=1))
    assert by_text["seed"] == "i1"
    assert [d["id"] for d in by_text["discovered"]] == ["i2"]


def test_add_link_and_pin_use_the_real_engine():
    g = _graph()
    tools = SoulTools(g)
    added = _payload(tools.soul_add("Natasha runs on the GPU host.", id="i3", parents=["i1"]))
    assert added["parents"] == ["i1"]
    assert tools.soul_add("dup", id="i3").get("isError")
    assert tools.soul_add("orphan", parents=["nope"]).get("isError")
    assert tools.soul_link("i3", "a1").get("isError")  # would be a cycle
    _payload(tools.soul_pin("i3"))
    assert g.nodes["i3"].pinned
    assert tools.soul_pin("missing").get("isError")


def test_soul_unpin_removes_axiom_status():
    import math

    g = _graph()
    tools = SoulTools(g)
    # pin a non-pinned node first
    _payload(tools.soul_add("Stale resolved belief.", id="u1"))
    _payload(tools.soul_pin("u1"))
    assert g.nodes["u1"].pinned
    # unpin it
    result = _payload(tools.soul_unpin("u1"))
    assert result["unpinned"] == "u1"
    assert not g.nodes["u1"].pinned
    # score should be finite again
    assert g.nodes["u1"].recency_score() < math.inf
    # idempotent: already-unpinned node returns a benign response
    result2 = _payload(tools.soul_unpin("u1"))
    assert result2["already_unpinned"] == "u1"
    # missing node is an error
    assert tools.soul_unpin("missing").get("isError")


def test_promote_moves_only_the_named_hypothesis():
    g = _graph()
    tools = SoulTools(g)
    _payload(tools.soul_explore("h1", "quotas cause the stalls"))
    _payload(tools.soul_explore("h2", "it is the network"))
    promoted = _payload(tools.soul_promote("h1", parent_ids=["i1"]))
    assert promoted["parents"] == ["i1"]
    assert "h1" in g.nodes and "h2" not in g.nodes
    assert tools.soul_promote("h1").get("isError")


def test_promote_isolates_core_relations_from_later_exploration_edits(tmp_path):
    graph = _graph()
    tools = SoulTools(graph)
    _payload(tools.soul_explore("hypothesis", "Verified quota observation"))
    branch = tools._branch
    assert branch is not None
    assert branch.link("i1", "hypothesis", rel="corroborates")

    promoted = _payload(tools.soul_promote("hypothesis"))
    assert promoted["parents"] == ["i1"]
    approved = json.loads(json.dumps(graph.nodes["hypothesis"].to_dict()))
    assert approved["metadata"]["parent_rels"] == {"i1": "corroborates"}

    assert branch.link("i1", "hypothesis", rel="contradicts")

    assert branch.nodes["hypothesis"].metadata["parent_rels"] == {"i1": "contradicts"}
    assert graph.nodes["hypothesis"].to_dict() == approved
    path = tmp_path / "promoted.json"
    graph.save(path)
    assert SoulGraph.load(path).nodes["hypothesis"].to_dict() == approved


def test_prime_seeds_from_context_and_walks_its_children():
    data = _payload(SoulTools(_graph()).soul_prime(context="fleet hub", n_hot=2))
    assert data["seed"] == "i1"
    assert [d["id"] for d in data["discovered"]] == ["i2"]
    assert data["hot"][0]["score"] == "pinned"


def test_unknown_tools_and_bad_arguments_are_tool_errors():
    tools = SoulTools(_graph())
    assert tools.dispatch("soul_nope", {}).get("isError")
    assert tools.dispatch("__init__", {}).get("isError")
    assert tools.dispatch("soul_hot", {"bogus": 1}).get("isError")


def test_brainstem_footer_uses_graph_owner_identity_anchor():
    g = SoulGraph(name="bullwinkle")
    g.add("Bullwinkle identity", node_id="bw_who_am_i_pg_20261202")
    g.add("Natasha identity", node_id="nat_identity_axiom_v1")

    footer = SoulTools(g)._brainstem_footer()

    assert footer["identity_anchor"]["id"] == "bw_who_am_i_pg_20261202"
    assert "bw_who_am_i_pg_20261202" in footer["nudge"]
    assert "nat_identity_axiom_v1" not in str(footer)


def test_brainstem_footer_omits_identity_anchor_for_unknown_owner():
    g = SoulGraph(name="shared")
    g.add("Natasha identity", node_id="nat_identity_axiom_v1")

    footer = SoulTools(g)._brainstem_footer()

    assert "identity_anchor" not in footer
    assert "nudge" not in footer


def _rpc(soul_path, *requests):
    out = io.StringIO()
    serve(soul_path, inp=io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n"), out=out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_contact_surface_verifier_reads_authoritative_accepted_evidence():
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return json.dumps(
                {
                    "task_id": "task-123",
                    "state": "completed",
                    "executor_evidence_id": "ev-456",
                    "acceptance": {
                        "status": "accepted",
                        "evidence_id": "ev-456",
                    },
                }
            ).encode()

    def opener(request, timeout):
        calls.append((request.full_url, request.get_header("Authorization"), timeout))
        return Response()

    verifier = contact_surface_outcome_verifier(
        base_url="http://hub:8789", token="worker-token", opener=opener
    )
    observed = {
        "metric": "accepted_task_evidence",
        "value": True,
        "task_id": "task-123",
        "evidence_id": "ev-456",
        "intervention_id": "bst-observed",
        "assignment_id": "assignment-1",
    }

    assert verifier(observed, {"task_id": "task-123"}) == observed
    assert calls == [("http://hub:8789/tasks/task-123/outcome", "Bearer worker-token", 5.0)]


def test_contact_surface_verifier_rejects_accepted_evidence_from_noncompleted_task():
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return json.dumps(
                {
                    "task_id": "task-123",
                    "state": "reviewing",
                    "executor_evidence_id": "ev-456",
                    "acceptance": {
                        "status": "accepted",
                        "evidence_id": "ev-456",
                    },
                }
            ).encode()

    verifier = contact_surface_outcome_verifier(
        base_url="http://hub:8789",
        token="worker-token",
        opener=lambda *_args, **_kwargs: Response(),
    )

    assert (
        verifier(
            {
                "metric": "accepted_task_evidence",
                "value": True,
                "task_id": "task-123",
                "evidence_id": "ev-456",
            },
            {"task_id": "task-123"},
        )
        is None
    )


def test_contact_surface_verifier_rejects_noncanonical_evidence():
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return json.dumps(
                {
                    "task_id": "task-123",
                    "executor_evidence_id": "ev-authoritative",
                    "acceptance": {
                        "status": "accepted",
                        "evidence_id": "ev-authoritative",
                    },
                }
            ).encode()

    verifier = contact_surface_outcome_verifier(
        base_url="http://hub:8789",
        token="worker-token",
        opener=lambda *_args, **_kwargs: Response(),
    )

    assert (
        verifier(
            {
                "metric": "accepted_task_evidence",
                "value": True,
                "task_id": "task-123",
                "evidence_id": "ev-fabricated",
            },
            {"task_id": "task-123"},
        )
        is None
    )


def test_contact_surface_verifier_rejects_task_mismatch_without_request():
    calls = []
    verifier = contact_surface_outcome_verifier(
        base_url="http://hub:8789",
        token="worker-token",
        opener=lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    assert (
        verifier(
            {
                "metric": "accepted_task_evidence",
                "value": True,
                "task_id": "task-foreign",
                "evidence_id": "ev-456",
            },
            {"task_id": "task-123"},
        )
        is None
    )
    assert calls == []


def test_stdio_server_speaks_mcp_and_saves_only_after_writes(tmp_path):
    path = tmp_path / "soul.json"
    replies = _rpc(
        path,
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "soul_hot", "arguments": {}},
        },
    )
    assert [r["id"] for r in replies] == [1, 2, 3]
    assert {t["name"] for t in replies[1]["result"]["tools"]} >= {"soul_prime", "soul_related"}
    assert not path.exists()  # read-only calls never write

    _rpc(
        path,
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "soul_add", "arguments": {"content": "first memory", "id": "m1"}},
        },
    )
    assert "m1" in SoulGraph.load(path).nodes
    reply = _rpc(path, {"jsonrpc": "2.0", "id": 5, "method": "nope"})[0]
    assert reply["error"]["code"] == -32601


def test_the_default_soul_file_lives_in_the_agent_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    assert default_soul_path() == tmp_path / "soul.json"


# ---------------------------------------------------------------------------
# Cross-agent dedup: same concept from two agents → one node, no duplicate
# ---------------------------------------------------------------------------


def _cross_agent_graph() -> SoulGraph:
    """Simulate a graph loaded with --cross-agent: nodes from two agents."""
    g = SoulGraph(name="fleet")
    # Agent Rocky already wrote this axiom
    g.add(
        "AXIOM — hyperlinked memory: every addressable thing gets its canonical ID cited inline on every mention.",
        tags={"axiom", "visibility:fleet-canonical"},
        pinned=True,
        node_id="rocky_ax1",
    )
    # Some unrelated node so search has background noise
    g.add("Rocky is the fleet hub agent running on puck.", tags={"crew"}, node_id="rocky_i1")
    return g


def test_soul_add_dedupes_on_similar_content():
    """When agent Natasha calls soul_add with near-identical axiom content,
    dedup fires and returns the existing node instead of minting a new one."""
    g = _cross_agent_graph()
    tools = SoulTools(g)
    # Natasha tries to add the same axiom in different words
    result = _payload(
        tools.soul_add(
            "AXIOM — hyperlinked memory: every addressable thing gets its canonical ID on every mention.",
            pinned=True,
        )
    )
    assert result.get("deduped") is True, "Expected dedup to fire"
    assert result["existing_node"] == "rocky_ax1"
    assert result["similarity"] >= SoulTools._DEDUP_THRESHOLD
    # Node count must not have grown
    assert len(g.nodes) == 2


def test_soul_add_reports_session_dedup_efficacy():
    g = _cross_agent_graph()
    tools = SoulTools(g)
    minted = _payload(tools.soul_add("Zephyr quartz nebula calculus.", id="new1"))
    suppressed = _payload(
        tools.soul_add(
            "AXIOM — hyperlinked memory: every addressable thing gets its canonical ID on every mention.",
            pinned=True,
        )
    )
    assert minted["dedup_efficacy"] == {
        "attempts": 1,
        "suppressed": 0,
        "exact_suppressed": 0,
        "canonical_suppressed": 0,
        "minted": 1,
        "suppression_rate": 0.0,
    }
    assert suppressed["dedup_efficacy"] == {
        "attempts": 2,
        "suppressed": 1,
        "exact_suppressed": 0,
        "canonical_suppressed": 1,
        "minted": 1,
        "suppression_rate": 0.5,
    }


def test_soul_add_counts_exact_local_suppression_separately():
    g = SoulGraph(name="local")
    tools = SoulTools(g)
    tools.soul_add("same memory", tags=["lesson"], id="first")
    duplicate = _payload(tools.soul_add(" same   memory ", tags=["lesson"]))
    assert duplicate["deduped"] is True
    assert duplicate["dedup_efficacy"]["exact_suppressed"] == 1
    assert duplicate["dedup_efficacy"]["canonical_suppressed"] == 0


def test_soul_add_mints_when_no_match():
    """Distinct content below threshold → normal mint."""
    g = _cross_agent_graph()
    tools = SoulTools(g)
    result = _payload(
        tools.soul_add("Bullwinkle handles Qdrant RAG embeddings for the fleet.", id="b1")
    )
    assert "deduped" not in result
    assert result["id"] == "b1"
    assert len(g.nodes) == 3


def test_soul_add_pinned_gets_fleet_canonical_tag_when_no_visibility():
    """Pinned node without a visibility: tag → auto-tagged visibility:fleet-canonical."""
    g = SoulGraph(name="t")
    tools = SoulTools(g)
    result = _payload(
        tools.soul_add("Agents must file all work as MAC tasks.", pinned=True, id="p1")
    )
    assert "deduped" not in result
    assert "visibility:fleet-canonical" in result["tags"]


def test_soul_add_pinned_respects_explicit_visibility_tag():
    """Pinned node with explicit visibility:private → not overridden."""
    g = SoulGraph(name="t")
    tools = SoulTools(g)
    result = _payload(
        tools.soul_add(
            "Private axiom for natasha only.",
            pinned=True,
            tags=["visibility:private"],
            id="p2",
        )
    )
    assert "visibility:fleet-canonical" not in result["tags"]
    assert "visibility:private" in result["tags"]


# ---------------------------------------------------------------------------
# Bug fixes: soul_link relation parameter and typed-edge round-trip
# ---------------------------------------------------------------------------


def test_soul_link_relation_in_tool_spec():
    """Bug 1 fix: soul_link TOOL_SPEC must expose the `relation` property."""
    spec = next(s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_link")
    props = spec["inputSchema"]["properties"]
    assert "relation" in props, (
        "soul_link TOOL_SPEC missing 'relation' property — MCP clients cannot pass typed edges"
    )
    assert props["relation"]["type"] == "string"
    assert "contradicts" in props["relation"]["enum"]
    assert "depends_on" in props["relation"]["enum"]


def test_soul_link_relation_stored_in_child_metadata():
    """soul_link with a relation type must store it in child.metadata['parent_rels']."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_link("a1", "i1", relation="depends_on"))
    assert result.get("relation") == "depends_on"
    # The engine must have stored the rel on the child node
    assert g.nodes["i1"].metadata.get("parent_rels", {}).get("a1") == "depends_on"


def test_soul_link_contradicts_relation():
    """contradicts relation (repulsion type) round-trips through soul_link."""
    g = _graph()
    tools = SoulTools(g)
    # Add a node that contradicts an existing one
    tools.soul_add("curl works fine actually.", id="contra1")
    result = _payload(tools.soul_link("a1", "contra1", relation="contradicts"))
    assert result.get("relation") == "contradicts"
    assert g.nodes["contra1"].metadata.get("parent_rels", {}).get("a1") == "contradicts"


# ---------------------------------------------------------------------------
# soul_search: hybrid FTS + vector search with graceful fallback
# ---------------------------------------------------------------------------


def test_soul_search_fallback_when_hybrid_unavailable(monkeypatch):
    """When semantic_world_search is not importable, soul_search falls back to
    soul_query FTS and signals the reason in _hybrid_unavailable."""
    import sys

    # Remove semantic_world_search from sys.modules so the import fails
    monkeypatch.setitem(sys.modules, "mac.semantic_world_search", None)

    g = _graph()
    g._pg_url = "postgresql://test/graph"
    tools = SoulTools(g)
    result = tools.soul_search("RAG retrieval")
    # Fallback must NOT be an isError response
    assert not result.get("isError"), result
    # Must carry the fallback key
    assert "_hybrid_unavailable" in result, (
        "soul_search fallback must include '_hybrid_unavailable' explanation key"
    )
    # Must still have content (FTS results via soul_query)
    payload = json.loads(result["content"][0]["text"])
    assert isinstance(payload, list)


def test_soul_search_fallback_touches_nodes(monkeypatch):
    """Fallback path (FTS) must still touch matched nodes for splay ordering."""
    import sys

    monkeypatch.setitem(sys.modules, "mac.semantic_world_search", None)

    g = _graph()
    g._pg_url = "postgresql://test/graph"
    tools = SoulTools(g)
    # Reset access counts
    for n in g.nodes.values():
        n.access_count = 0
    tools.soul_search("urllib")
    # FTS on "urllib" should hit l1; that node's access count must have risen
    assert g.nodes["l1"].access_count >= 1, (
        "soul_search fallback must touch matched nodes via soul_query"
    )


def test_soul_search_with_hybrid_path(monkeypatch):
    """When hybrid_search is importable and returns results, soul_search
    uses them and returns the right schema (id, agent, content, tags, score,
    method, rank)."""
    from dataclasses import dataclass, field
    from typing import List, Dict, Any

    @dataclass
    class _FakeResult:
        id: str
        agent: str
        content: str
        tags: List[str]
        score: float
        method: str
        rank: int = 0
        extra: Dict[str, Any] = field(default_factory=dict)

    fake_results = [
        _FakeResult(
            "i2",
            "bullwinkle",
            "Bullwinkle handles RAG retrieval.",
            ["crew", "rag"],
            0.9,
            "hybrid",
            0,
        ),
        _FakeResult(
            "l1", "bullwinkle", "curl is blocked; use urllib.", ["lesson"], 0.7, "hybrid", 1
        ),
    ]

    import types

    fake_module = types.ModuleType("mac.semantic_world_search")

    def _hybrid_search(query, **kwargs):
        assert kwargs["db_url"] == "postgresql://test/graph"
        return fake_results

    fake_module.hybrid_search = _hybrid_search

    import sys

    monkeypatch.setitem(sys.modules, "mac.semantic_world_search", fake_module)

    g = _graph()
    g._pg_url = "postgresql://test/graph"
    tools = SoulTools(g)
    result = tools.soul_search("RAG retrieval")
    assert not result.get("isError"), result
    assert "_hybrid_unavailable" not in result, "Should not fall back when hybrid works"
    payload = json.loads(result["content"][0]["text"])
    assert isinstance(payload, list)
    assert len(payload) == 2
    # Check required schema fields
    for item in payload:
        for field_name in ("id", "agent", "content", "tags", "score", "method", "rank"):
            assert field_name in item, f"Missing field '{field_name}' in soul_search result"
    assert payload[0]["id"] == "i2"
    assert payload[0]["method"] == "hybrid"


def test_soul_search_in_tool_spec():
    """soul_search must be in the TOOL_SPECS with the right schema."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_search"), None)
    assert spec is not None, "soul_search missing from TOOL_SPECS"
    props = spec["inputSchema"]["properties"]
    assert "query" in props
    assert "limit" in props
    assert "token" in props
    assert spec["inputSchema"].get("required") == ["query"]


def test_soul_search_dispatches_via_mcp():
    """soul_search must be callable through the MCP dispatch layer."""
    import sys

    # Force fallback path so we don't need a real DB
    sys.modules.pop("mac.semantic_world_search", None)
    # If it was None (monkeypatched), remove to allow normal import attempt
    # In this test we just need dispatch to route correctly without isError on bad-method
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_search", {"query": "fleet hub"})
    # Even in fallback, must not be a tool-not-found error
    assert not (result.get("isError") and "unknown tool" in str(result).lower()), (
        "soul_search must be a registered dispatch target"
    )


# ---------------------------------------------------------------------------
# soul_path MCP tool tests
# ---------------------------------------------------------------------------


def test_soul_path_in_tool_spec():
    """soul_path must be declared in TOOL_SPECS with correct schema."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_path"), None)
    assert spec is not None, "soul_path missing from TOOL_SPECS"
    props = spec["inputSchema"]["properties"]
    assert "from_id" in props, "soul_path inputSchema must have from_id"
    assert "to_id" in props, "soul_path inputSchema must have to_id"
    assert set(spec["inputSchema"].get("required", [])) == {"from_id", "to_id"}


def test_soul_path_connected_nodes():
    """soul_path returns ordered path for a connected DAG chain."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_path("a1", "i2"))
    assert result["connected"] is True
    ids = [n["id"] for n in result["path"]]
    assert ids[0] == "a1"
    assert ids[-1] == "i2"
    assert result["length"] == len(ids)


def test_soul_path_unconnected_nodes_returns_empty():
    """soul_path returns empty path when no directed route exists."""
    g = _graph()
    tools = SoulTools(g)
    # No path from i2 back to a1 in a DAG
    result = _payload(tools.soul_path("i2", "a1"))
    assert result["connected"] is False
    assert result["path"] == []
    assert result["length"] == 0


def test_soul_path_missing_node_returns_error():
    """soul_path returns isError for a missing node."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.soul_path("a1", "does_not_exist")
    assert result.get("isError"), "Expected isError for missing target node"


def test_soul_path_dispatches_via_mcp():
    """soul_path is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_path", {"from_id": "a1", "to_id": "i1"})
    assert not (result.get("isError") and "unknown tool" in str(result).lower()), (
        "soul_path must be a registered dispatch target"
    )


# ---------------------------------------------------------------------------
# soul_ancestors MCP tool tests
# ---------------------------------------------------------------------------


def test_soul_ancestors_in_tool_spec():
    """soul_ancestors must be declared in TOOL_SPECS with correct schema."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_ancestors"), None)
    assert spec is not None, "soul_ancestors missing from TOOL_SPECS"
    props = spec["inputSchema"]["properties"]
    assert "node_id" in props, "soul_ancestors inputSchema must have node_id"
    assert "node_id" in spec["inputSchema"].get("required", [])


def test_soul_ancestors_leaf_node():
    """A leaf node (no parents) should return an empty ancestor set."""
    g = _graph()
    tools = SoulTools(g)
    data = _payload(tools.soul_ancestors("a1"))
    assert data["node_id"] == "a1"
    assert data["ancestor_count"] == 0
    assert data["ancestors"] == []


def test_soul_ancestors_child_returns_parent():
    """A node with one parent should return exactly that parent."""
    g = _graph()
    tools = SoulTools(g)
    data = _payload(tools.soul_ancestors("i1"))
    ids = [n["id"] for n in data["ancestors"]]
    assert "a1" in ids, "Direct parent a1 must appear in ancestors of i1"
    assert data["ancestor_count"] == len(data["ancestors"])


def test_soul_ancestors_deep_node_returns_full_chain():
    """A node with grandparent chain should return all transitive ancestors."""
    g = _graph()
    tools = SoulTools(g)
    # i2 -> i1 -> a1
    data = _payload(tools.soul_ancestors("i2"))
    ids = set(n["id"] for n in data["ancestors"])
    assert "i1" in ids, "i1 must appear as ancestor of i2"
    assert "a1" in ids, "a1 must appear as transitive ancestor of i2"
    # seed node itself must NOT be included
    assert "i2" not in ids, "soul_ancestors must not include the seed node"


def test_soul_ancestors_missing_node_returns_error():
    """soul_ancestors returns isError for a node that does not exist."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.soul_ancestors("does_not_exist")
    assert result.get("isError"), "Expected isError for missing node_id"


def test_soul_ancestors_dispatches_via_mcp():
    """soul_ancestors is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_ancestors", {"node_id": "i2"})
    assert not (result.get("isError") and "unknown tool" in str(result).lower()), (
        "soul_ancestors must be a registered dispatch target"
    )


def test_soul_ancestors_excludes_seed_sibling():
    """Siblings of the seed (same parent, different child) must not appear."""
    g = _graph()
    # l1 is a sibling of i1 under a1; it should not appear in i1's ancestors
    tools = SoulTools(g)
    data = _payload(tools.soul_ancestors("i1"))
    ids = [n["id"] for n in data["ancestors"]]
    assert "l1" not in ids, "Sibling l1 must not appear as ancestor of i1"


# soul_hot: top-N splay nodes
# ---------------------------------------------------------------------------


def test_soul_hot_returns_top_n_by_splay_score():
    """soul_hot returns top-n nodes ordered by splay score (pinned=inf beats touched)."""
    # Use an unpinned-only graph so recency order is unambiguous
    from mac.soul_graph import SoulGraph

    g2 = SoulGraph(name="hot_test")
    g2.add("Node A.", node_id="ha")
    g2.add("Node B.", node_id="hb")
    g2.add("Node C.", node_id="hc")
    tools2 = SoulTools(g2)
    # touch hb twice → highest recency; hc once → second; ha untouched
    g2.touch("hb")
    g2.touch("hb")
    g2.touch("hc")
    result = _payload(tools2.soul_hot(n=2))
    assert isinstance(result, list)
    assert len(result) <= 2
    ids = [item["id"] for item in result]
    # hb touched most recently/frequently → first; hc second
    assert ids[0] == "hb", f"Expected hb first (most touched), got {ids}"
    assert len(ids) == 2


def test_soul_hot_includes_score_field():
    """soul_hot result items must carry a 'score' field (pinned or numeric)."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_hot(n=3))
    for item in result:
        assert "score" in item, f"Item {item['id']} missing 'score' field"
        assert "id" in item


def test_soul_hot_in_tool_spec():
    """soul_hot must be declared in TOOL_SPECS."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_hot"), None)
    assert spec is not None, "soul_hot missing from TOOL_SPECS"
    props = spec["inputSchema"]["properties"]
    assert "n" in props


def test_soul_hot_dispatches_via_mcp():
    """soul_hot is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_hot", {})
    assert not result.get("isError"), result


# ---------------------------------------------------------------------------
# soul_by_tag: cross-cut on a tag
# ---------------------------------------------------------------------------


def test_soul_by_tag_returns_nodes_with_matching_tag():
    """soul_by_tag must return all nodes tagged with the given tag."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_by_tag("crew"))
    assert result["tag"] == "crew"
    ids = {item["id"] for item in result["nodes"]}
    assert "i1" in ids
    assert "i2" in ids
    assert "a1" not in ids  # tagged axiom, not crew
    assert result["count"] == len(result["nodes"])


def test_soul_by_tag_empty_for_unknown_tag():
    """soul_by_tag returns an empty nodes list for a tag that has no nodes."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_by_tag("nonexistent_xyz_tag"))
    assert result["count"] == 0
    assert result["nodes"] == []


def test_soul_by_tag_in_tool_spec():
    """soul_by_tag must be declared in TOOL_SPECS with required 'tag'."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_by_tag"), None)
    assert spec is not None, "soul_by_tag missing from TOOL_SPECS"
    assert "tag" in spec["inputSchema"].get("required", [])


def test_soul_by_tag_dispatches_via_mcp():
    """soul_by_tag is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_by_tag", {"tag": "lesson"})
    assert not result.get("isError"), result
    payload = json.loads(result["content"][0]["text"])
    assert payload["tag"] == "lesson"


# ---------------------------------------------------------------------------
# soul_splay: explicit node promotion
# ---------------------------------------------------------------------------


def test_soul_splay_increments_access_count():
    """soul_splay must increment the node's access_count."""
    g = _graph()
    tools = SoulTools(g)
    before = g.nodes["i1"].access_count
    result = _payload(tools.soul_splay("i1"))
    assert result["id"] == "i1"
    assert g.nodes["i1"].access_count == before + 1


def test_soul_splay_returns_score():
    """soul_splay must include 'score' in its response."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_splay("a1"))
    assert "score" in result
    # pinned nodes report 'pinned' as their score string
    assert result["score"] == "pinned"


def test_soul_splay_missing_node_returns_error():
    """soul_splay with a nonexistent node_id must return isError."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.soul_splay("does_not_exist")
    assert result.get("isError"), "Expected isError for missing node"


def test_soul_splay_in_tool_spec():
    """soul_splay must be declared in TOOL_SPECS with required 'node_id'."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_splay"), None)
    assert spec is not None, "soul_splay missing from TOOL_SPECS"
    assert "node_id" in spec["inputSchema"].get("required", [])


def test_soul_splay_dispatches_via_mcp():
    """soul_splay is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_splay", {"node_id": "i2"})
    assert not result.get("isError"), result


# ---------------------------------------------------------------------------
# soul_summary: graph-wide stats
# ---------------------------------------------------------------------------


def test_soul_summary_contains_expected_keys():
    """soul_summary must mention node count, axiom count, and tags in its output."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_summary())
    # soul_summary returns a human-readable string
    assert isinstance(result, str), f"Expected str, got {type(result)}"
    assert "nodes" in result, "soul_summary must mention node count"
    assert "Pinned axioms" in result, "soul_summary must mention pinned axiom count"
    assert "Tags" in result, "soul_summary must mention tags"


def test_soul_summary_counts_match_graph():
    """soul_summary output must reflect actual graph node and axiom counts."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_summary())
    # e.g. "SoulGraph 't' — 4 nodes"
    assert str(len(g.nodes)) in result, f"Expected {len(g.nodes)} nodes in summary"
    # a1 is pinned → at least 1 pinned axiom
    assert "Pinned axioms: 1" in result, "Expected at least 1 pinned axiom in summary"


def test_soul_summary_in_tool_spec():
    """soul_summary must be declared in TOOL_SPECS."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_summary"), None)
    assert spec is not None, "soul_summary missing from TOOL_SPECS"


def test_soul_summary_dispatches_via_mcp():
    """soul_summary is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_summary", {})
    assert not result.get("isError"), result


# ---------------------------------------------------------------------------
# soul_discover: forward DAG walk from a seed
# ---------------------------------------------------------------------------


def test_soul_discover_in_tool_spec():
    """soul_discover must be declared in TOOL_SPECS with required 'seed_id'."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_discover"), None)
    assert spec is not None, "soul_discover missing from TOOL_SPECS"
    assert "seed_id" in spec["inputSchema"].get("required", [])
    assert "seed_id" in spec["inputSchema"]["properties"]
    assert "hops" in spec["inputSchema"]["properties"]


def test_soul_discover_by_id_walks_children():
    """soul_discover with a node ID walks forward (child) edges."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_discover("a1", hops=2))
    ids = {d["id"] for d in result["discovered"]}
    # a1 -> i1 -> i2, a1 -> l1
    assert "i1" in ids
    assert "l1" in ids
    assert "i2" in ids


def test_soul_discover_by_text_seed():
    """soul_discover with text resolves to best-matching node as seed."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_discover("fleet hub", hops=1))
    assert result["seed"] == "i1"
    # i1 has one child: i2
    assert [d["id"] for d in result["discovered"]] == ["i2"]


def test_soul_discover_zero_hops_returns_no_children():
    """Zero hops should return no discovered nodes (seed only)."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_discover("a1", hops=0))
    assert result["discovered"] == []


def test_soul_discover_dispatches_via_mcp():
    """soul_discover is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_discover", {"seed_id": "a1"})
    assert not (result.get("isError") and "unknown tool" in str(result).lower()), (
        "soul_discover must be a registered dispatch target"
    )


# ---------------------------------------------------------------------------
# soul_prime: session startup context seed
# ---------------------------------------------------------------------------


def test_soul_prime_in_tool_spec():
    """soul_prime must be declared in TOOL_SPECS."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_prime"), None)
    assert spec is not None, "soul_prime missing from TOOL_SPECS"
    props = spec["inputSchema"]["properties"]
    assert "context" in props
    assert "n_hot" in props
    assert "discovery_hops" in props


def test_soul_prime_returns_hot_seed_and_discovered():
    """soul_prime output has hot, seed, context_hint, and discovered keys."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_prime(context="fleet hub", n_hot=3))
    assert "hot" in result
    assert "seed" in result
    assert "discovered" in result
    assert result["seed"] == "i1"


def test_soul_prime_no_context_returns_hot_list():
    """soul_prime with no context still returns a hot list."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_prime())
    assert isinstance(result["hot"], list)
    assert result["context_hint"] is None


def test_soul_prime_dispatches_via_mcp():
    """soul_prime is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_prime", {})
    assert not result.get("isError"), result


# ---------------------------------------------------------------------------
# soul_fisheye: focal node + near-graph context
# ---------------------------------------------------------------------------


def test_soul_fisheye_in_tool_spec():
    """soul_fisheye must be declared in TOOL_SPECS with required 'query'."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_fisheye"), None)
    assert spec is not None, "soul_fisheye missing from TOOL_SPECS"
    assert "query" in spec["inputSchema"].get("required", [])
    props = spec["inputSchema"]["properties"]
    assert "top_k" in props
    assert "expand_hops" in props
    assert "boundary_hop" in props


def test_soul_fisheye_expanded_includes_near_graph():
    """soul_fisheye expanded list includes focal node and its 1-hop context."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_fisheye("RAG retrieval", top_k=1))
    hops = [(item["id"], item["hop"]) for item in result["expanded"]]
    # i2 (focal, hop 0) + i1 (parent, hop 1)
    assert ("i2", 0) in hops
    assert ("i1", 1) in hops


def test_soul_fisheye_boundary_counts_key_present():
    """soul_fisheye result must include boundary_counts dict."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_fisheye("fleet hub", top_k=1))
    assert "boundary_counts" in result


def test_soul_fisheye_dispatches_via_mcp():
    """soul_fisheye is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_fisheye", {"query": "RAG retrieval"})
    assert not result.get("isError"), result


# ---------------------------------------------------------------------------
# soul_related: semantic near-graph context
# ---------------------------------------------------------------------------


def test_soul_related_in_tool_spec():
    """soul_related must be declared in TOOL_SPECS with required 'query'."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_related"), None)
    assert spec is not None, "soul_related missing from TOOL_SPECS"
    assert "query" in spec["inputSchema"].get("required", [])
    props = spec["inputSchema"]["properties"]
    assert "top_k" in props
    assert "recency_weight" in props


def test_soul_related_returns_hit_and_parents():
    """soul_related walks from search hits upward to their DAG parents."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_related("RAG retrieval", top_k=3))
    ids = [d["id"] for d in result]
    # i2 matches; i1 is its parent
    assert "i2" in ids
    assert "i1" in ids


def test_soul_related_dispatches_via_mcp():
    """soul_related is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_related", {"query": "fleet hub"})
    assert not result.get("isError"), result


# ---------------------------------------------------------------------------
# soul_pin: mark a node as a fixed axiom
# ---------------------------------------------------------------------------


def test_soul_pin_in_tool_spec():
    """soul_pin must be declared in TOOL_SPECS with required 'node_id'."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_pin"), None)
    assert spec is not None, "soul_pin missing from TOOL_SPECS"
    assert "node_id" in spec["inputSchema"].get("required", [])


def test_soul_pin_marks_node_pinned():
    """soul_pin sets node.pinned = True on a previously unpinned node."""
    g = _graph()
    tools = SoulTools(g)
    # i1 starts unpinned
    assert not g.nodes["i1"].pinned
    result = _payload(tools.soul_pin("i1"))
    assert result.get("pinned") == "i1"
    assert g.nodes["i1"].pinned


def test_soul_pin_missing_node_returns_error():
    """soul_pin with nonexistent node_id returns isError."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.soul_pin("does_not_exist")
    assert result.get("isError"), "Expected isError for missing node"


def test_soul_pin_dispatches_via_mcp():
    """soul_pin is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_pin", {"node_id": "i1"})
    assert not result.get("isError"), result


# ---------------------------------------------------------------------------
# soul_explore + soul_promote: exploration hypothesis lifecycle
# ---------------------------------------------------------------------------


def test_soul_explore_in_tool_spec():
    """soul_explore must be declared in TOOL_SPECS with required 'id' and 'content'."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_explore"), None)
    assert spec is not None, "soul_explore missing from TOOL_SPECS"
    required = set(spec["inputSchema"].get("required", []))
    assert "id" in required
    assert "content" in required


def test_soul_explore_adds_to_exploration_branch():
    """soul_explore adds a node to the exploration branch, not core graph."""
    g = _graph()
    tools = SoulTools(g)
    result = _payload(tools.soul_explore("hyp1", "Memory fragmentation causes recall drift."))
    # Hypothesis node must be tracked in exploration
    assert tools._branch is not None, "exploration branch not created"
    assert "hyp1" in tools._branch.nodes
    # Must not appear in core nodes
    assert "hyp1" not in g.nodes


def test_soul_explore_dispatches_via_mcp():
    """soul_explore is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    result = tools.dispatch("soul_explore", {"id": "h_dispatch", "content": "test hypothesis"})
    assert not result.get("isError"), result


def test_soul_promote_in_tool_spec():
    """soul_promote must be declared in TOOL_SPECS with required 'exp_id'."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_promote"), None)
    assert spec is not None, "soul_promote missing from TOOL_SPECS"
    assert "exp_id" in spec["inputSchema"].get("required", [])


def test_soul_promote_moves_hypothesis_to_core():
    """soul_promote graduates a hypothesis from exploration into core nodes."""
    g = _graph()
    tools = SoulTools(g)
    _payload(tools.soul_explore("hyp2", "Quota enforcement prevents unbounded growth."))
    promoted = _payload(tools.soul_promote("hyp2", parent_ids=["a1"]))
    assert promoted["parents"] == ["a1"]
    # Must be in core now
    assert "hyp2" in g.nodes
    # Node is now in core: soul_promote copies to core (branch retains a copy but it is now in g.nodes)


def test_soul_promote_duplicate_returns_error():
    """soul_promote on an already-promoted node returns isError."""
    g = _graph()
    tools = SoulTools(g)
    _payload(tools.soul_explore("hyp3", "Worth promoting."))
    _payload(tools.soul_promote("hyp3", parent_ids=["a1"]))
    # Promoting again must fail
    result = tools.soul_promote("hyp3")
    assert result.get("isError"), "Promoting an already-promoted hypothesis must return isError"


def test_soul_promote_dispatches_via_mcp():
    """soul_promote is callable through the MCP dispatch layer."""
    g = _graph()
    tools = SoulTools(g)
    _payload(tools.soul_explore("hyp_mcp", "MCP dispatch test hypothesis."))
    result = tools.dispatch("soul_promote", {"exp_id": "hyp_mcp", "parent_ids": ["a1"]})
    assert not result.get("isError"), result


# Title field tests
# ---------------------------------------------------------------------------


def test_soul_add_auto_extracts_title():
    """soul_add() without explicit title should auto-extract from content."""
    g = SoulGraph(name="t")
    tools = SoulTools(g)
    result = _payload(
        tools.soul_add("Agents share a soul graph via Postgres. This enables cross-agent recall.")
    )
    node_id = result["id"]
    # title should be present and non-empty
    assert "title" in result, "title must be in soul_add response"
    assert result["title"], "title must not be empty"
    # title should be derived from first sentence
    assert "Agents share" in result["title"], f"title should start with content: {result['title']}"


def test_soul_add_explicit_title_overrides_auto():
    """soul_add() with explicit title should use the supplied value."""
    g = SoulGraph(name="t")
    tools = SoulTools(g)
    result = _payload(
        tools.soul_add(
            "Long rambling content about something unrelated to the title.",
            title="Custom Title",
        )
    )
    assert result["title"] == "Custom Title"


def test_soul_add_title_stored_in_metadata():
    """The extracted title should be persisted in node.metadata['title']."""
    g = SoulGraph(name="t")
    g.add("FTS search retrieves by keyword.", node_id="n1")
    node = g.nodes["n1"]
    assert "title" in node.metadata, "title must be stored in metadata"
    assert node.metadata["title"], "metadata title must be non-empty"


def test_soul_add_title_capped_at_80_chars():
    """Auto-extracted title must not exceed 80 characters."""
    g = SoulGraph(name="t")
    long_sentence = "A" * 200 + ". Rest of content."
    n = g.add(long_sentence)
    assert len(n.title) <= 80, f"title too long: {len(n.title)}"


def test_brief_includes_title_when_present():
    """_brief() must include title field when the node has a title."""
    from mac.soul_mcp import _brief

    g = SoulGraph(name="t")
    n = g.add("Fleet agents compose a DAG of causal dependencies.", node_id="x1")
    brief = _brief(n)
    assert "title" in brief, "_brief must include title"
    assert brief["title"], "title in brief must be non-empty"


def test_brief_omits_title_when_empty():
    """_brief() must omit title field when node has no title (legacy nodes)."""
    from mac.soul_mcp import _brief
    from mac.soul_graph import SoulNode

    # Create a node with no title (legacy / manually constructed)
    node = SoulNode(id="legacy", content="old node", title="")
    brief = _brief(node)
    assert "title" not in brief, "title must be absent from brief when empty"


def test_soul_hot_includes_title():
    """soul_hot() result nodes should include title when present."""
    g = SoulGraph(name="t")
    tools = SoulTools(g)
    tools.soul_add("Soul graph enables persistent agent memory across sessions.")
    data = _payload(tools.soul_hot(n=1))
    node_data = data[0]
    assert "title" in node_data, "soul_hot nodes must include title"
    assert node_data["title"], "soul_hot title must be non-empty"


def test_extract_title_handles_markdown_headers():
    """_extract_title strips leading markdown headers."""
    from mac.soul_graph import _extract_title

    result = _extract_title("## Important principle\nAgents must share state.")
    # Should strip the header and pick up the content
    assert "##" not in result


def test_extract_title_in_tool_spec():
    """soul_add TOOL_SPEC must declare the title property."""
    spec = next((s for s in SoulTools.TOOL_SPECS if s["name"] == "soul_add"), None)
    assert spec is not None, "soul_add missing from TOOL_SPECS"
    props = spec["inputSchema"]["properties"]
    assert "title" in props, "soul_add inputSchema must include title property"


def test_main_reads_pg_url_from_fallback_file(tmp_path, monkeypatch):
    """main() should use ~/.hermes/soul_pg.url as a fallback when no CLI arg or env var."""
    import pathlib
    from unittest.mock import patch, MagicMock

    hermes_dir = tmp_path / ".hermes"
    hermes_dir.mkdir()
    pg_file = hermes_dir / "soul_pg.url"
    pg_file.write_text("postgresql://fleet_agent@testhost:5432/agent_brain")

    monkeypatch.delenv("SOUL_PG_URL", raising=False)
    monkeypatch.delenv("SOUL_PG_AGENT", raising=False)
    monkeypatch.delenv("MAC_AGENT_ID", raising=False)

    captured_url = []
    captured_agent = []

    def fake_serve_pg(url: str, agent: str, **_kwargs) -> None:
        captured_url.append(url)
        captured_agent.append(agent)

    with patch("mac.soul_mcp.hermes_home", return_value=hermes_dir):
        with patch("mac.soul_mcp.serve_pg", side_effect=fake_serve_pg):
            from mac.soul_mcp import main

            main(["--agent", "testnat"])

    assert captured_url == ["postgresql://fleet_agent@testhost:5432/agent_brain"]
    assert captured_agent == ["testnat"]


def test_main_writes_pg_url_to_fallback_file(tmp_path, monkeypatch):
    """When --pg-url is supplied, main() should write it to the fallback file."""
    from unittest.mock import patch

    hermes_dir = tmp_path / ".hermes"
    hermes_dir.mkdir()

    monkeypatch.delenv("SOUL_PG_URL", raising=False)
    monkeypatch.delenv("SOUL_PG_AGENT", raising=False)
    monkeypatch.delenv("MAC_AGENT_ID", raising=False)

    captured_url = []

    def fake_serve_pg(url: str, agent: str, **_kwargs) -> None:
        captured_url.append(url)

    with patch("mac.soul_mcp.hermes_home", return_value=hermes_dir):
        with patch("mac.soul_mcp.serve_pg", side_effect=fake_serve_pg):
            from mac.soul_mcp import main

            main(
                ["--pg-url", "postgresql://fleet_agent@hub:5432/agent_brain", "--agent", "natasha"]
            )

    pg_file = hermes_dir / "soul_pg.url"
    assert pg_file.exists(), "fallback file must be written when --pg-url is supplied"
    assert pg_file.read_text().strip() == "postgresql://fleet_agent@hub:5432/agent_brain"


def test_repeated_local_memory_is_deduplicated_without_prompted_search():
    from mac.soul_graph import SoulGraph
    from mac.soul_mcp import SoulTools

    graph = SoulGraph()
    tools = SoulTools(graph)
    first = _payload(tools.soul_add("Keep credentials out of logs.", tags=["security"]))
    duplicate = _payload(tools.soul_add("  KEEP   credentials out of logs. ", tags=["security"]))
    assert duplicate["deduped"] is True
    assert duplicate["existing_node"] == first["id"]
    assert len(graph.nodes) == 1
    # Distinct attributes and claims remain distinct, rather than being lost.
    tools.soul_add("Keep credentials out of logs.", tags=["audit"])
    assert len(graph.nodes) == 2


def test_main_preserves_pg_backup_and_cross_agent_flags(monkeypatch, tmp_path):
    """PG startup must not discard CLI backup or cross-agent settings."""
    from mac import soul_mcp

    calls = []
    monkeypatch.setattr(soul_mcp, "serve_pg", lambda *args, **kwargs: calls.append((args, kwargs)))

    backup = tmp_path / "soul.json"
    soul_mcp.main(
        [
            "--pg-url",
            "postgresql://fleet_agent@hub/agent_brain",
            "--agent",
            "agent_natasha",
            "--soul-file",
            str(backup),
            "--cross-agent",
        ]
    )

    assert calls == [
        (
            ("postgresql://fleet_agent@hub/agent_brain", "natasha"),
            {"soul_path": backup, "cross_agent": True},
        )
    ]


def test_soul_search_file_graph_never_queries_fleet_database(monkeypatch):
    from unittest.mock import Mock
    import sys
    import types

    remote_search = Mock(return_value=[])
    module = types.ModuleType("mac.semantic_world_search")
    module.hybrid_search = remote_search
    monkeypatch.setitem(sys.modules, "mac.semantic_world_search", module)
    monkeypatch.setenv("AGENT_BRAIN_URL", "postgresql://unrelated/fleet")
    graph = _graph()

    result = SoulTools(graph).dispatch("soul_search", {"query": "urllib", "limit": 1})

    remote_search.assert_not_called()
    assert [item["id"] for item in _payload(result)] == ["l1"]
    assert graph.nodes["l1"].access_count == 1
    assert "_hybrid_unavailable" in result


def test_file_search_over_real_stdio_stays_local_and_persists_touch(tmp_path):
    import os
    import subprocess
    import sys

    path = tmp_path / "soul.json"
    _graph().save(path)
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "soul_search", "arguments": {"query": "urllib", "limit": 1}},
        },
    ]
    # A real backend invocation raises before connecting. The sentinel makes
    # remote routing distinguishable from an unavailable-module fallback.
    script = """
import runpy
import sys
import types

module = types.ModuleType("mac.semantic_world_search")

def forbidden(*args, **kwargs):
    raise AssertionError("REMOTE_BACKEND_CALLED")

module.hybrid_search = forbidden
sys.modules[module.__name__] = module
runpy.run_module("mac.soul_mcp", run_name="__main__")
"""
    env = dict(os.environ, AGENT_BRAIN_URL="postgresql://unrelated/fleet")
    completed = subprocess.run(
        [sys.executable, "-u", "-c", script, "--soul-file", str(path)],
        input="\n".join(json.dumps(request) for request in requests) + "\n",
        capture_output=True,
        text=True,
        timeout=10,
        env=env,
        check=True,
    )
    replies = [json.loads(line) for line in completed.stdout.splitlines()]
    assert [reply["id"] for reply in replies] == [1, 2]
    result = replies[1]["result"]
    assert "REMOTE_BACKEND_CALLED" not in json.dumps(result)
    payload = _payload(result)
    if isinstance(payload, dict):
        payload = payload["result"]  # Optional brainstem contact envelope.
    assert [item["id"] for item in payload] == ["l1"]
    assert SoulGraph.load(path).nodes["l1"].access_count == 1


@pytest.mark.parametrize("holdout_percent", [0, 100], ids=["treatment", "control"])
@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        ("soul_splay", {"node_id": "missing"}),
        ("soul_splay", {}),
        ("soul_splay", {"node_id": "l1", "unexpected": True}),
        ("soul_unknown_tool", {}),
    ],
    ids=["missing-node", "missing-argument", "unexpected-argument", "unknown-tool"],
)
def test_failed_tool_over_real_stdio_preserves_diagnostic_and_allows_recovery(
    tmp_path, holdout_percent, tool_name, arguments
):
    import os
    from pathlib import Path
    import subprocess
    import sys

    path = tmp_path / "soul.json"
    graph = _graph()
    graph.save(path)
    before = {nid: node.access_count for nid, node in graph.nodes.items()}
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "soul_splay", "arguments": {"node_id": "l1"}},
        },
    ]
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("SOUL_", "MAC_", "HERMES_"))
    }
    env.update(
        MAC_CONTACT_SURFACE_HOLDOUT_PERCENT=str(holdout_percent),
        HOME=str(tmp_path),
        XDG_CONFIG_HOME=str(tmp_path / ".config"),
        PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
    )
    completed = subprocess.run(
        [sys.executable, "-u", "-m", "mac.soul_mcp", "--soul-file", str(path)],
        input="\n".join(json.dumps(request) for request in requests) + "\n",
        capture_output=True,
        text=True,
        timeout=10,
        env=env,
        check=True,
    )
    replies = [json.loads(line) for line in completed.stdout.splitlines()]
    assert [reply["id"] for reply in replies] == [1, 2, 3]
    expected_error = SoulTools(graph).dispatch(tool_name, arguments)
    assert expected_error["isError"] is True
    assert replies[1]["result"] == expected_error
    payload = _payload(replies[2]["result"])
    assert payload["id"] == "l1"
    after = {nid: node.access_count for nid, node in SoulGraph.load(path).nodes.items()}
    assert after == {**before, "l1": before["l1"] + 1}


def test_soul_add_does_not_confuse_retrieval_rank_with_similarity():
    g = _cross_agent_graph()
    content = (
        "Verified canonical memory retrieval after PostgreSQL query parameter repair. "
        "The regression preserves filtered vector neighbors and validates ranking."
    )
    hit, rank = g.semantic_search(content, top_k=1)[0]
    assert hit.id == "rocky_ax1"
    assert rank > SoulTools._DEDUP_THRESHOLD
    before = hit.access_count
    result = _payload(SoulTools(g).soul_add(content, id="coding_evidence"))
    assert "deduped" not in result
    assert g.nodes["coding_evidence"].content == content
    assert hit.access_count == before


def test_soul_add_reports_bounded_content_similarity_despite_recency():
    from mac.soul_graph import tokens

    g = _cross_agent_graph()
    content = "AXIOM — hyperlinked memory: every addressable thing gets its canonical ID on every mention."
    for i in range(30):
        g.add(f"Background observation number {i}", node_id=f"noise_{i}")
    for _ in range(20):
        g.touch("rocky_ax1")
    expected = len(tokens(content) & tokens(g.nodes["rocky_ax1"].content)) / len(
        tokens(content) | tokens(g.nodes["rocky_ax1"].content)
    )
    result = _payload(SoulTools(g).soul_add(content, pinned=True))
    assert result["deduped"] is True
    assert result["existing_node"] == "rocky_ax1"
    assert result["similarity"] == round(expected, 4)
    assert 0.7 <= result["similarity"] <= 1.0


def test_canonical_dedup_over_stdio_preserves_distinct_evidence_after_reload(tmp_path):
    import os
    import subprocess
    import sys

    graph = _cross_agent_graph()
    path = tmp_path / "soul.json"
    graph.save(path)
    evidence = (
        "Verified canonical memory retrieval after PostgreSQL query parameter repair. "
        "The regression preserves filtered vector neighbors and validates ranking."
    )
    near_duplicate = (
        "AXIOM — hyperlinked memory: every addressable thing gets its canonical ID "
        "on every mention."
    )
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "soul_add",
                "arguments": {
                    "content": evidence,
                    "id": "coding_evidence",
                    "parents": ["rocky_i1"],
                    "tags": ["verification_result"],
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "soul_add",
                "arguments": {
                    "content": near_duplicate,
                    "pinned": True,
                },
            },
        },
    ]
    env = dict(os.environ)
    for key in ("SOUL_PG_URL", "SOUL_PG_AGENT", "MAC_AGENT_ID"):
        env.pop(key, None)
    env["HERMES_HOME"] = str(tmp_path / "hermes")
    completed = subprocess.run(
        [sys.executable, "-u", "-m", "mac.soul_mcp", "--soul-file", str(path)],
        input="\n".join(json.dumps(request) for request in requests) + "\n",
        capture_output=True,
        text=True,
        timeout=10,
        env=env,
        check=True,
    )
    replies = [json.loads(line) for line in completed.stdout.splitlines()]
    assert [reply["id"] for reply in replies] == [1, 2, 3]
    minted = _payload(replies[1]["result"])
    if isinstance(minted, dict) and "result" in minted:
        minted = minted["result"]
    assert "deduped" not in minted
    assert minted["id"] == "coding_evidence"
    duplicate = _payload(replies[2]["result"])
    if isinstance(duplicate, dict) and "result" in duplicate:
        duplicate = duplicate["result"]
    assert duplicate["deduped"] is True
    assert duplicate["existing_node"] == "rocky_ax1"
    assert 0.7 <= duplicate["similarity"] <= 1.0
    restored = SoulGraph.load(path)
    assert set(restored.nodes) == {"rocky_ax1", "rocky_i1", "coding_evidence"}
    assert restored.nodes["coding_evidence"].content == evidence
    assert restored.nodes["coding_evidence"].parents == ["rocky_i1"]
    assert "coding_evidence" in restored.nodes["rocky_i1"].children
    assert restored.nodes["rocky_ax1"].access_count == 1


def test_canonical_dedup_decides_at_exact_similarity_boundary():
    """Seven of ten shared tokens dedup; six of ten remain distinct."""
    vocabulary = [
        "amber",
        "birch",
        "cedar",
        "delta",
        "ember",
        "fjord",
        "granite",
        "hazel",
        "indigo",
        "juniper",
    ]
    for shared in (6, 7, 8):
        graph = SoulGraph(name="boundary")
        canonical = graph.add(
            " ".join(vocabulary),
            tags={"visibility:fleet-canonical"},
            pinned=True,
            node_id="canonical",
        )
        # Repetition and case do not increase set overlap.
        content = " ".join(word.upper() + "! " + word for word in vocabulary[:shared])
        result = _payload(SoulTools(graph).soul_add(content, id="candidate"))
        if shared < 7:
            assert "deduped" not in result
            assert graph.nodes["candidate"].content == content
            assert canonical.access_count == 0
        else:
            assert result["deduped"] is True
            assert result["existing_node"] == "canonical"
            assert result["similarity"] == shared / 10
            assert "candidate" not in graph.nodes
            assert canonical.access_count == 1


def test_canonical_dedup_over_pg_stdio_preserves_distinct_evidence(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys
    import uuid

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from mac.soul_graph_pg import SoulGraphPG

    base_dsn = os.environ["MAC_TEST_PG_URL"]
    database = "soul_dedup_" + uuid.uuid4().hex
    dsn = make_conninfo(base_dsn, dbname=database)
    evidence = (
        "Verified canonical memory retrieval after PostgreSQL query parameter repair. "
        "The regression preserves filtered vector neighbors and validates ranking."
    )
    near_duplicate = (
        "AXIOM — hyperlinked memory: every addressable thing gets its canonical ID "
        "on every mention."
    )
    with psycopg.connect(base_dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        try:
            with psycopg.connect(dsn, autocommit=True) as conn:
                conn.execute("""
                    CREATE TABLE soul_nodes (
                        id text PRIMARY KEY, content text NOT NULL, tags text[],
                        parents text[], pinned boolean, score double precision,
                        created_at timestamptz, updated_at timestamptz,
                        last_accessed timestamptz, access_count integer,
                        metadata jsonb, agent text NOT NULL
                    );
                    CREATE TABLE soul_edges (
                        parent_id text, child_id text, relation text,
                        PRIMARY KEY (parent_id, child_id, relation)
                    )
                """)
            seed = SoulGraphPG(pg_url=dsn, agent="peer", name="peer")
            for node in _cross_agent_graph().nodes.values():
                seed.add(
                    node.content,
                    tags=node.tags,
                    pinned=node.pinned,
                    node_id=node.id,
                )
            seed.save_pg()
            seed._pg_conn.close()
            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "soul_add",
                        "arguments": {
                            "content": evidence,
                            "id": "coding_evidence",
                            "parents": ["rocky_i1"],
                            "tags": ["verification_result"],
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "soul_add",
                        "arguments": {
                            "content": near_duplicate,
                            "pinned": True,
                        },
                    },
                },
            ]
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith(("SOUL_", "MAC_", "HERMES_"))
            }
            env.update(
                HOME=str(tmp_path),
                HERMES_HOME=str(tmp_path / "hermes"),
                PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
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
                    "writer",
                    "--cross-agent",
                ],
                input="\n".join(json.dumps(r) for r in requests) + "\n",
                capture_output=True,
                text=True,
                timeout=15,
                env=env,
                check=True,
            )
            replies = [json.loads(line) for line in completed.stdout.splitlines()]
            assert [r["id"] for r in replies] == [1, 2, 3]
            minted = _payload(replies[1]["result"])
            duplicate = _payload(replies[2]["result"])
            if "result" in minted:
                minted = minted["result"]
            if "result" in duplicate:
                duplicate = duplicate["result"]
            assert "deduped" not in minted
            assert minted["id"] == "coding_evidence"
            assert duplicate["deduped"] is True
            assert duplicate["existing_node"] == "rocky_ax1"
            assert 0.7 <= duplicate["similarity"] <= 1.0
            with psycopg.connect(dsn) as conn:
                rows = conn.execute(
                    "SELECT id, content, agent, access_count FROM soul_nodes ORDER BY id"
                ).fetchall()
                assert {r[0] for r in rows} == {"rocky_ax1", "rocky_i1", "coding_evidence"}
                by_id = {r[0]: r for r in rows}
                assert by_id["coding_evidence"][1:3] == (evidence, "writer")
                assert by_id["rocky_ax1"][2:] == ("peer", 1)
                assert conn.execute(
                    "SELECT parent_id, child_id, relation FROM soul_edges"
                ).fetchall() == [("rocky_i1", "coding_evidence", "child")]
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))


@pytest.mark.parametrize("cross_agent", [False, True], ids=["private-default", "fleet-opt-in"])
def test_pg_cli_cross_agent_scope_over_real_stdio(tmp_path, cross_agent):
    import os
    from pathlib import Path
    import subprocess
    import sys

    # Replace only the unavailable database boundary. CLI parsing, graph queries,
    # JSON-RPC framing and process startup are the real implementation.
    script = """
import runpy
from mac.soul_graph import SoulGraph
from mac.soul_graph_pg import SoulGraphPG

def fixture_graph(pg_url, agent, cross_agent=False):
    assert pg_url == 'postgresql://fixture/soul'
    assert agent == 'scope_owner'
    graph = SoulGraph(name=agent)
    graph.add('scopeprobe own memory', node_id='own')
    if cross_agent:
        graph.add('scopeprobe peer memory', node_id='peer')
    return graph

SoulGraphPG.from_pg = staticmethod(fixture_graph)
runpy.run_module('mac.soul_mcp', run_name='__main__')
"""
    command = [
        sys.executable,
        "-u",
        "-c",
        script,
        "--pg-url",
        "postgresql://fixture/soul",
        "--agent",
        "agent_scope_owner",
        "--soul-file",
        str(tmp_path / "backup.json"),
    ]
    if cross_agent:
        command.append("--cross-agent")
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "soul_query", "arguments": {"query": "scopeprobe"}},
        },
    ]
    env = {
        key: value
        for key, value in os.environ.items()
        if key in {"PATH", "LANG", "LC_ALL", "SYSTEMROOT"}
    }
    env.update(
        HOME=str(tmp_path),
        XDG_CONFIG_HOME=str(tmp_path / ".config"),
        PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
    )
    completed = subprocess.run(
        command,
        input="\n".join(json.dumps(r) for r in requests) + "\n",
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
        env=env,
    )
    replies = [json.loads(line) for line in completed.stdout.splitlines()]
    assert [reply["id"] for reply in replies] == [1, 2]
    payload = _payload(replies[1]["result"])
    if isinstance(payload, dict):
        payload = payload["result"]
    assert {node["id"] for node in payload} == ({"own", "peer"} if cross_agent else {"own"})


def test_canonical_dedup_is_not_hidden_by_noncanonical_search_hits():
    graph = SoulGraph(name="canonical-candidates")
    content = "amber birch cedar delta ember fjord granite hazel indigo juniper"
    for number in range(3):
        graph.add(content, node_id=f"private-{number}", pinned=True)
    graph.add(
        " ".join(content.split()[:8]),
        node_id="canonical",
        tags={"visibility:fleet-canonical"},
        pinned=True,
    )
    # Different attributes bypass exact-local dedup; only canonical candidates
    # are eligible to suppress this write. Three private hits must not hide one.
    result = _payload(SoulTools(graph).soul_add(content, tags=["lesson"]))
    assert result.get("deduped") is True
    assert result["existing_node"] == "canonical"
    assert result["similarity"] == 0.8
    assert len(graph.nodes) == 4
    assert graph.nodes["canonical"].access_count == 1
    assert all(graph.nodes[f"private-{number}"].access_count == 0 for number in range(3))


def test_canonical_dedup_is_not_hidden_by_low_similarity_canonical_hits():
    graph = SoulGraph(name="canonical-cutoff")
    content = "amber birch cedar delta ember fjord granite hazel indigo juniper"
    for number in range(3):
        graph.add(
            content + " quartz river spruce tundra umber violet willow xenon yarrow zircon",
            node_id=f"decoy-{number}",
            tags={"visibility:fleet-canonical"},
            pinned=True,
        )
    graph.add(
        " ".join(content.split()[:8]),
        node_id="canonical",
        tags={"visibility:fleet-canonical"},
        pinned=True,
    )
    hits = graph.semantic_search(content, top_k=3)
    assert {node.id for node, _ in hits} == {f"decoy-{number}" for number in range(3)}
    result = _payload(SoulTools(graph).soul_add(content, tags=["lesson"]))
    assert result.get("deduped") is True
    assert result["existing_node"] == "canonical"
    assert result["similarity"] == 0.8
    assert len(graph.nodes) == 4
    assert graph.nodes["canonical"].access_count == 1
    assert all(graph.nodes[f"decoy-{number}"].access_count == 0 for number in range(3))


@pytest.mark.parametrize(
    "canonical_decoys", [False, True], ids=["private-decoys", "canonical-decoys"]
)
def test_canonical_candidate_starvation_stays_suppressed_across_stdio_restart(
    tmp_path, canonical_decoys
):
    import os
    from pathlib import Path
    import subprocess
    import sys

    graph = SoulGraph(name="canonical-restart")
    content = "amber birch cedar delta ember fjord granite hazel indigo juniper"
    for number in range(3):
        graph.add(
            content
            + (
                " quartz river spruce tundra umber violet willow xenon yarrow zircon"
                if canonical_decoys
                else ""
            ),
            node_id=f"decoy-{number}",
            tags={"visibility:fleet-canonical"} if canonical_decoys else set(),
            pinned=True,
        )
    graph.add(
        " ".join(content.split()[:8]),
        node_id="canonical",
        tags={"visibility:fleet-canonical"},
        pinned=True,
    )
    path = tmp_path / "soul.json"
    graph.save(path)
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "soul_add",
            "arguments": {"content": content, "id": "candidate", "tags": ["lesson"]},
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
    # Two independent servers must both suppress the candidate, including after
    # the first process has persisted its touch of the only eligible match.
    for expected_touches in (1, 2):
        completed = subprocess.run(
            [sys.executable, "-u", "-m", "mac.soul_mcp", "--soul-file", str(path)],
            input=json.dumps(request) + chr(10),
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
            env=env,
        )
        replies = [json.loads(line) for line in completed.stdout.splitlines()]
        assert [reply["id"] for reply in replies] == [1]
        result = _payload(replies[0]["result"])
        if "result" in result:
            result = result["result"]
        assert result.get("deduped") is True
        assert result["existing_node"] == "canonical"
        assert result["similarity"] == 0.8
        restored = SoulGraph.load(path)
        assert set(restored.nodes) == {"canonical", "decoy-0", "decoy-1", "decoy-2"}
        assert restored.nodes["canonical"].access_count == expected_touches
        assert restored.nodes["canonical"].content == " ".join(content.split()[:8])
        assert all(restored.nodes[f"decoy-{i}"].access_count == 0 for i in range(3))


@pytest.mark.parametrize("shared", [6, 7, 8], ids=["below", "at", "above"])
def test_canonical_similarity_boundary_survives_stdio_restart(tmp_path, shared):
    import os
    from pathlib import Path
    import subprocess
    import sys

    vocabulary = "amber birch cedar delta ember fjord granite hazel indigo juniper"
    content = " ".join(vocabulary.split()[:shared])
    graph = SoulGraph(name="boundary-restart")
    graph.add(
        vocabulary,
        node_id="canonical",
        tags={"visibility:fleet-canonical"},
        pinned=True,
    )
    path = tmp_path / "soul.json"
    graph.save(path)
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "soul_add",
            "arguments": {"content": content, "tags": ["lesson"]},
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
    minted_id = None
    for run in (1, 2):
        completed = subprocess.run(
            [sys.executable, "-u", "-m", "mac.soul_mcp", "--soul-file", str(path)],
            input=json.dumps(request) + chr(10),
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
            env=env,
        )
        replies = [json.loads(line) for line in completed.stdout.splitlines()]
        assert [reply["id"] for reply in replies] == [1]
        result = _payload(replies[0]["result"])
        if "result" in result:
            result = result["result"]
        restored = SoulGraph.load(path)
        assert restored.nodes["canonical"].content == vocabulary
        if shared >= 7:
            assert result.get("deduped") is True
            assert result["existing_node"] == "canonical"
            assert result["similarity"] == shared / 10
            assert set(restored.nodes) == {"canonical"}
            assert restored.nodes["canonical"].access_count == run
            assert result["dedup_efficacy"]["canonical_suppressed"] == 1
        else:
            assert restored.nodes["canonical"].access_count == 0
            if run == 1:
                assert "deduped" not in result
                minted_id = result["id"]
                assert result["dedup_efficacy"]["minted"] == 1
            else:
                assert result["existing_node"] == minted_id
                assert result["match"] == "normalized_content_and_attributes"
                assert result["dedup_efficacy"]["exact_suppressed"] == 1
            assert set(restored.nodes) == {"canonical", minted_id}
            assert restored.nodes[minted_id].content == content
            assert restored.nodes[minted_id].access_count == run - 1


@pytest.mark.parametrize("content", ["the and of", "persistent replay evidence"])
def test_replayed_pinned_write_uses_effective_tags_for_exact_dedup(content):
    graph = SoulGraph(name="pinned-replay")
    tools = SoulTools(graph)
    first = _payload(tools.soul_add(content, tags=["principle"], pinned=True))
    if "result" in first:
        first = first["result"]
    original_id = first["id"]
    assert graph.nodes[original_id].tags == {"principle", "visibility:fleet-canonical"}

    replay = _payload(tools.soul_add(content, tags=["principle"], pinned=True))
    if "result" in replay:
        replay = replay["result"]
    assert replay.get("deduped") is True
    assert replay["existing_node"] == original_id
    assert replay["match"] == "normalized_content_and_attributes"
    assert set(graph.nodes) == {original_id}
    assert graph.nodes[original_id].access_count == 1
    assert replay["dedup_efficacy"]["exact_suppressed"] == 1
    assert replay["dedup_efficacy"]["canonical_suppressed"] == 0


@pytest.mark.parametrize("content", ["the and of", "persistent replay evidence"])
@pytest.mark.parametrize("visibility", [None, "visibility:private", "visibility:agent-local"])
def test_pinned_write_replay_is_exact_after_stdio_restart(tmp_path, content, visibility):
    import os
    from pathlib import Path
    import subprocess
    import sys

    tags = ["principle"] + ([visibility] if visibility else [])
    expected_tags = {"principle", visibility or "visibility:fleet-canonical"}
    path = tmp_path / "soul.json"
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "soul_add",
            "arguments": {"content": content, "tags": tags, "pinned": True},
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
    original_id = None
    for run in (1, 2):
        completed = subprocess.run(
            [sys.executable, "-u", "-m", "mac.soul_mcp", "--soul-file", str(path)],
            input=json.dumps(request) + chr(10),
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
            env=env,
        )
        replies = [json.loads(line) for line in completed.stdout.splitlines()]
        assert [reply["id"] for reply in replies] == [1]
        result = _payload(replies[0]["result"])
        if "result" in result:
            result = result["result"]
        if run == 1:
            original_id = result["id"]
            assert result["dedup_efficacy"]["minted"] == 1
        else:
            assert result["existing_node"] == original_id
            assert result["match"] == "normalized_content_and_attributes"
            assert result["dedup_efficacy"]["exact_suppressed"] == 1
            assert result["dedup_efficacy"]["canonical_suppressed"] == 0
        restored = SoulGraph.load(path)
        assert set(restored.nodes) == {original_id}
        node = restored.nodes[original_id]
        assert node.content == content
        assert node.pinned is True
        assert node.tags == expected_tags
        assert node.access_count == run - 1


def test_exact_dedup_preserves_distinct_parent_provenance_across_stdio_restart(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys

    graph = SoulGraph(name="provenance-restart")
    graph.add("origin amber", node_id="origin-a")
    graph.add("origin birch", node_id="origin-b")
    path = tmp_path / "soul.json"
    graph.save(path)
    content = "The same observation can have independent provenance."
    requests = [
        {
            "jsonrpc": "2.0",
            "id": number,
            "method": "tools/call",
            "params": {
                "name": "soul_add",
                "arguments": {
                    "content": content,
                    "tags": ["lesson", "visibility:private"],
                    "parents": [parent],
                },
            },
        }
        for number, parent in enumerate(("origin-a", "origin-b"), 1)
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
            [sys.executable, "-u", "-m", "mac.soul_mcp", "--soul-file", str(path)],
            input="\n".join(json.dumps(request) for request in requests) + "\n",
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
            env=env,
        )
        replies = [json.loads(line) for line in completed.stdout.splitlines()]
        assert [reply["id"] for reply in replies] == [1, 2]
        for index, reply in enumerate(replies):
            result = _payload(reply["result"])
            if "result" in result:
                result = result["result"]
            if run == 1:
                assert "deduped" not in result
                minted.append(result["id"])
                assert result["dedup_efficacy"]["minted"] == index + 1
            else:
                assert result["existing_node"] == minted[index]
                assert result["match"] == "normalized_content_and_attributes"
                assert result["dedup_efficacy"]["exact_suppressed"] == index + 1
                assert result["dedup_efficacy"]["canonical_suppressed"] == 0
        restored = SoulGraph.load(path)
        assert len(set(minted)) == 2
        assert set(restored.nodes) == {"origin-a", "origin-b", *minted}
        for parent, node_id in zip(("origin-a", "origin-b"), minted):
            node = restored.nodes[node_id]
            assert node.content == content
            assert node.tags == {"lesson", "visibility:private"}
            assert node.parents == [parent]
            assert restored.nodes[parent].children == [node_id]
            assert node.access_count == run - 1
            assert restored.nodes[parent].access_count == 0


@pytest.mark.parametrize("title", ["Recall label", "", "  " + "x" * 90])
def test_explicit_title_replay_survives_json_mcp_restart(tmp_path, title):
    import os
    from pathlib import Path
    import subprocess
    import sys

    path = tmp_path / "soul.json"
    content = "Explicit recall labels must survive JSON process restarts."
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
            [sys.executable, "-u", "-m", "mac.soul_mcp", "--soul-file", str(path)],
            input=json.dumps(request) + chr(10),
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
            env=env,
        )
        assert completed.stderr == ""
        replies = [json.loads(line) for line in completed.stdout.splitlines()]
        assert [reply["id"] for reply in replies] == [1]
        assert not replies[0]["result"].get("isError")
        result = _payload(replies[0]["result"])
        result = result.get("result", result)
        if run == 1:
            assert "deduped" not in result
            node_id = result["id"]
        else:
            assert result.get("existing_node") == node_id
            assert result["match"] == "normalized_content_and_attributes"
            assert result["dedup_efficacy"]["exact_suppressed"] == 1
        graph = SoulGraph.load(path)
        assert set(graph.nodes) == {node_id}
        node = graph.nodes[node_id]
        assert node.content == content
        assert node.metadata["title"] == title[:80].strip()
        assert node.access_count == run - 1
    assert node.title == title[:80].strip()


def test_distinct_explicit_titles_remain_distinct_across_json_mcp_restart(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys

    path = tmp_path / "soul.json"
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
            [sys.executable, "-u", "-m", "mac.soul_mcp", "--soul-file", str(path)],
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
            result = _payload(reply["result"])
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
        restored = SoulGraph.load(path)
        assert len(set(minted)) == 2
        assert set(restored.nodes) == set(minted)
        for node_id, title in zip(minted, titles):
            node = restored.nodes[node_id]
            assert node.content == content
            assert node.title == title
            assert node.metadata["title"] == title
            assert node.tags == {"lesson", "visibility:private"}
            assert node.access_count == run - 1
