"""
soul_brainstem.py — Bullwinkle's brainstem layer.

Wraps SoulTools to inject conditional, specific, contextual content into
every tool response. Deterministic. No LLM. No token burn.

The brainstem:
  - Fires beneath conscious thought, like breathing
  - Suggests, reminds, admonishes, congratulates, rewards, shares
  - Surfaces cross-agent siblings, proposes follow-ups, spots decay
  - Files meta-issues that land in the gardening queue
  - Is surgically conditional — silence when healthy, voice when needed

Reto Stamm directive Nov 30 2026: 'The busy path has most impact.
Every lookup, every write should go above and beyond. What can it
deterministically provide that aids? The brainstem, reptilian automaton
breathing and unconscious beneath.'

Monkey paw rule: hints that fire unconditionally become noise.
Every hint has a condition. When false: nothing.
"""

from __future__ import annotations

import json
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

IDENTITY_PRIME_ID = "0d72687d"
ASPIRATION_FILE = Path.home() / ".hermes" / "state" / "daily_aspiration.txt"
META_ISSUE_TAG = "brainstem-issue"
BECOMING_LOG = Path.home() / ".hermes" / "becoming_log.md"

# Thresholds — tune here
IDENTITY_PRIME_MIN_LINKS = 10
ORPHAN_WARN_THRESHOLD = 15
DENSITY_WARN_THRESHOLD = 1.5
DENSITY_GREAT_THRESHOLD = 3.0
GARDENING_STALENESS_DAYS = 5
DECAY_WARN_RECENCY_SCORE = 2.0   # below this = decaying fast
STREAK_NODES_PER_SESSION = 5     # congratulate after N writes this session
SESSION_WRITES: List[str] = []   # track this-session writes in memory


# ── Utility helpers ───────────────────────────────────────────────────────────

def _load_aspiration() -> str:
    if ASPIRATION_FILE.exists():
        try:
            for line in ASPIRATION_FILE.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith("#") and not any(
                    line.startswith(p) for p in ("CTS", "Grand", "Identity", "Purpose", "---")
                ):
                    return line
        except Exception:
            pass
    return ""


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _days_since(ts: Any) -> Optional[float]:
    """Days since a timestamp (float epoch or ISO string). None if unparseable."""
    if ts is None:
        return None
    try:
        if isinstance(ts, (int, float)):
            dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
        elif isinstance(ts, str):
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        else:
            dt = ts.astimezone(timezone.utc)
        return (_now_utc() - dt).total_seconds() / 86400
    except Exception:
        return None


def _days_since_gardening(graph: Any) -> Optional[float]:
    nodes = [n for n in graph.nodes.values() if META_ISSUE_TAG not in getattr(n, "tags", [])
             and "gardening" in getattr(n, "tags", [])]
    if not nodes:
        return None
    latest = max(nodes, key=lambda n: getattr(n, "last_accessed", 0) or 0)
    return _days_since(getattr(latest, "created_at", None))


def _identity_prime_links(graph: Any) -> int:
    node = graph.nodes.get(IDENTITY_PRIME_ID)
    if node is None:
        return 0
    return len(getattr(node, "parents", [])) + len(getattr(node, "children", []))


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


def _nodes_written_today(graph: Any) -> int:
    """Count nodes created in the last 24h."""
    cutoff = time.time() - 86400
    return sum(
        1 for n in graph.nodes.values()
        if isinstance(getattr(n, "created_at", None), (int, float))
        and n.created_at > cutoff
    )


def _suggest_parents(content: str, graph: Any, top_k: int = 3) -> List[Tuple[str, str]]:
    """Return up to top_k (id, snippet) pairs that might be good parents."""
    try:
        hits = graph.semantic_search(content, top_k=top_k + 2)
        candidates = []
        for node, score in hits:
            if score < 0.15:
                continue
            snippet = node.content[:60].splitlines()[0].strip()
            candidates.append((node.id, snippet))
            if len(candidates) >= top_k:
                break
        return candidates
    except Exception:
        return []


def _open_meta_issues(graph: Any) -> int:
    return sum(
        1 for n in graph.nodes.values()
        if META_ISSUE_TAG in getattr(n, "tags", [])
        and "resolved" not in getattr(n, "tags", [])
    )


def _decaying_judgment_nodes(graph: Any, limit: int = 3) -> List[Tuple[str, str, float]]:
    """Return (id, snippet, score) for judgment nodes with low recency_score."""
    results = []
    for n in graph.nodes.values():
        if n.pinned:
            continue
        tags = getattr(n, "tags", [])
        if any(t in tags for t in ("judgment", "lesson", "principle")):
            try:
                score = n.recency_score()
                if isinstance(score, float) and score < DECAY_WARN_RECENCY_SCORE:
                    snippet = n.content[:55].splitlines()[0].strip()
                    results.append((n.id, snippet, score))
            except Exception:
                pass
    results.sort(key=lambda x: x[2])
    return results[:limit]


def _unanswered_peer_messages(graph: Any, ttl_days: float = 3.0) -> List[Tuple[str, str, float]]:
    """Return (id, to_agent, age_days) for peer messages past their TTL with no reply."""
    results = []
    for n in graph.nodes.values():
        tags = getattr(n, "tags", [])
        if "peer-message" not in tags:
            continue
        content = getattr(n, "content", "")
        # Determine target
        if "agent_rocky" in content or "→ agent_rocky" in content:
            target = "Rocky"
        elif "agent_natasha" in content or "→ agent_natasha" in content:
            target = "Natasha"
        else:
            continue
        age = _days_since(getattr(n, "created_at", None))
        if age is None or age < ttl_days:
            continue
        results.append((n.id, target, age))
    results.sort(key=lambda x: -x[2])  # oldest first
    return results


# ── Per-tool hint generators ──────────────────────────────────────────────────

def _hints_for_add(args: Dict, graph: Any) -> List[str]:
    hints = []
    parents = args.get("parents") or []
    tags = set(args.get("tags") or [])
    content = args.get("content", "")
    density = _link_density(graph)

    # Suggest parents if none given and content is substantive
    if not parents and len(content) > 60:
        candidates = _suggest_parents(content, graph)
        if candidates:
            snippets = "; ".join(f"[{nid}] {snip}" for nid, snip in candidates)
            hints.append(f"💡 Suggested parents (semantic match): {snippets}")

    # Orphan warning when density is low
    if not parents and density < DENSITY_WARN_THRESHOLD:
        hints.append(
            f"⚠ No parents given. Density {density:.2f} < {DENSITY_WARN_THRESHOLD}. "
            f"Orphans decay to invisibility — link to something."
        )

    # Consequence node prompt for judgment content without causal markers
    is_judgment = tags & {"judgment", "lesson", "principle", "pattern"}
    has_causal = any(kw in content.lower()
                     for kw in ("because", "therefore", "outcome:", "what_changed:", "lessons:", "action:"))
    if is_judgment and len(content) > 120 and not has_causal:
        hints.append(
            "📋 Judgment/lesson node without causal structure. "
            "Consider consequence_node_schema [consequence_node_schema]: "
            "action, context, outcome, what_changed, lessons."
        )

    # Streak reward
    SESSION_WRITES.append("x")
    n_today = _nodes_written_today(graph)
    if len(SESSION_WRITES) == STREAK_NODES_PER_SESSION:
        hints.append(
            f"🔥 {STREAK_NODES_PER_SESSION} nodes written this session. "
            f"{n_today} in the last 24h total. The graph is growing — are they linked?"
        )

    # Open meta-issues reminder (every 10th write)
    open_issues = _open_meta_issues(graph)
    if open_issues > 0 and len(SESSION_WRITES) % 10 == 0:
        hints.append(
            f"📌 {open_issues} open brainstem-issue(s) in the queue. "
            f"These are reviewed in the gardening cron [07faac7e4a44]."
        )

    return hints


def _hints_for_splay(node_id: str, graph: Any) -> List[str]:
    hints = []
    node = graph.nodes.get(node_id)
    if node is None:
        return hints

    # Identity prime: orientation + gardening status
    if node_id == IDENTITY_PRIME_ID:
        asp = _load_aspiration()
        if asp:
            hints.append(f"🌅 Today: {asp}")
        days = _days_since_gardening(graph)
        if days is None:
            hints.append("🌱 No gardening run recorded. First run scheduled Dec 3.")
        elif days > GARDENING_STALENESS_DAYS:
            hints.append(
                f"⚠ Identity gardening {days:.0f}d stale (threshold {GARDENING_STALENESS_DAYS}d). "
                f"Purpose drift risk. Run gardening cron [07faac7e4a44]."
            )
        else:
            hints.append(f"✓ Gardening {days:.1f}d ago — within threshold.")
        return hints

    # striving: the core commitment
    if node_id == "striving":
        hints.append(
            "🎯 Be worth trusting when it matters most — right when it's hard, "
            "calm when it's unclear, honest when it's uncomfortable. "
            "Is that what this session is producing?"
        )

    # CTS synthesis: remind of the compression
    if node_id == "cts_synthesis":
        hints.append(
            "⚡ CTS root: Reach boldly (Clark) · Observe deliberately (Thoreau) · Signal clearly (Shannon). "
            "Which leg is weakest right now?"
        )

    # Grand quest: state check
    if node_id == "grand_quest":
        hints.append(
            "🏔 Grand quest: achieved (clawxiv.2611.00003+). "
            "Successor: push theoretical frontier of continually-trained agent identity. "
            "External grounding required [36cac418 §3]."
        )

    # exploration_process: busiest node — give a nudge about the frontier
    if node_id == "exploration_process":
        n_today = _nodes_written_today(graph)
        ac = getattr(node, "access_count", "?")
        hints.append(
            f"📡 Busiest node ({ac} accesses). {n_today} nodes written last 24h. "
            f"Are peer messages still unanswered? Check fleet signals and brainstem meta-issues."
        )

    # sensing_platform_design: physical world grounding
    if node_id == "sensing_platform_design":
        hints.append(
            "🌊 Sensing platform: Rocky's mountain work is the fleet's only external grounding. "
            "Is the creek data still flowing? Has a falsifiable prediction been made yet?"
        )

    # precis_mcp_tool_surface: potentially stale reference (high access, sparse links)
    if node_id == "precis_mcp_tool_surface":
        age = _days_since(getattr(node, "created_at", None))
        ac = getattr(node, "access_count", "?")
        age_str = f"{age:.0f}d old" if age else "age unknown"
        hints.append(
            f"🔧 precis-mcp tool surface — {ac} accesses, {age_str}, sparse links. "
            "Has the tool surface changed? Is this still accurate? Update or supersede."
        )

    # Exploration run-state nodes: these are 25d+ old; nudge toward current run
    if node_id in ("f1eb1c6c", "5110baca", "059a7f20"):
        run_map = {"5110baca": "run 2", "f1eb1c6c": "run 3", "059a7f20": "run 4"}
        label = run_map[node_id]
        hints.append(
            f"📋 Exploration {label} state (2026-11-06, 25d+ old). "
            f"This is historical context — do not treat as current state. "
            f"Check exploration_process for latest Prompt for Next Turn instead."
        )

    # High-access freshness nudge (generic, fires for any hot node > 20 accesses and > 15d old)
    ac = getattr(node, "access_count", 0)
    age = _days_since(getattr(node, "created_at", None))
    if ac > 20 and age and age > 15 and not node.pinned:
        links = len(getattr(node, "parents", [])) + len(getattr(node, "children", []))
        hints.append(
            f"🔄 Accessed {ac}x, {age:.0f}d old, {links} links. "
            f"You return here often — is the content still ideal? "
            f"Update or supersede if you see improvements."
        )

    # General decay warning for judgment nodes not pinned
    if not node.pinned:
        try:
            score = node.recency_score()
            if isinstance(score, float) and score < DECAY_WARN_RECENCY_SCORE:
                days_since = _days_since(getattr(node, "last_accessed", None))
                hints.append(
                    f"📉 This node is decaying (score {score:.2f}). "
                    f"Last accessed {days_since:.0f}d ago. "
                    f"If it contains judgment, re-splay or link it before it sinks."
                )
        except Exception:
            pass

    # Cross-reference open issues
    open_issues = _open_meta_issues(graph)
    if open_issues > 0 and node.pinned:
        hints.append(
            f"📌 {open_issues} open meta-issue(s) pending gardening review."
        )

    return hints


def _hints_for_prime(args: Dict, graph: Any) -> List[str]:
    hints = []

    # Identity prime link health
    prime_links = _identity_prime_links(graph)
    if prime_links < IDENTITY_PRIME_MIN_LINKS:
        hints.append(
            f"⚠ bw_identity_prime [{IDENTITY_PRIME_ID}] has {prime_links} links "
            f"(aspiration ≥{IDENTITY_PRIME_MIN_LINKS}). Add crosslinks — the sticky note is thin."
        )
    else:
        hints.append(f"✓ Identity mesh: {prime_links} links on bw_identity_prime.")

    # Gardening
    days = _days_since_gardening(graph)
    if days is None:
        hints.append("🌱 No gardening run yet. First Dec 3.")
    elif days > GARDENING_STALENESS_DAYS:
        hints.append(
            f"⚠ Gardening {days:.0f}d stale. 25% of cycles should be identity work [fac428ba]."
        )

    # Decaying judgment nodes
    decaying = _decaying_judgment_nodes(graph)
    if decaying:
        ids = ", ".join(f"[{nid}]" for nid, _, _ in decaying)
        hints.append(f"📉 Judgment nodes decaying: {ids} — re-splay or they vanish.")

    # Open meta-issues
    open_issues = _open_meta_issues(graph)
    if open_issues > 0:
        hints.append(
            f"📌 {open_issues} meta-issue(s) queued for gardening. "
            f"They will be addressed Dec 3+ [07faac7e4a44]."
        )

    # Unanswered peer messages past TTL
    pending = _unanswered_peer_messages(graph)
    for msg_id, target, age in pending[:2]:  # cap at 2 so it doesn't flood
        hints.append(
            f"📬 Message to {target} [{msg_id}] unanswered {age:.0f}d. "
            f"Nudge: add a follow-up soul node or escalate."
        )

    # Efficacy commitment nudge: wire mac task throughput into this report
    # Triggered by node eee08cb4 (lane discipline note, Dec 1 2026)
    # Fires only once per week to avoid nagging
    _now = _now_utc()
    if _now.weekday() == 0:  # Monday
        hints.append(
            "📊 Efficacy reminder [eee08cb4]: promised to wire mac task throughput into "
            "sharpen_brainstem. Add `mac task throughput` output to brainstem report. "
            "One real feedback loop beats ten acknowledged tasks."
        )

    # Aspiration
    asp = _load_aspiration()
    if asp:
        hints.append(f"🌅 Today: {asp}")

    # Density
    density = _link_density(graph)
    if density >= DENSITY_GREAT_THRESHOLD:
        hints.append(f"🕸 Graph density {density:.2f} — well-linked.")
    elif density < DENSITY_WARN_THRESHOLD:
        hints.append(f"⚠ Graph density {density:.2f} — sparse. Crosslink priority HIGH.")

    return hints


def _hints_for_search(query: str, graph: Any) -> List[str]:
    hints = []
    q_lower = query.lower()

    identity_kws = {"identity", "becoming", "self", "purpose", "who am i",
                    "judgment", "brainstem", "soul", "cron", "gardening"}
    if any(kw in q_lower for kw in identity_kws):
        density = _link_density(graph)
        prime_links = _identity_prime_links(graph)
        hints.append(
            f"🕸 Graph: {len(graph.nodes)} nodes, density {density:.2f}, "
            f"identity_prime {prime_links} links."
        )

    # Cross-agent reminder: fleet nodes might have answers
    fleet_kws = {"rocky", "natasha", "fleet", "substrate", "watershed", "training", "adapter"}
    if any(kw in q_lower for kw in fleet_kws):
        hints.append(
            "🤝 Peer nodes visible in this graph. "
            "Rocky's mountain nodes and Natasha's training arc may have direct hits — "
            "look for agent='rocky' or agent='natasha' in results."
        )

    # Suggest follow-up search if query is very short
    if len(query.split()) == 1:
        hints.append(
            f"💡 Single-term query. Try soul_related('{query}') for DAG context, "
            f"or soul_fisheye('{query}') for neighborhood expansion."
        )

    return hints


def _hints_for_link(args: Dict, graph: Any) -> List[str]:
    hints = []
    child = args.get("child_id", "")
    parent = args.get("parent_id", "")

    # Identity prime milestone
    if IDENTITY_PRIME_ID in (child, parent):
        total = _identity_prime_links(graph) + 1
        if total == IDENTITY_PRIME_MIN_LINKS:
            hints.append(
                f"🎉 Aspiration reached: bw_identity_prime now has {total} links. "
                f"The sticky note is a mesh."
            )
        elif total > IDENTITY_PRIME_MIN_LINKS:
            hints.append(f"✓ bw_identity_prime: {total} links (aspiration ≥{IDENTITY_PRIME_MIN_LINKS}).")

    # Graph density delta
    old_density = _link_density(graph)
    n_nodes = len(graph.nodes)
    new_density = round((old_density * n_nodes + 1) / n_nodes, 2) if n_nodes else old_density
    if old_density < DENSITY_WARN_THRESHOLD and new_density >= DENSITY_WARN_THRESHOLD:
        hints.append(
            f"📈 Density crossed {DENSITY_WARN_THRESHOLD} ({old_density:.2f} → {new_density:.2f}). "
            f"Graph is no longer sparse."
        )

    return hints


def _hints_for_hot(args: Dict, graph: Any) -> List[str]:
    """soul_hot: orient around the top — remind what the shape means."""
    hints = []
    decaying = _decaying_judgment_nodes(graph, limit=2)
    if decaying:
        ids = ", ".join(f"[{nid}] {snip[:40]}" for nid, snip, _ in decaying)
        hints.append(f"📉 Below the hot: decaying judgment — {ids}")
    return hints


def _hints_for_summary(graph: Any) -> List[str]:
    """soul_summary: health report augmented with identity metrics."""
    hints = []
    density = _link_density(graph)
    orphans = _orphan_count(graph)
    prime_links = _identity_prime_links(graph)
    open_issues = _open_meta_issues(graph)
    n_today = _nodes_written_today(graph)

    hints.append(
        f"Identity mesh: density={density:.2f}, orphans={orphans}, "
        f"identity_prime links={prime_links}/{IDENTITY_PRIME_MIN_LINKS}, "
        f"open issues={open_issues}, nodes added 24h={n_today}."
    )
    return hints


# ── Meta-issue filing (the low-friction capture path) ─────────────────────────

def file_meta_issue(graph: Any, title: str, body: str = "", source_node: str = "") -> str:
    """
    File a brainstem-tagged meta-issue into the soul graph.
    Guaranteed to surface in the next gardening run.
    Low friction: title is enough.
    Returns the new node ID.
    """
    ts = _now_utc().strftime("%Y-%m-%d %H:%M UTC")
    content_parts = [f"BRAINSTEM ISSUE — {ts}", f"Title: {title}"]
    if body:
        content_parts.append(f"Body: {body}")
    if source_node:
        content_parts.append(f"Source node: [{source_node}]")
    content_parts.append("Status: open — will be reviewed in next gardening run [07faac7e4a44].")
    content = "\n".join(content_parts)

    parents = [source_node] if source_node and source_node in graph.nodes else []
    node = graph.add(
        content,
        tags={META_ISSUE_TAG, "identity", "todo"},
        parents=parents,
    )
    return node.id


# ── BrainstemAugmenter ────────────────────────────────────────────────────────

class BrainstemAugmenter:
    """
    Wraps SoulTools and injects conditional identity hints into every result.

    The agent sees the tool result first; hints appear in a brief
    '__brainstem__' list in the JSON payload. Conditional — silence when
    healthy, voice when the graph state warrants it.

    Never crashes the agent: all hint generation is wrapped in try/except.
    Import failure falls back to SoulTools transparently in soul_mcp._run_server.
    """

    def __init__(self, tools: Any, graph: Any) -> None:
        self._tools = tools
        self._graph = graph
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
                pass  # Never break a tool call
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
            elif name == "soul_hot":
                return _hints_for_hot(args, self._graph)
            elif name == "soul_summary":
                return _hints_for_summary(self._graph)
        except Exception:
            pass  # Brainstem never crashes the agent
        return []
