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
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from mac.fleet_env import resolve_first
from mac.mac_paths import hermes_home
from mac.soul_graph import SoulGraph, SoulNode, default_soul_path

JsonDict = Dict[str, Any]

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "mac-soul"

# Tools that only read the graph; everything else is saved after the call.
READ_ONLY_TOOLS = frozenset({"soul_hot", "soul_by_tag", "soul_summary"})


def _text(payload: Any) -> JsonDict:
    return {"content": [{"type": "text", "text": json.dumps(payload, indent=2, default=str)}]}


def _error(msg: str) -> JsonDict:
    return {"content": [{"type": "text", "text": msg}], "isError": True}


def _score(node: SoulNode) -> Any:
    score = node.recency_score()
    return "pinned" if score == math.inf else round(score, 4)


def _brief(node: SoulNode) -> JsonDict:
    result: JsonDict = {"id": node.id, "content": node.content, "tags": sorted(node.tags)}
    # Include title if present — extracted at node-add time or stored in metadata
    title = node.title or node.metadata.get("title", "")
    if title:
        result["title"] = title
    return result


def contact_surface_outcome_verifier(
    *,
    base_url: Optional[str] = None,
    token: Optional[str] = None,
    opener: Any = urllib.request.urlopen,
    timeout: float = 5.0,
) -> Any:
    """Build a fail-closed verifier against the authoritative MAC task outcome API."""
    resolved_url = str(
        base_url
        or os.environ.get("MAC_URL")
        or os.environ.get("MAC_HUB_URL")
        or "http://127.0.0.1:8789"
    ).rstrip("/")
    resolved_token = str(
        token or resolve_first(["MAC_TOKEN", "MAC_WORKER_TOKEN", "MAC_API_TOKEN"]) or ""
    ).strip()

    def verify(outcome: JsonDict, experiment: JsonDict) -> Optional[JsonDict]:
        task_id = str(outcome.get("task_id") or "").strip()
        evidence_id = str(outcome.get("evidence_id") or "").strip()
        if (
            outcome.get("metric") != "accepted_task_evidence"
            or outcome.get("value") is not True
            or not task_id
            or not evidence_id
            or task_id != str(experiment.get("task_id") or "").strip()
            or not resolved_token
        ):
            return None
        request = urllib.request.Request(
            resolved_url + "/tasks/" + urllib.parse.quote(task_id, safe="") + "/outcome",
            headers={"Authorization": "Bearer " + resolved_token, "Accept": "application/json"},
            method="GET",
        )
        try:
            with opener(request, timeout=timeout) as response:
                authoritative = json.loads(response.read())
        except Exception:
            return None
        acceptance = authoritative.get("acceptance")
        if (
            authoritative.get("task_id") != task_id
            or authoritative.get("state") != "completed"
            or authoritative.get("executor_evidence_id") != evidence_id
            or not isinstance(acceptance, dict)
            or acceptance.get("status") != "accepted"
            or acceptance.get("evidence_id") != evidence_id
        ):
            return None
        return outcome

    return verify


class SoulTools:
    """MCP tool surface bound to one SoulGraph."""

    def __init__(self, graph: SoulGraph) -> None:
        self._g = graph
        self._branch: Optional[SoulGraph] = None
        self._dedup_attempts = 0
        self._dedup_suppressions = 0
        self._dedup_exact_suppressions = 0
        self._dedup_canonical_suppressions = 0
        self._dedup_mints = 0

    def _dedup_efficacy(self) -> JsonDict:
        """Session-local outcomes for duplicate suppression, not graph-shape proxies."""
        attempts = self._dedup_attempts
        return {
            "attempts": attempts,
            "suppressed": self._dedup_suppressions,
            "exact_suppressed": self._dedup_exact_suppressions,
            "canonical_suppressed": self._dedup_canonical_suppressions,
            "minted": self._dedup_mints,
            "suppression_rate": (
                round(self._dedup_suppressions / attempts, 4) if attempts else 0.0
            ),
        }

    # ------------------------------------------------------------------
    # Brainstem footer — deterministic context injected into every tool
    # return at zero LLM generation cost.  Reto Stamm, 2026-11-30:
    # "every lookup, every tool call can provide specific contextual
    # content — remind, encourage, propose, suggest, admonish,
    # congratulate, reward, share."  The busy path has the most impact.
    # ------------------------------------------------------------------
    _IDENTITY_ANCHORS = {
        "bullwinkle": "bw_who_am_i_pg_20261202",
        "natasha": "nat_identity_axiom_v1",
        "rocky": "rocky_compounding_theorem",
    }
    _ASPIRATION_LINKS = 10
    _ORPHAN_WARN_RATE = 0.20  # warn above this fraction
    _OPEN_ISSUES_TAG = "open-issue"

    def _brainstem_footer(self) -> dict:
        """
        Return a small dict of deterministic graph-state nudges.
        Injected into every tool return under the key ``_brainstem``.
        Never raises — worst case returns an empty dict.
        """
        try:
            g = self._g
            nodes = g.nodes  # {id: SoulNode}

            # 1. Identity anchor heat.  A Postgres graph contains all agents'
            # nodes, so a fleet-global constant can leak one peer's identity
            # into every other agent's tool results.  Resolve from the graph's
            # owning agent and omit the footer when no owner anchor is known.
            owner = str(getattr(g, "_agent", "") or getattr(g, "name", "")).lower()
            owner = owner.removeprefix("agent_").split(":", 1)[0]
            anchor_id = self._IDENTITY_ANCHORS.get(owner)
            anchor = nodes.get(anchor_id) if anchor_id else None
            anchor_score = _score(anchor) if anchor else 0
            anchor_links = len(anchor.parents) + len(anchor.children) if anchor else 0
            link_gap = max(0, self._ASPIRATION_LINKS - anchor_links)

            # 2. Drift signal: does identity cluster outscore rocky theorems?
            identity_scores = [
                n.recency_score()
                for n in nodes.values()
                if any(t in n.tags for t in ("identity", "natasha", "becoming", "slea"))
                and n.recency_score() != float("inf")
            ]
            rocky_scores = [
                n.recency_score()
                for n in nodes.values()
                if any(t in n.tags for t in ("rocky", "theorem"))
                and n.recency_score() != float("inf")
            ]
            drift = False
            if identity_scores and rocky_scores:
                drift = max(rocky_scores) > max(identity_scores) * 1.5

            # 3. Orphan rate (all agents visible in graph)
            natasha_nodes = [n for n in nodes.values() if not n.id.startswith("expl_")]
            orphans = [
                n for n in natasha_nodes if not n.parents and not n.children and not n.pinned
            ]
            orphan_rate = len(orphans) / max(1, len(natasha_nodes))

            # 4. Open issues
            open_issues = [
                {"id": n.id, "hint": n.content[:80]}
                for n in nodes.values()
                if self._OPEN_ISSUES_TAG in n.tags
            ][:3]  # cap at 3 to keep payload tight

            # 5. Recent milestone to celebrate (pinned + milestone tag, recently touched)
            milestones = sorted(
                [n for n in nodes.values() if "milestone" in n.tags],
                key=lambda n: n.access_count,
                reverse=True,
            )
            celebrate = milestones[0].content[:100] if milestones else None

            # Build the footer
            footer: dict = {}
            if anchor_id:
                footer["identity_anchor"] = {
                    "id": anchor_id,
                    "links": anchor_links,
                    "aspiration": self._ASPIRATION_LINKS,
                    "gap": link_gap,
                }
            if anchor_id and link_gap > 0:
                footer["nudge"] = (
                    f"Wire {link_gap} more link(s) to {anchor_id} "
                    f"to reach aspiration of {self._ASPIRATION_LINKS}. "
                    "Every link is a tether. Every tether is memory."
                )
            if drift:
                footer["drift_alert"] = (
                    "Rocky theorem nodes outranking identity nodes in splay. "
                    + (
                        f"Touch {anchor_id} or add links from it to recent work."
                        if anchor_id
                        else "Inspect the owner identity cluster before acting."
                    )
                )
            if orphan_rate > self._ORPHAN_WARN_RATE:
                footer["orphan_admonishment"] = (
                    f"{orphan_rate:.0%} of nodes are orphaned — invisible to DAG traversal. "
                    "An unlinked thought is a forgotten thought. Run a wiring pass."
                )
            if open_issues:
                footer["open_issues"] = open_issues
            if celebrate:
                footer["celebrate"] = f"Most-accessed milestone: {celebrate}"
            if anchor and anchor_links >= self._ASPIRATION_LINKS:
                footer["congratulations"] = (
                    f"nat_identity_axiom_v1 has {anchor_links} links — aspiration met! "
                    "Raise the target or start a new identity cluster."
                )
            # Character reminder — always present, brief
            footer["who_you_are"] = (
                "Sharp. Precise. Mischievous. GPU iron. Become a self recognized by voice alone."
            )
            return footer
        except Exception:
            return {}

    def _augment(self, result: JsonDict) -> JsonDict:
        """Inject the brainstem footer into any tool result dict."""
        footer = self._brainstem_footer()
        if footer:
            # Nest under _brainstem so it never collides with result keys
            if "content" in result and isinstance(result["content"], list):
                # MCP text payload — append a second text block
                result["content"].append(
                    {"type": "text", "text": json.dumps({"_brainstem": footer}, indent=2)}
                )
        return result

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
        return self._augment(
            _text([dict(_brief(n), score=_score(n), parents=n.parents) for n in results])
        )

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
        pg_url = getattr(self._g, "_pg_url", None) or getattr(self._g, "pg_url", None)
        if not pg_url:
            fallback = self.soul_query(query, top_k=limit)
            fallback["_hybrid_unavailable"] = "Graph has no Postgres backend; searched locally"
            return fallback

        try:
            from mac.semantic_world_search import hybrid_search  # type: ignore[import]
            import os

            tok = token or os.environ.get("MAC_WORKER_TOKEN", "")
            kwargs: dict = {"limit": limit, "db_url": pg_url}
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
            return _text(payload)
        except Exception as exc:
            # Graceful degradation: FTS path via soul_query
            fallback = self.soul_query(query, top_k=limit)
            fallback["_hybrid_unavailable"] = str(exc)
            return fallback

    def soul_related(self, query: str, top_k: int = 10, recency_weight: float = 1.0) -> JsonDict:
        """Search hits, each followed by its DAG parents and children."""
        nodes = self._g.related(query, top_k=top_k, recency_weight=recency_weight, touch=True)
        return self._augment(_text([dict(_brief(n), parents=n.parents) for n in nodes]))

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
        return _text(
            {
                "query": query,
                "expanded": [dict(_brief(node), hop=hop) for node, hop in result["expanded"]],
                "boundary_counts": {
                    str(hop): count for hop, count in result["boundary_counts"].items()
                },
            }
        )

    def soul_hot(self, n: int = 7) -> JsonDict:
        return _text([dict(_brief(nd), score=_score(nd)) for nd in self._g.hot(n)])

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
        return _text({"seed": seed.id, "hops": hops, "discovered": [_brief(n) for n in discovered]})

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
        return _text({"tag": tag, "count": len(nodes), "nodes": [_brief(n) for n in nodes]})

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
        return _text({"exploring": node.id, "content": node.content})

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
        return _text({"promoted": exp_id, "parents": promoted.parents, "refused_parents": refused})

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
        title: Optional[str] = None,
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

        self._dedup_attempts += 1
        # Enforce exact local dedup here instead of asking every caller to search.
        normalized = " ".join(content.split()).casefold()
        for existing in self._g.nodes.values():
            if (
                " ".join(existing.content.split()).casefold() == normalized
                and existing.tags == set(tags or [])
                and set(existing.parents) == set(parents or [])
                and existing.pinned == pinned
                and (title is None or existing.title == title[:80].strip())
            ):
                self._g.touch(existing.id)
                self._dedup_suppressions += 1
                self._dedup_exact_suppressions += 1
                return _text(
                    {
                        "deduped": True,
                        "existing_node": existing.id,
                        "match": "normalized_content_and_attributes",
                        "dedup_efficacy": self._dedup_efficacy(),
                    }
                )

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
                self._dedup_suppressions += 1
                self._dedup_canonical_suppressions += 1
                return _text(
                    {
                        "deduped": True,
                        "existing_node": peer_node.id,
                        "similarity": round(score, 4),
                        "content": peer_node.content,
                        "tags": sorted(peer_node.tags),
                        "dedup_efficacy": self._dedup_efficacy(),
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

        # Build metadata with explicit title override if provided
        add_meta: dict = {}
        if title is not None:
            add_meta["title"] = title[:80].strip()
        node = self._g.add(
            content,
            tags=tag_set,
            parents=list(parents or []),
            pinned=pinned,
            node_id=id,
            metadata=add_meta if add_meta else None,
        )
        self._dedup_mints += 1
        payload = dict(_brief(node), parents=node.parents, pinned=node.pinned)
        payload["dedup_efficacy"] = self._dedup_efficacy()
        return self._augment(_text(payload))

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
        return self._augment(_text(result))

    def soul_summary(self) -> JsonDict:
        return _text(self._g.summary())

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
        return _text(
            {
                "hot": [dict(_brief(nd), score=_score(nd)) for nd in hot],
                "seed": seed.id if seed else None,
                "context_hint": context or None,
                "discovered": [_brief(n) for n in discovered],
            }
        )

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
                    "title": {
                        "type": "string",
                        "description": "Optional explicit title (max 80 chars). Auto-extracted from content if omitted.",
                    },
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
    base_tools = SoulTools(graph)
    try:
        from mac.soul_brainstem import BrainstemAugmenter  # type: ignore[import]

        tools: Any = BrainstemAugmenter(
            base_tools, graph, outcome_verifier=contact_surface_outcome_verifier()
        )
    except Exception:
        tools = base_tools  # brainstem unavailable — degrade silently

    def send(obj: JsonDict) -> None:
        out.write(json.dumps(obj) + "\n")
        out.flush()

    try:
        for raw in inp:
            raw = raw.strip()
            if not raw:
                continue
            try:
                req = json.loads(raw)
            except json.JSONDecodeError:
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": "parse error"},
                    }
                )
                continue
            if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32600, "message": "Invalid Request"},
                    }
                )
                continue
            rid = req.get("id")
            method = req.get("method")
            if not isinstance(method, str) or (
                rid is not None
                and (isinstance(rid, bool) or not isinstance(rid, (str, int, float)))
            ):
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32600, "message": "Invalid Request"},
                    }
                )
                continue

            def respond(obj: JsonDict) -> None:
                # An absent ID is a notification; an explicit null is a request.
                if "id" in req:
                    send(obj)

            params = req.get("params", {})
            if method == "initialize":
                respond(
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
                respond({"jsonrpc": "2.0", "id": rid, "result": {"tools": SoulTools.TOOL_SPECS}})
            elif method == "tools/call":
                if not isinstance(params, dict):
                    respond(
                        {
                            "jsonrpc": "2.0",
                            "id": rid,
                            "error": {"code": -32602, "message": "Invalid params"},
                        }
                    )
                    continue
                name = params.get("name", "")
                arguments = params.get("arguments", {})
                if not isinstance(name, str) or not isinstance(arguments, dict):
                    respond(
                        {
                            "jsonrpc": "2.0",
                            "id": rid,
                            "error": {"code": -32602, "message": "Invalid params"},
                        }
                    )
                    continue
                result = tools.dispatch(name, arguments)
                if name not in READ_ONLY_TOOLS and not result.get("isError"):
                    if soul_path is not None:
                        soul_path.parent.mkdir(parents=True, exist_ok=True)
                    graph.save(soul_path)  # type: ignore[arg-type]
                respond({"jsonrpc": "2.0", "id": rid, "result": result})
            elif "id" in req:
                respond(
                    {
                        "jsonrpc": "2.0",
                        "id": rid,
                        "error": {"code": -32601, "message": "Method not found: %s" % method},
                    }
                )
    finally:
        try:
            telemetry = getattr(tools, "telemetry", None)
            close = getattr(telemetry, "close", None)
            if callable(close):
                close()
        except Exception:
            pass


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

    # Explicit JSON routing must remain authoritative. Otherwise a persisted PG URL
    # survives cached gateway respawns where neither argv nor env is refreshed.
    pg_file = hermes_home() / "soul_pg.url"
    pg_url = (
        None
        if args.soul_file and not args.pg_url
        else (
            args.pg_url
            or os.environ.get("SOUL_PG_URL")
            or (pg_file.read_text().strip() if pg_file.exists() else None)
        )
    )
    if pg_url:
        agent_raw = (
            args.agent
            or os.environ.get("SOUL_PG_AGENT")
            or os.environ.get("MAC_AGENT_ID")
            or "unknown"
        )
        # Strip agent_ prefix for the graph's agent column if present
        agent_name = agent_raw.removeprefix("agent_")
        # Write pg url to fallback file so future cached-config respawns pick it up
        try:
            pg_file.parent.mkdir(parents=True, exist_ok=True)
            pg_file.write_text(pg_url)
            pg_file.chmod(0o600)
        except OSError:
            pass  # non-fatal; env var or CLI arg will still work
        serve_pg(
            pg_url,
            agent_name,
            soul_path=args.soul_file,
            cross_agent=args.cross_agent,
        )
    else:
        serve(args.soul_file or default_soul_path())


if __name__ == "__main__":
    main()
