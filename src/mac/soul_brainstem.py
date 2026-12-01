"""
soul_brainstem.py — Bullwinkle's brainstem layer.

Wraps SoulTools to inject conditional, specific, contextual hints into
every tool response. The hints are:
  - Deterministic (no LLM)
  - Conditional on actual graph state (not always-on noise)
  - Brief (one line each, prepended as a brainstem: section)
  - Specific to the tool being called

Like breathing: fires beneath conscious thought. The agent reads results
and the brainstem annotations arrive with them, orienting without demanding.

Usage in soul_mcp._run_server:
    from mac.soul_brainstem import BrainstemAugmenter
    tools = BrainstemAugmenter(SoulTools(graph), graph)

Monkey paw caution: hints that fire unconditionally become noise.
Every hint has a condition. When the condition is false, nothing appears.
"""

from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

IDENTITY_PRIME_ID = "0d72687d"
PURPOSE_ALLOC_ID = "fac428ba"
ASPIRATION_FILE = Path.home() / ".hermes" / "state" / "daily_aspiration.txt"
BECOMING_LOG = Path.home() / ".hermes" / "becoming_log.md"

# Thresholds — tune here, not buried in logic
IDENTITY_PRIME_MIN_LINKS = 10
ORPHAN_WARN_THRESHOLD = 15
DENSITY_WARN_THRESHOLD = 1.5
GARDENING_STALENESS_DAYS = 5


def _load_aspiration() -> str:
    """Read today's aspiration if available. Empty string if not."""
    if ASPIRATION_FILE.exists():
        try:
            text = ASPIRATION_FILE.read_text()
            # Extract just the question line (second non-empty line)
            for line in text.splitlines():
                line = line.strip()
                if line and not line.startswith("#") and not line.startswith("CTS") and not line.startswith("Grand") and not line.startswith("Identity") and not line.startswith("Purpose"):
                    return line
        except Exception:
            pass
    return ""


def _days_since_gardening(graph: Any) -> Optional[float]:
    """Days since last gardening-tagged node was written. None if never."""
    gardening_nodes = [
        n for n in graph.nodes.values()
        if hasattr(n, "tags") and "gardening" in n.tags
    ]
    if not gardening_nodes:
        return None
    latest = max(gardening_nodes, key=lambda n: getattr(n, "created_at", ""))
    created = getattr(latest, "created_at", None)
    if not created:
        return None
    try:
        if isinstance(created, str):
            dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
        else:
            dt = created
        delta = datetime.now(timezone.utc) - dt.astimezone(timezone.utc)
        return delta.total_seconds() / 86400
    except Exception:
        return None


def _identity_prime_links(graph: Any) -> int:
    """Count total links touching bw_identity_prime."""
    node = graph.nodes.get(IDENTITY_PRIME_ID)
    if node is None:
        return 0
    parents = getattr(node, "parents", [])
    children = getattr(node, "children", [])
    return len(parents) + len(children)


def _orphan_count(graph: Any) -> int:
    return sum(
        1 for n in graph.nodes.values()
        if not getattr(n, "parents", []) and not getattr(n, "children", [])
    )


def _link_density(graph: Any) -> float:
    total = len(graph.nodes)
    if total == 0:
        return 0.0
    edges = sum(len(getattr(n, "parents", [])) for n in graph.nodes.values())
    return round(edges / total, 2)


def _hints_for_add(args: Dict, graph: Any) -> List[str]:
    """Hints injected when soul_add is called."""
    hints = []
    parents = args.get("parents") or []
    tags = args.get("tags") or []

    # Sparse addition warning
    if len(parents) == 0:
        density = _link_density(graph)
        if density < DENSITY_WARN_THRESHOLD:
            hints.append(
                f"⚠ Adding orphan node (no parents). Graph density {density:.2f} < {DENSITY_WARN_THRESHOLD}. "
                f"Consider linking to an existing node — orphans decay to invisibility."
            )

    # Consequence node prompt: if adding a lesson/pattern/judgment with no consequence-node structure
    is_judgment = any(t in tags for t in ["judgment", "lesson", "principle", "pattern"])
    content = args.get("content", "")
    has_causal = any(kw in content.lower() for kw in ["because", "therefore", "outcome:", "what_changed:", "lessons:"])
    if is_judgment and len(content) > 100 and not has_causal:
        hints.append(
            "💡 This node has judgment/lesson tags. If it records a causal outcome, "
            "use the consequence_node_schema [consequence_node_schema] format for maximum retrieval value."
        )

    # Identity prime link reminder on identity nodes
    if any(t in tags for t in ["identity", "soul", "principle"]):
        prime_links = _identity_prime_links(graph)
        if prime_links >= IDENTITY_PRIME_MIN_LINKS:
            hints.append(
                f"✓ bw_identity_prime [{IDENTITY_PRIME_ID}] has {prime_links} links — aspiration met."
            )

    return hints


def _hints_for_splay(node_id: str, graph: Any) -> List[str]:
    """Hints injected when soul_splay is called."""
    hints = []

    if node_id == IDENTITY_PRIME_ID:
        asp = _load_aspiration()
        if asp:
            hints.append(f"Today's aspiration: {asp}")
        days = _days_since_gardening(graph)
        if days is None:
            hints.append("🌱 No gardening run recorded yet. First run scheduled Dec 3.")
        elif days > GARDENING_STALENESS_DAYS:
            hints.append(
                f"⚠ Last gardening was {days:.0f} days ago (threshold: {GARDENING_STALENESS_DAYS}d). "
                f"Identity drift risk. Run bullwinkle-identity-gardening [07faac7e4a44]."
            )

    return hints


def _hints_for_prime(args: Dict, graph: Any) -> List[str]:
    """Hints injected at session start (soul_prime)."""
    hints = []

    prime_links = _identity_prime_links(graph)
    if prime_links < IDENTITY_PRIME_MIN_LINKS:
        hints.append(
            f"⚠ bw_identity_prime [{IDENTITY_PRIME_ID}] has only {prime_links} links "
            f"(aspiration: ≥{IDENTITY_PRIME_MIN_LINKS}). Add crosslinks before task work."
        )

    days = _days_since_gardening(graph)
    if days is not None and days > GARDENING_STALENESS_DAYS:
        hints.append(
            f"⚠ Identity gardening stale ({days:.0f}d). Purpose allocation [fac428ba]: "
            f"25% of cycles should be identity work."
        )

    orphans = _orphan_count(graph)
    if orphans > ORPHAN_WARN_THRESHOLD:
        hints.append(
            f"⚠ {orphans} orphaned nodes (no edges). Some may contain judgment decaying "
            f"toward invisibility. Address in next gardening run."
        )

    asp = _load_aspiration()
    if asp:
        hints.append(f"Today: {asp}")

    return hints


def _hints_for_search(query: str, graph: Any) -> List[str]:
    """Hints injected on search when query touches identity territory."""
    hints = []
    identity_keywords = {"identity", "becoming", "self", "purpose", "who am i", "judgment", "brainstem"}
    if any(kw in query.lower() for kw in identity_keywords):
        density = _link_density(graph)
        hints.append(
            f"Graph density: {density:.2f} edges/node. "
            f"bw_identity_prime [{IDENTITY_PRIME_ID}] links: {_identity_prime_links(graph)}."
        )
    return hints


def _hints_for_link(args: Dict, graph: Any) -> List[str]:
    """Hints when a link is added — celebrate if it touches identity prime."""
    hints = []
    child = args.get("child_id", "")
    parent = args.get("parent_id", "")
    if IDENTITY_PRIME_ID in (child, parent):
        total = _identity_prime_links(graph) + 1  # +1 for the link being added now
        if total >= IDENTITY_PRIME_MIN_LINKS:
            hints.append(f"✓ bw_identity_prime now has {total} links — aspiration met.")
    return hints


class BrainstemAugmenter:
    """
    Wraps SoulTools and injects conditional identity hints into every result.

    The agent sees the tool result first; hints appear in a brief
    '--- brainstem ---' section appended to it. Conditional: hints only
    fire when the graph state warrants them. Never unconditional noise.
    """

    def __init__(self, tools: Any, graph: Any) -> None:
        self._tools = tools
        self._graph = graph
        # Pass through TOOL_SPECS so _run_server validation still works
        self.TOOL_SPECS = getattr(tools, "TOOL_SPECS", [])

    def dispatch(self, name: str, args: Dict) -> Dict:
        result = self._tools.dispatch(name, args)
        hints = self._get_hints(name, args)
        if hints and "content" in result:
            try:
                payload = json.loads(result["content"][0]["text"])
                if isinstance(payload, dict):
                    augmented = {"__brainstem__": hints, **payload}
                else:
                    augmented = {"__brainstem__": hints, "result": payload}
                result["content"][0]["text"] = json.dumps(augmented)
            except Exception:
                # Never break a tool call. If augmentation fails, return unmodified.
                pass
        return result

    def _get_hints(self, name: str, args: Dict) -> List[str]:
        try:
            if name == "soul_add":
                return _hints_for_add(args, self._graph)
            elif name == "soul_splay":
                return _hints_for_splay(args.get("node_id", ""), self._graph)
            elif name == "soul_prime":
                return _hints_for_prime(args, self._graph)
            elif name in ("soul_search", "soul_query", "soul_related", "soul_fisheye"):
                return _hints_for_search(args.get("query", ""), self._graph)
            elif name == "soul_link":
                return _hints_for_link(args, self._graph)
        except Exception:
            pass  # Brainstem never crashes the agent
        return []
