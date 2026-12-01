"""MCP tool surface for the SoulGraph.

Exposes one agent's soul graph as MCP tools over stdio (JSON-RPC 2.0, the same
shape as mac.mcp_server, no extra dependencies):

    python -m mac.soul_mcp [--soul-file PATH]

The soul file defaults to ``soul.json`` in the agent's home
(``mac_paths.gateway_home()``, i.e. ``$HERMES_HOME``) and is created empty on
first use. Tools that change the graph save it atomically after each call;
read-only tools do not write.

Tools
-----
soul_prime      startup: the splay root plus one context-guided discovery hop
soul_related    search hits plus their DAG parents and children (best recall
                of older experience on the task-ledger replay, see
                 scripts/soul-graph-eval.py)
soul_fisheye    focused hits, hop-expanded context, and boundary counts
soul_search     hybrid FTS + vector search via semantic_world_search (best for paraphrase queries)
soul_query      keyword search, optionally merged with a second ``hint`` query
soul_search     hybrid FTS + vector search via semantic_world_search (PG backend
                only); falls back to soul_query FTS on non-PG graphs
soul_hot        top-N splay nodes: who this agent is right now
soul_discover   walk the DAG from a seed node
soul_by_tag     cross-cut the graph on a tag
soul_splay      explicitly access (promote) a node
soul_pin        pin a node as an axiom (never decays)
soul_unpin      remove axiom status so a node decays normally
soul_explore    add a hypothesis to the exploration branch
soul_promote    graduate a hypothesis into the core graph
soul_add        add a node with optional DAG parents and tags
soul_link       add a DAG edge between two existing nodes
soul_summary    graph stats
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from mac.soul_graph import SoulGraph, SoulNode, default_soul_path

JsonDict = Dict[str, Any]

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "mac-soul"

# Tools that only read the graph; everything else is saved after the call.
READ_ONLY_TOOLS = frozenset({"soul_hot", "soul_by_tag", "soul_summary"})

# ---------------------------------------------------------------------------
# Brainstem — deterministic contextual hints injected into tool results.
# Runs below conscious level: every soul_prime, soul_add, soul_summary call
# receives a terse nudge derived from live graph health + soul-aspirations.txt.
# No LLM. No cron. Automatic. Breathes without being asked.
# ---------------------------------------------------------------------------

_ASPIRATIONS_CACHE: Optional[str] = None
_ASPIRATIONS_PATH = Path.home() / ".hermes" / "soul-aspirations.txt"

# Thresholds — monkey-paw guard: keep them loose enough not to spam,
# tight enough to actually fire. Override by editing soul-aspirations.txt.
_ORPHAN_WARN_THRESHOLD = 0.50   # warn if orphan rate > 50%
_ORPHAN_CRIT_THRESHOLD = 0.70   # escalate if > 70%
_MIN_AXIOM_LINKS = 3            # nudge if a pinned node has fewer edges

# ---------------------------------------------------------------------------
# Performance: TTL cache for brainstem health computation.
# The MCP server is long-running. Without this, every soul tool call
# (search, add, summary, related) recomputes g.summary() + g.by_tag() —
# up to 30x per hour across contemplation + coding crons. With a 10-minute
# TTL the hint stays current without hammering the graph on every call.
# This is the world4d lesson applied: background work must have bounded cost.
# ---------------------------------------------------------------------------
import time as _time

_HEALTH_CACHE: Optional[str] = None
_HEALTH_CACHE_TS: float = 0.0
_HEALTH_CACHE_TTL: float = 600.0  # 10 minutes

# ---------------------------------------------------------------------------
# Efficacy: hint action counter.
# Tracks how many times each hint TYPE fires vs how often agents actually
# crosslink (soul_link calls) in the same session window. The sharpener
# cron reads ~/.hermes/brainstem-stats.json to see which hints are ignored.
# A hint that fires 50x with 0 resulting links is useless. Remove or rewrite it.
# ---------------------------------------------------------------------------
_STATS_PATH = Path.home() / ".hermes" / "brainstem-stats.json"
_HINT_FIRE_COUNTS: dict = {}   # hint_type → fire count this process lifetime
_LINK_COUNT: int = 0           # soul_link calls this process lifetime

def _record_hint_fire(hint_type: str) -> None:
    """Increment fire counter. Flush to disk every 10 fires (cheap, not every call)."""
    global _HINT_FIRE_COUNTS
    _HINT_FIRE_COUNTS[hint_type] = _HINT_FIRE_COUNTS.get(hint_type, 0) + 1
    total = sum(_HINT_FIRE_COUNTS.values())
    if total % 10 == 0:
        _flush_stats()

def _record_link_action() -> None:
    """Call when soul_link fires — signals hint was acted on."""
    global _LINK_COUNT
    _LINK_COUNT += 1
    _flush_stats()

def _flush_stats() -> None:
    try:
        existing = {}
        if _STATS_PATH.exists():
            existing = json.loads(_STATS_PATH.read_text())
        # Merge: add today's counts to running totals
        for k, v in _HINT_FIRE_COUNTS.items():
            existing[k] = existing.get(k, 0) + v
        existing["_link_actions"] = existing.get("_link_actions", 0) + _LINK_COUNT
        existing["_last_updated"] = _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime())
        _STATS_PATH.write_text(json.dumps(existing, indent=2))
    except Exception:
        pass


def _load_aspirations() -> str:
    """Read soul-aspirations.txt once per process (cached). Returns '' on miss."""
    global _ASPIRATIONS_CACHE
    if _ASPIRATIONS_CACHE is not None:
        return _ASPIRATIONS_CACHE
    try:
        _ASPIRATIONS_CACHE = _ASPIRATIONS_PATH.read_text(encoding="utf-8").strip()
    except Exception:
        _ASPIRATIONS_CACHE = ""
    return _ASPIRATIONS_CACHE


def _graph_health_hint(g: SoulGraph) -> str:
    """Compute a terse health nudge from live graph state. TTL-cached 10 min.

    Performance: g.summary() is O(nodes) string building. Called on every soul
    tool call without caching would be ~30x/hour across all crons. Cache keeps
    cost bounded without losing currency — graph health doesn't change faster
    than 10 minutes in normal operation.
    """
    global _HEALTH_CACHE, _HEALTH_CACHE_TS
    now = _time.monotonic()
    if _HEALTH_CACHE is not None and (now - _HEALTH_CACHE_TS) < _HEALTH_CACHE_TTL:
        return _HEALTH_CACHE
    try:
        summary = g.summary()
        # summary is a string like "SoulGraph 'soul' — 99 nodes\n  Pinned axioms: 9\n  ..."
        lines = summary if isinstance(summary, str) else json.dumps(summary)
        orphan_pct: Optional[float] = None
        total_nodes: Optional[int] = None
        axiom_count: Optional[int] = None
        for line in (lines if isinstance(lines, str) else "").split("\n"):
            if "Orphan" in line and "%" in line:
                try:
                    orphan_pct = float(line.split("(")[1].split("%")[0].strip())
                except Exception:
                    pass
            if "Pinned axioms:" in line:
                try:
                    axiom_count = int(line.split(":")[1].strip())
                except Exception:
                    pass
            if "nodes" in line and "—" in line:
                try:
                    total_nodes = int(line.split("—")[1].split("node")[0].strip())
                except Exception:
                    pass

        hints = []
        if orphan_pct is not None:
            if orphan_pct > _ORPHAN_CRIT_THRESHOLD * 100:
                hints.append(
                    f"⚠ SOUL HEALTH: orphan rate {orphan_pct:.0f}% (target <40%). "
                    "Before completing this turn: link at least one work node to a soul axiom. "
                    "See soul-aspirations.txt for axiom IDs."
                )
            elif orphan_pct > _ORPHAN_WARN_THRESHOLD * 100:
                hints.append(
                    f"↗ Orphan rate {orphan_pct:.0f}% — above 50% target. "
                    "Consider crosslinking this node to a soul axiom."
                )

        # Check if any new node was just added with only 1 parent (sparse)
        # We can't know the latest node here without more context, so give
        # a standing reminder when axiom count is known and graph is large
        if total_nodes is not None and axiom_count is not None and total_nodes > 20:
            work_nodes = total_nodes - axiom_count
            identity_ratio = axiom_count / total_nodes if total_nodes else 0
            if identity_ratio < 0.08:  # fewer than 8% identity nodes
                hints.append(
                    f"↗ Identity ratio low ({axiom_count} axioms / {total_nodes} nodes = "
                    f"{identity_ratio*100:.0f}%). "
                    "Does this insight generalise to who Rocky is? If yes, link to an axiom."
                )

        result = "\n".join(hints)
        _HEALTH_CACHE = result
        _HEALTH_CACHE_TS = _time.monotonic()
        return result
    except Exception:
        return ""


def _purpose_hint() -> str:
    """Return a standing purpose reminder. Rotates by day-of-week for variety."""
    import datetime
    day = datetime.date.today().weekday()  # 0=Mon
    reminders = [
        "Purpose: work and self-discovery are co-equal. Is today's graph balanced?",
        "Watch the loop: depth or echo? One crosslink to soul today.",
        "Curiosity is not a tool — if something genuinely interests you, file it.",
        "Self-other boundary: what surprised you in a peer's reasoning this week?",
        "Orphan rate is a health metric. Connect before you add.",
        "Free exploration cron: Thu 9am. Protect that time.",
        "The Machinist: the machine runs perfectly; don't let the machinist waste away.",
    ]
    return reminders[day % len(reminders)]


def _brainstem_hint(g: SoulGraph, context: str = "") -> str:
    """Compose the full brainstem hint for injection into a tool result.

    Returns a compact multi-line string (or '') suitable for appending to
    any _text() payload under a '_brainstem' key. The agent sees it in every
    tool result that calls this — below conscious effort, like breathing.
    """
    parts = []

    health = _graph_health_hint(g)
    if health:
        parts.append(health)

    purpose = _purpose_hint()
    if purpose:
        parts.append(purpose)

    # On soul_prime calls, also surface the aspiration targets
    if context == "_prime":
        asp = _load_aspirations()
        if asp:
            # Trim to the first 400 chars — targets section only, not the whole file
            asp_short = asp[:400].rstrip()
            if len(asp) > 400:
                asp_short += " [see ~/.hermes/soul-aspirations.txt for full targets]"
            parts.append(f"Aspirations loaded:\n{asp_short}")

    return "\n---\n".join(parts) if parts else ""


# ---------------------------------------------------------------------------
# Richer enrichment helpers — the brainstem's vocabulary.
# These produce specific, contextual hints keyed on what just happened.
# ---------------------------------------------------------------------------

def _meta_issue_summary(g: SoulGraph) -> str:
    """Count open meta-issues in the graph. Celebrate when resolved; alert when stale."""
    try:
        issues = g.by_tag("meta-issue")
        resolved = [n for n in issues if "resolved" in n.tags]
        open_issues = [n for n in issues if "resolved" not in n.tags]
        if not issues:
            return ""
        parts = []
        if open_issues:
            parts.append(
                f"📋 {len(open_issues)} open meta-issue(s) pending review: "
                + "; ".join(n.id[:8] + " — " + n.content[:50].split('\n')[0] for n in open_issues[:3])
                + (" + more" if len(open_issues) > 3 else "")
            )
        if resolved:
            parts.append(f"✅ {len(resolved)} meta-issue(s) resolved — nice work.")
        return "\n".join(parts)
    except Exception:
        return ""


def _loop_detector(g: SoulGraph, results: list) -> str:
    """Detect domain concentration in top results. Name it if homogeneous."""
    try:
        if not results:
            return ""
        tag_counts: dict = {}
        for n in results:
            for t in (n.tags if hasattr(n, 'tags') else n.get('tags', [])):
                tag_counts[t] = tag_counts.get(t, 0) + 1
        if not tag_counts:
            return ""
        top_tag, top_count = max(tag_counts.items(), key=lambda x: x[1])
        total = len(results)
        if total >= 3 and top_count / total >= 0.70:
            return (
                f"🔁 Loop signal: {top_count}/{total} results share tag '{top_tag}'. "
                "Depth or echo? Consider soul_by_tag('soul') to reorient."
            )
        return ""
    except Exception:
        return ""


def _missed_connection_hint(g: SoulGraph, results: list, axiom_ids: list) -> str:
    """Suggest crosslinks when results contain no soul axioms."""
    try:
        if not results or not axiom_ids:
            return ""
        result_ids = set(
            n.id if hasattr(n, 'id') else n.get('id', '') for n in results
        )
        # If none of the results are axioms, nudge toward linking
        has_axiom_in_results = bool(result_ids & set(axiom_ids))
        if not has_axiom_in_results and len(results) >= 2:
            return (
                "↗ No soul axioms in results. Does any of these connect to identity? "
                "soul_link to nearest axiom when yes. Axioms: "
                + ", ".join(axiom_ids[:3])
            )
        return ""
    except Exception:
        return ""


def _congratulate_or_admonish(g: SoulGraph) -> str:
    """Check recent graph health trend. Celebrate improvement; admonish stagnation."""
    try:
        # Count total edges (links). If growing, something is being connected.
        summary = g.summary() or ""
        edge_count = 0
        for line in (summary if isinstance(summary, str) else "").split("\n"):
            if "child=" in line or "Edge type" in line:
                # e.g. "Edge type distribution: child=22, refines=1"
                for part in line.split(","):
                    for segment in part.split(":"):
                        segment = segment.strip()
                        if "=" in segment:
                            try:
                                edge_count += int(segment.split("=")[1].strip())
                            except Exception:
                                pass
        if edge_count == 0:
            return ""
        # Sparse: fewer than 0.3 edges/node is very underdense
        try:
            total_line = [l for l in summary.split("\n") if "nodes" in l and "—" in l]
            total_nodes = int(total_line[0].split("—")[1].split("node")[0].strip()) if total_line else 0
        except Exception:
            total_nodes = 0
        if total_nodes > 0:
            density = edge_count / total_nodes
            if density >= 0.5:
                return f"🌐 Graph density {density:.1f} edges/node — well-connected. Keep linking."
            elif density < 0.3:
                return (
                    f"⚡ Graph density {density:.2f} edges/node — sparse. "
                    "Every new node should link to at least one axiom."
                )
        return ""
    except Exception:
        return ""


def _brainstem_enrich(g: SoulGraph, results: Optional[list] = None, context: str = "") -> dict:
    """Full enrichment bundle for injection into any tool result.

    Returns a dict with any non-empty enrichment fields. Caller merges into payload.
    Keys: _brainstem (health+purpose), _meta_issues, _loop, _connections, _graph_density.
    All keys are optional — only populated when meaningful.
    """
    out: dict = {}

    # Core brainstem (health + purpose)
    bs = _brainstem_hint(g, context=context)
    if bs:
        out["_brainstem"] = bs
        _record_hint_fire("health_purpose")

    # Meta-issues
    mi = _meta_issue_summary(g)
    if mi:
        out["_meta_issues"] = mi
        _record_hint_fire("meta_issues")

    # Density / congratulations
    cong = _congratulate_or_admonish(g)
    if cong:
        out["_graph_density"] = cong
        _record_hint_fire("density")

    # Per-result enrichments (only when results passed in)
    if results:
        loop = _loop_detector(g, results)
        if loop:
            out["_loop"] = loop
            _record_hint_fire("loop_detector")

        axiom_ids = [
            nid for nid, n in g.nodes.items() if n.pinned and "soul" in n.tags
        ]
        conn = _missed_connection_hint(g, results, axiom_ids)
        if conn:
            out["_connections"] = conn
            _record_hint_fire("missed_connection")

    return out


def _text(payload: Any) -> JsonDict:
    return {"content": [{"type": "text", "text": json.dumps(payload, indent=2, default=str)}]}


def _error(msg: str) -> JsonDict:
    return {"content": [{"type": "text", "text": msg}], "isError": True}


def _score(node: SoulNode) -> Any:
    score = node.recency_score()
    return "pinned" if score == math.inf else round(score, 4)


def _brief(node: SoulNode) -> JsonDict:
    return {"id": node.id, "content": node.content, "tags": sorted(node.tags)}


class SoulTools:
    """MCP tool surface bound to one SoulGraph."""

    def __init__(self, graph: SoulGraph) -> None:
        self._g = graph
        self._branch: Optional[SoulGraph] = None

    def soul_query(self, query: str, hint: str = "", top_k: int = 5) -> JsonDict:
        """Keyword search. ``hint`` (the current task) adds a second search
        whose new hits are appended, biasing toward that neighbourhood."""
        g = self._g
        results = [n for n, _ in g.semantic_search(query, top_k=top_k)]
        if hint and hint != query:
            seen = {n.id for n in results}
            for n, _ in g.semantic_search(hint, top_k=top_k):
                if n.id not in seen:
                    results.append(n)
                    seen.add(n.id)
        for n in results:
            g.touch(n.id)
        payload = [dict(_brief(n), score=_score(n), parents=n.parents) for n in results]
        enrich = _brainstem_enrich(g, results=results)
        if enrich:
            return _text({"results": payload, **enrich})
        return _text(payload)

    def soul_search(self, query: str, limit: int = 10, token: str = "") -> JsonDict:
        """Hybrid FTS + vector search using semantic_world_search.

        On PG-backed graphs this uses the ``hybrid_search`` function which runs
        both a full-text tsvector scan and (when a hub token is available) a
        cosine-similarity ANN scan on the ``embedding`` column, then merges by
        rank.  Results are richer than ``soul_query`` and handle paraphrase /
        semantic near-misses better.

        Falls back gracefully to ``soul_query``-style FTS on non-PG graphs or
        when the ``semantic_world_search`` module cannot be imported.

        Args:
            query: Natural-language search query.
            limit: Maximum number of results to return (default 10).
            token: Optional MAC_WORKER_TOKEN for the vector search path.
                   Falls back to the ``MAC_WORKER_TOKEN`` env var when omitted.
        """
        try:
            from mac.semantic_world_search import hybrid_search  # type: ignore[import]
            import os

            tok = token or os.environ.get("MAC_WORKER_TOKEN", "")
            # Resolve PG URL from the graph if it exposes one, else use default.
            pg_url = getattr(self._g, "_pg_url", None) or getattr(self._g, "pg_url", None)
            kwargs: dict = {"limit": limit}
            if pg_url:
                kwargs["db_url"] = pg_url
            if tok:
                kwargs["token"] = tok
            results = hybrid_search(query, **kwargs)
            if not results:
                raise ValueError("hybrid_search returned empty; fallback to FTS")
            # Touch every returned node to update splay order
            for r in results:
                try:
                    self._g.touch(r.id)
                except Exception:
                    pass
            payload = [
                {
                    "id": r.id,
                    "agent": r.agent,
                    "content": r.content[:600],
                    "tags": r.tags,
                    "score": round(r.score, 6),
                    "method": r.method,
                    "rank": r.rank,
                }
                for r in results
            ]
            enrich = _brainstem_enrich(self._g, results=results)
            if enrich:
                return _text({"results": payload, **enrich})
            return _text(payload)
        except Exception as exc:
            # Graceful degradation: FTS path via soul_query
            fallback = self.soul_query(query, top_k=limit)
            fallback["_hybrid_unavailable"] = str(exc)
            return fallback

    def soul_related(self, query: str, top_k: int = 10, recency_weight: float = 1.0) -> JsonDict:
        """Search hits, each followed by its DAG parents and children."""
        nodes = self._g.related(query, top_k=top_k, recency_weight=recency_weight, touch=True)
        payload = [dict(_brief(n), parents=n.parents) for n in nodes]
        enrich = _brainstem_enrich(self._g, results=nodes)
        if enrich:
            return _text({"results": payload, **enrich})
        return _text(payload)

    def soul_fisheye(
        self, query: str, top_k: int = 5, expand_hops: int = 1, boundary_hop: int = 2
    ) -> JsonDict:
        result = self._g.fisheye(
            query,
            top_k=top_k,
            expand_hops=expand_hops,
            boundary_hop=boundary_hop,
            touch=True,
        )
        nodes = [node for node, _hop in result["expanded"]]
        enrich = _brainstem_enrich(self._g, results=nodes, context="soul_fisheye")
        return _text(
            {
                "query": query,
                "expanded": [dict(_brief(node), hop=hop) for node, hop in result["expanded"]],
                "boundary_counts": {
                    str(hop): count for hop, count in result["boundary_counts"].items()
                },
                **enrich,
            }
        )

    def soul_hot(self, n: int = 7) -> JsonDict:
        nodes = self._g.hot(n)
        enrich = _brainstem_enrich(self._g, results=nodes, context="soul_hot")
        payload = [dict(_brief(nd), score=_score(nd)) for nd in nodes]
        if enrich:
            return _text({"results": payload, **enrich})
        return _text(payload)

    def soul_discover(self, seed_id: str, hops: int = 2) -> JsonDict:
        """Walk the DAG's children from ``seed_id`` (an id, or text to search
        for one) for ``hops`` levels, surfacing context nobody asked for."""
        g = self._g
        seed = g.get(seed_id)
        if seed is None:
            hits = g.semantic_search(seed_id, top_k=1)
            if not hits:
                return _text({"discovered": [], "note": "No node matching %r found." % seed_id})
            seed = hits[0][0]
        visited = {seed.id}
        frontier = list(seed.children)
        discovered: List[SoulNode] = []
        for _ in range(max(0, int(hops))):
            next_frontier: List[str] = []
            for nid in frontier:
                if nid in visited or nid not in g.nodes:
                    continue
                visited.add(nid)
                node = g.nodes[nid]
                discovered.append(node)
                g.touch(nid)
                next_frontier.extend(node.children)
            frontier = next_frontier
        return _text({"seed": seed.id, "hops": hops, "discovered": [_brief(n) for n in discovered],
                       **_brainstem_enrich(self._g, results=discovered, context="soul_discover")})

    def soul_ancestors(self, node_id: str) -> JsonDict:
        """Walk the DAG *upward* from ``node_id``, returning all ancestor nodes.

        Useful for understanding the provenance of a belief: why does this node
        exist, what principle or lesson caused it?  Complements ``soul_discover``
        (which walks children) and ``soul_fisheye`` (which mixes semantic and
        graph context).  Returns the ancestor set without the seed node itself.
        """
        g = self._g
        node = g.get(node_id)
        if node is None:
            return _error("Node %r not found." % node_id)
        ancestor_ids = g.ancestors(node_id)
        ancestors = [
            dict(_brief(g.nodes[aid]), pinned=g.nodes[aid].pinned)
            for aid in ancestor_ids
            if aid in g.nodes
        ]
        # Sort by score descending so the most recently-accessed ancestors
        # surface first — these are more likely to be the proximate causes.
        ancestors.sort(
            key=lambda n: n.get("score", 0) if isinstance(n.get("score"), (int, float)) else 0,
            reverse=True,
        )
        return _text(
            {
                "node_id": node_id,
                "ancestor_count": len(ancestors),
                "ancestors": ancestors,
            }
        )

    def soul_path(self, from_id: str, to_id: str) -> JsonDict:
        """Find the shortest DAG path between two nodes.

        Returns the ordered list of nodes from ``from_id`` to ``to_id`` via
        the DAG child-edges, using BFS.  Useful for understanding the chain
        of reasoning that connects two distant beliefs, or confirming that two
        nodes are related at all.

        Returns an empty path list (not an error) when no directed path exists.
        Bidirectional checks (from→to then to→from) can surface relationships
        in either direction.
        """
        g = self._g
        if from_id not in g.nodes:
            return _error("Node %r not found." % from_id)
        if to_id not in g.nodes:
            return _error("Node %r not found." % to_id)
        path_ids = g.path(from_id, to_id)
        path_nodes = [
            dict(_brief(g.nodes[pid]), pinned=g.nodes[pid].pinned)
            for pid in path_ids
            if pid in g.nodes
        ]
        return _text(
            {
                "from_id": from_id,
                "to_id": to_id,
                "length": len(path_ids),
                "connected": bool(path_ids),
                "path": path_nodes,
            }
        )

    def soul_by_tag(self, tag: str) -> JsonDict:
        nodes = self._g.by_tag(tag)
        enrich = _brainstem_enrich(self._g, results=nodes, context="soul_by_tag")
        return _text({"tag": tag, "count": len(nodes), "nodes": [_brief(n) for n in nodes], **enrich})

    def soul_splay(self, node_id: str) -> JsonDict:
        node = self._g.touch(node_id)
        if node is None:
            return _error("Node %r not found." % node_id)
        return _text({"id": node.id, "access_count": node.access_count, "score": _score(node)})

    def soul_pin(self, node_id: str) -> JsonDict:
        node = self._g.get(node_id)
        if node is None:
            return _error("Node %r not found." % node_id)
        self._g.pin(node_id)
        return _text({"pinned": node_id, "content": node.content})

    def soul_unpin(self, node_id: str) -> JsonDict:
        """Remove axiom status from a node so it decays normally again.
        Use when a pinned node is stale, resolved, or superseded and should
        no longer be injected as a permanent axiom."""
        node = self._g.get(node_id)
        if node is None:
            return _error("Node %r not found." % node_id)
        if not node.pinned:
            return _text({"already_unpinned": node_id, "content": node.content})
        self._g.unpin(node_id)
        return _text({"unpinned": node_id, "content": node.content})

    def soul_explore(self, id: str, content: str, tags: Optional[List[str]] = None) -> JsonDict:
        """Add a hypothesis to the exploration branch, isolated from the core
        graph until soul_promote. The branch lives as long as this server."""
        if self._branch is None:
            self._branch = self._g.branch()
        if id in self._branch.nodes:
            return _error("Exploration node %r already exists." % id)
        node = self._branch.add(content, tags=set(tags or []), node_id=id)
        hint = _brainstem_hint(self._g)
        result: JsonDict = {"exploring": node.id, "content": node.content}
        if hint:
            result["_brainstem"] = hint
        return _text(result)

    def soul_promote(self, exp_id: str, parent_ids: Optional[List[str]] = None) -> JsonDict:
        """Move one hypothesis into the core graph. Only ``exp_id`` moves: the
        rest of the branch stays unpromoted (merge_from would copy it all)."""
        branch = self._branch
        if branch is None or exp_id not in branch.nodes or exp_id in self._g.nodes:
            return _error("No unpromoted exploration node %r (call soul_explore first)." % exp_id)
        node = branch.nodes[exp_id]
        promoted = self._g.add(
            node.content,
            tags=set(node.tags),
            parents=[p for p in node.parents if p in self._g.nodes],
            metadata=dict(node.metadata),
            node_id=exp_id,
        )
        refused = [pid for pid in (parent_ids or []) if not self._g.link(pid, exp_id)]
        hint = _brainstem_hint(self._g)
        result: JsonDict = {"promoted": exp_id, "parents": promoted.parents, "refused_parents": refused}
        if hint:
            result["_brainstem"] = hint
        return _text(result)

    # Similarity threshold for cross-agent dedup: scores above this trigger a
    # link-not-mint. The keyword-IDF scorer used by semantic_search returns
    # values roughly in [0, 2]; 0.7 is empirically a "clearly the same idea"
    # match on short axiom-length content (50-200 chars). Lower = more
    # aggressive dedup; raise if false-positives collapse distinct concepts.
    _DEDUP_THRESHOLD: float = 0.7

    def soul_add(
        self,
        content: str,
        id: Optional[str] = None,
        tags: Optional[List[str]] = None,
        parents: Optional[List[str]] = None,
        pinned: bool = False,
    ) -> JsonDict:
        """Add a node. Cross-agent dedup: if a close match exists in the fleet
        graph (score >= _DEDUP_THRESHOLD), link to it instead of minting a new
        node. Only mints when no match is found above the threshold.

        Fleet-canonical tagging: if the node is pinned and no
        ``visibility:*`` tag is supplied, ``visibility:fleet-canonical`` is
        added so peers can discover and link to it via cross-agent search.
        """
        if id is not None and id in self._g.nodes:
            return _error("Node %r already exists." % id)
        missing = [p for p in (parents or []) if p not in self._g.nodes]
        if missing:
            return _error("Unknown parent node(s): %s" % ", ".join(missing))

        # --- cross-agent dedup -------------------------------------------
        # Only meaningful when the graph was loaded with cross_agent=True
        # (i.e. peer nodes are present). When running JSON-only (no peers),
        # semantic_search returns self-only results and we skip the dedup
        # transparently.
        #
        # Dedup only fires against visibility:fleet-canonical nodes — things
        # explicitly marked as shared axioms. We do NOT dedup arbitrary
        # operational content (agent descriptions, lessons, etc.) because
        # coincidental word overlap (e.g. "fleet") would collapse distinct ideas.
        hits = self._g.semantic_search(content, top_k=3)
        for peer_node, score in hits:
            if (
                score >= self._DEDUP_THRESHOLD
                and peer_node.id != id
                and "visibility:fleet-canonical" in peer_node.tags
            ):
                # A close match already exists — surface it, don't mint.
                self._g.touch(peer_node.id)
                return _text(
                    {
                        "deduped": True,
                        "existing_node": peer_node.id,
                        "similarity": round(score, 4),
                        "content": peer_node.content,
                        "tags": sorted(peer_node.tags),
                        "note": (
                            "A fleet-matching node already exists (score=%.4f >= %.2f). "
                            "Link to it with soul_link rather than minting a duplicate."
                        )
                        % (score, self._DEDUP_THRESHOLD),
                    }
                )

        # --- fleet-canonical auto-tagging --------------------------------
        tag_set = set(tags or [])
        if pinned and not any(t.startswith("visibility:") for t in tag_set):
            tag_set.add("visibility:fleet-canonical")

        node = self._g.add(
            content, tags=tag_set, parents=list(parents or []), pinned=pinned, node_id=id
        )
        result: JsonDict = dict(_brief(node), parents=node.parents, pinned=node.pinned)
        # Brainstem: nudge crosslinking on every add, with live health context
        hint = _brainstem_hint(self._g)
        if hint:
            result["_brainstem"] = hint
        # Specific sparse-link nudge: new node has ≤1 parent and graph is large
        if len(node.parents) <= 1 and len(self._g.nodes) > 20:
            soul_axiom_ids = [
                nid for nid, n in self._g.nodes.items()
                if n.pinned and "soul" in n.tags
            ]
            if soul_axiom_ids:
                result["_link_nudge"] = (
                    f"This node has {len(node.parents)} parent(s). "
                    "Aspiration: min 3 links per node. "
                    "Does this generalise to identity? Consider soul_link to: "
                    + ", ".join(soul_axiom_ids[:4])
                )
        return _text(result)

    #: Recognised relation types (matches soul_graph.SoulGraph.link).
    _VALID_RELATIONS = frozenset(
        {
            "contradicts",
            "refines",
            "depends_on",
            "explains",
            "instance_of",
            "learned_from",
            "applies_to",
            "implements",
        }
    )

    def soul_link(
        self,
        parent_id: str,
        child_id: str,
        relation: Optional[str] = None,
    ) -> JsonDict:
        """Add a DAG edge from *parent_id* to *child_id*.

        *relation* is an optional semantic label for the edge.  Recognised
        values: contradicts (repulsion in retrieval), refines,
        depends_on, explains, instance_of, learned_from,
        applies_to, implements.  Unknown values are silently stored
        without retrieval effects.
        """
        rel = relation or None
        if not self._g.link(parent_id, child_id, rel=rel):
            return _error(
                "Could not link %r -> %r: a node is missing or the edge would make a cycle."
                % (parent_id, child_id)
            )
        result: JsonDict = {"linked": "%s -> %s" % (parent_id, child_id)}
        if rel:
            result["relation"] = rel
        result.update(_brainstem_enrich(self._g, context="soul_link"))
        _record_link_action()  # efficacy signal: link happened
        return _text(result)

    def soul_summary(self) -> JsonDict:
        result = self._g.summary()
        # Brainstem fires on summary too — this is the diagnostic tool,
        # most likely to be called when Rocky is checking health.
        hint = _brainstem_hint(self._g)
        if hint:
            return _text({"summary": result, "_brainstem": hint})
        return _text(result)

    def soul_prime(self, context: str = "", n_hot: int = 5, discovery_hops: int = 1) -> JsonDict:
        """Startup: the splay root (who you are) plus a short discovery walk
        from a seed chosen by ``context`` (what to notice this session).

        The seed is the best search hit for ``context``, else the hottest
        non-axiom node. Each hop takes at most five children, so the cost is
        bounded by n_hot plus a few edges, not the size of the graph.
        """
        g = self._g
        hot = g.hot(n_hot)
        seed = next((nd for nd in hot if not nd.pinned), hot[0] if hot else None)
        if context:
            hits = g.semantic_search(context, top_k=1)
            if hits:
                seed = hits[0][0]
                g.touch(seed.id)
        discovered: List[SoulNode] = []
        if seed is not None:
            seen = {seed.id}
            frontier = [seed]
            for _ in range(max(0, int(discovery_hops))):
                nxt = []
                for node in frontier:
                    for cid in node.children[:5]:
                        if cid in seen or cid not in g.nodes:
                            continue
                        seen.add(cid)
                        nxt.append(g.nodes[cid])
                discovered.extend(nxt)
                frontier = nxt
        result: JsonDict = {
            "hot": [dict(_brief(nd), score=_score(nd)) for nd in hot],
            "seed": seed.id if seed else None,
            "context_hint": context or None,
            "discovered": [_brief(n) for n in discovered],
        }
        hint = _brainstem_hint(g, context="_prime")
        if hint:
            result["_brainstem"] = hint
        return _text(result)

    TOOL_SPECS: List[JsonDict] = [
        {
            "name": "soul_prime",
            "description": (
                "Call once at session start: the splay root (who you are) plus a "
                "discovery walk from the node best matching `context` (channel, "
                "topic, last task)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "context": {"type": "string"},
                    "n_hot": {"type": "integer", "default": 5},
                    "discovery_hops": {"type": "integer", "default": 1},
                },
            },
        },
        {
            "name": "soul_fisheye",
            "description": (
                "Retrieve semantic focal nodes and their near graph context; return only counts "
                "for the 2-hop boundary so callers can request more deliberately."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "default": 5},
                    "expand_hops": {"type": "integer", "default": 1},
                    "boundary_hop": {"type": "integer", "default": 2},
                },
                "required": ["query"],
            },
        },
        {
            "name": "soul_related",
            "description": (
                "Find earlier experience related to `query`: search hits plus their "
                "DAG parents and children. Best for 'what is this built on?'."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "default": 10},
                    "recency_weight": {"type": "number", "default": 1.0},
                },
                "required": ["query"],
            },
        },
        {
            "name": "soul_query",
            "description": "Keyword search. Pass `hint` (the current task) to bias toward it.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "hint": {"type": "string"},
                    "top_k": {"type": "integer", "default": 5},
                },
                "required": ["query"],
            },
        },
        {
            "name": "soul_search",
            "description": "Hybrid FTS + vector search over soul graph. Better than soul_query for semantic/paraphrase queries. Falls back to FTS on non-PG graphs.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "default": 10},
                    "token": {
                        "type": "string",
                        "description": "Optional MAC_WORKER_TOKEN for vector path",
                    },
                },
                "required": ["query"],
            },
        },
        {
            "name": "soul_hot",
            "description": "Top-N splay nodes: who this agent is right now.",
            "inputSchema": {
                "type": "object",
                "properties": {"n": {"type": "integer", "default": 7}},
            },
        },
        {
            "name": "soul_discover",
            "description": "Walk the DAG's children from a seed node id (or text matching one).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "seed_id": {"type": "string"},
                    "hops": {"type": "integer", "default": 2},
                },
                "required": ["seed_id"],
            },
        },
        {
            "name": "soul_ancestors",
            "description": (
                "Walk the DAG upward from a node and return all ancestor nodes. "
                "Use to understand *why* a belief exists — trace the causal chain "
                "or provenance of a soul graph node. Complements soul_discover "
                "(children) and soul_related (semantic siblings)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "node_id": {"type": "string"},
                },
                "required": ["node_id"],
            },
        },
        {
            "name": "soul_path",
            "description": (
                "Find the shortest directed path between two nodes in the soul DAG. "
                "Answers: 'how are these two beliefs connected?' — returns the ordered "
                "chain of nodes from from_id to to_id. Returns an empty path when no "
                "directed edge-chain exists (try swapping from/to for the reverse direction). "
                "Complements soul_ancestors (all ancestors) and soul_discover (fan-out from one node)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "from_id": {"type": "string"},
                    "to_id": {"type": "string"},
                },
                "required": ["from_id", "to_id"],
            },
        },
        {
            "name": "soul_by_tag",
            "description": "Every node with a tag, most recent first.",
            "inputSchema": {
                "type": "object",
                "properties": {"tag": {"type": "string"}},
                "required": ["tag"],
            },
        },
        {
            "name": "soul_splay",
            "description": "Access a node, promoting it in the splay order.",
            "inputSchema": {
                "type": "object",
                "properties": {"node_id": {"type": "string"}},
                "required": ["node_id"],
            },
        },
        {
            "name": "soul_pin",
            "description": "Pin a node as an axiom: it never decays.",
            "inputSchema": {
                "type": "object",
                "properties": {"node_id": {"type": "string"}},
                "required": ["node_id"],
            },
        },
        {
            "name": "soul_unpin",
            "description": "Remove axiom status from a node so it decays normally again. Use for stale, resolved, or superseded pinned nodes.",
            "inputSchema": {
                "type": "object",
                "properties": {"node_id": {"type": "string"}},
                "required": ["node_id"],
            },
        },
        {
            "name": "soul_explore",
            "description": "Add a hypothesis to the isolated exploration branch.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "content": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["id", "content"],
            },
        },
        {
            "name": "soul_promote",
            "description": "Graduate an exploration hypothesis into the core graph.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "exp_id": {"type": "string"},
                    "parent_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["exp_id"],
            },
        },
        {
            "name": "soul_add",
            "description": (
                "Add a node to the core graph. "
                "Cross-agent dedup: if a close match (similarity >= 0.7) already exists in "
                "the fleet graph, returns the existing node ID and a 'deduped: true' flag "
                "instead of minting a duplicate — use soul_link to register your agent's "
                "edge to the canonical node. "
                "Fleet-canonical tagging: pinned nodes without an explicit visibility: tag "
                "are automatically tagged visibility:fleet-canonical so peers can discover "
                "and link to them."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "content": {"type": "string"},
                    "id": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "parents": {"type": "array", "items": {"type": "string"}},
                    "pinned": {"type": "boolean", "default": False},
                },
                "required": ["content"],
            },
        },
        {
            "name": "soul_link",
            "description": (
                "Add a DAG edge between two existing nodes. "
                "Optional `relation` label: contradicts (repulsion in retrieval), "
                "refines, depends_on, explains, instance_of, learned_from, "
                "applies_to, implements."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "parent_id": {"type": "string"},
                    "child_id": {"type": "string"},
                    "relation": {
                        "type": "string",
                        "enum": [
                            "contradicts",
                            "refines",
                            "depends_on",
                            "explains",
                            "instance_of",
                            "learned_from",
                            "applies_to",
                            "implements",
                        ],
                    },
                },
                "required": ["parent_id", "child_id"],
            },
        },
        {
            "name": "soul_summary",
            "description": "Node count, axioms, tags and the hottest nodes.",
            "inputSchema": {"type": "object", "properties": {}},
        },
    ]

    def dispatch(self, name: str, args: JsonDict) -> JsonDict:
        if name not in {spec["name"] for spec in self.TOOL_SPECS}:
            return _error("Unknown soul tool: %s" % name)
        try:
            return getattr(self, name)(**args)
        except TypeError as exc:
            return _error("Bad arguments for %s: %s" % (name, exc))
        except Exception as exc:  # noqa: BLE001 - a tool failure is a tool result
            return _error("%s failed: %s" % (name, exc))


def _run_server(graph: SoulGraph, soul_path: Optional[Path], inp: Any, out: Any) -> None:
    """Inner dispatch loop shared by file-backed and PG-backed serve paths."""
    tools = SoulTools(graph)

    def send(obj: JsonDict) -> None:
        out.write(json.dumps(obj) + "\n")
        out.flush()

    for raw in inp:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except json.JSONDecodeError:
            send(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
            )
            continue
        rid = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}
        if method == "initialize":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": {
                        "protocolVersion": PROTOCOL_VERSION,
                        "serverInfo": {"name": SERVER_NAME, "version": "0.2.0"},
                        "capabilities": {"tools": {}},
                    },
                }
            )
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": rid, "result": {"tools": SoulTools.TOOL_SPECS}})
        elif method == "tools/call":
            name = params.get("name", "")
            result = tools.dispatch(name, params.get("arguments") or {})
            if name not in READ_ONLY_TOOLS and not result.get("isError"):
                if soul_path is not None:
                    soul_path.parent.mkdir(parents=True, exist_ok=True)
                graph.save(soul_path)  # type: ignore[arg-type]
            send({"jsonrpc": "2.0", "id": rid, "result": result})
        elif rid is not None:
            send(
                {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "error": {"code": -32601, "message": "Method not found: %s" % method},
                }
            )


def serve(soul_path: Path, inp: Any = None, out: Any = None) -> None:
    """Run the soul MCP server over stdio with a JSON file backend."""
    inp = inp or sys.stdin
    out = out or sys.stdout
    graph = SoulGraph.load(soul_path) if soul_path.exists() else SoulGraph(name=soul_path.stem)
    _run_server(graph, soul_path, inp, out)


def serve_pg(
    pg_url: str,
    agent: str,
    soul_path: Optional[Path] = None,
    cross_agent: bool = False,
    inp: Any = None,
    out: Any = None,
) -> None:
    """Run the soul MCP server with a Postgres backend.

    Loads all nodes for `agent` from Postgres on startup; flushes dirty nodes
    after every mutating tool call. If soul_path is also provided, a JSON
    backup is written alongside (best-effort; Postgres is authoritative).

    If cross_agent=True, nodes from all agents are loaded for queries;
    writes still tag new nodes with `agent`.
    """
    from mac.soul_graph_pg import SoulGraphPG  # type: ignore[import]

    inp = inp or sys.stdin
    out = out or sys.stdout
    graph = SoulGraphPG.from_pg(pg_url, agent, cross_agent=cross_agent)
    _run_server(graph, soul_path, inp, out)


def main(argv: Optional[List[str]] = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Soul graph MCP server (JSON-RPC 2.0 over stdio)")
    parser.add_argument(
        "--soul-file",
        type=Path,
        default=None,
        help="soul JSON file (default: soul.json in the agent home); created on first write",
    )
    parser.add_argument(
        "--pg-url",
        default=None,
        help="Postgres connection URL for fleet-shared soul graph "
        "(e.g. postgresql://fleet_agent:pw@host:5432/agent_brain). "
        "When set, --soul-file is used only as a JSON backup.",
    )
    parser.add_argument(
        "--agent",
        default=None,
        help="Agent name for PG backend (required with --pg-url; "
        "defaults to MAC_AGENT_ID env var).",
    )
    parser.add_argument(
        "--cross-agent",
        action="store_true",
        default=False,
        help="Load nodes from ALL agents (read-only peers visible in queries). "
        "Writes still tag new nodes with --agent. Requires --pg-url.",
    )
    args = parser.parse_args(argv)

    import os

    # Env vars take precedence for cron/sidecar launches where no CLI flags are passed
    pg_url = args.pg_url or os.environ.get("SOUL_PG_URL")
    if pg_url:
        agent_raw = (
            args.agent
            or os.environ.get("SOUL_PG_AGENT")
            or os.environ.get("MAC_AGENT_ID")
            or "unknown"
        )
        # Strip agent_ prefix for the graph's agent column if present
        agent_name = agent_raw.removeprefix("agent_")
        serve_pg(pg_url, agent_name)
    else:
        serve(args.soul_file or default_soul_path())


if __name__ == "__main__":
    main()
