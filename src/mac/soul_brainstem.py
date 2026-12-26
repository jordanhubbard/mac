"""
soul_brainstem.py — deterministic soul-graph brainstem layer.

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

import atexit
import hashlib
import json
import math
import os
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from mac.mac_paths import hermes_home

IDENTITY_PRIME_ID = "0d72687d"  # Backward-compatible Bullwinkle seed ID.
IDENTITY_PRIME_IDS = {
    "bullwinkle": IDENTITY_PRIME_ID,
    "natasha": "nat_identity_axiom_v1",
}
BRAINSTEM_SPLAY_NODE_IDS = frozenset(
    {
        "striving",
        "cts_synthesis",
        "grand_quest",
        "0413b14b",
        "exploration_process",
        "5110baca",
        "f1eb1c6c",
        "059a7f20",
        "fleet_brain_db",
        "196cbd60",
        "bw_state_run222_20261121",
        "hyperbolic_vs_cartesian_topology",
        "sensing_platform_design",
        "precis_mcp_tool_surface",
        *IDENTITY_PRIME_IDS.values(),
    }
)
ASPIRATION_FILE = hermes_home() / "state" / "daily_aspiration.txt"
META_ISSUE_TAG = "brainstem-issue"
BECOMING_LOG = hermes_home() / "becoming_log.md"

# Thresholds — tune here
IDENTITY_PRIME_MIN_LINKS = 10
ORPHAN_WARN_THRESHOLD = 15
DENSITY_WARN_THRESHOLD = 1.5
DENSITY_GREAT_THRESHOLD = 3.0
GARDENING_STALENESS_DAYS = 5
DECAY_WARN_RECENCY_SCORE = 2.0  # below this = decaying fast
STREAK_NODES_PER_SESSION = 5  # congratulate after N writes this session
SESSION_WRITES: List[str] = []  # track this-session writes in memory

TELEMETRY_SCHEMA = "mac.brainstem.telemetry.v1"
DIAGNOSTICS_SCHEMA = "mac.brainstem.diagnostics.v1"
TELEMETRY_WINDOW_DAYS = 7
TELEMETRY_MAX_EVENTS = 2048
TELEMETRY_FLUSH_BATCH = 16
TELEMETRY_FLUSH_SECONDS = 60.0


def _iso_utc(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z")


class BrainstemTelemetry:
    """Bounded process buffer with optional batched fleet-Postgres persistence."""

    _KINDS = frozenset(
        {
            "hint_emitted",
            "hint_suppressed_duplicate",
            "soul_link_succeeded",
            "intervention_used",
            "intervention_withheld",
            "experiment_assigned",
            "outcome_observed",
        }
    )
    _CREATE_TABLE_SQL = """CREATE TABLE IF NOT EXISTS mac_brainstem_events (
        observed_at timestamptz NOT NULL, agent text NOT NULL,
        kind text NOT NULL, hint_chars integer NOT NULL DEFAULT 0,
        hint_tokens_approx integer NOT NULL DEFAULT 0,
        payload jsonb NOT NULL DEFAULT '{}'::jsonb)"""
    _CREATE_INDEX_SQL = (
        "CREATE INDEX IF NOT EXISTS idx_mac_brainstem_events_observed "
        "ON mac_brainstem_events (observed_at, agent)"
    )

    def __init__(
        self,
        *,
        agent: str = "",
        graph: Any = None,
        max_events: int = TELEMETRY_MAX_EVENTS,
        flush_batch: int = TELEMETRY_FLUSH_BATCH,
        flush_seconds: float = TELEMETRY_FLUSH_SECONDS,
        clock: Any = time.time,
        monotonic: Any = time.monotonic,
    ) -> None:
        graph_agent = str(getattr(graph, "_agent", "") or "").strip()
        env_agent = str(
            os.environ.get("MAC_AGENT_ID") or os.environ.get("HERMES_AGENT_NAME") or ""
        ).strip()
        self.agent = str(agent or graph_agent or env_agent or "unknown")
        self._graph = graph
        self._events: Any = deque(maxlen=max(1, int(max_events)))
        self._pending: List[Dict[str, Any]] = []
        self._flush_batch = max(1, int(flush_batch))
        self._flush_seconds = max(1.0, float(flush_seconds))
        self._clock = clock
        self._monotonic = monotonic
        self._last_flush = monotonic()
        self._lock = threading.Lock()
        self._table_ready = False
        self._exit_flush = self.flush
        atexit.register(self._exit_flush)

    def close(self) -> None:
        """Flush a short-lived MCP process and release its exit hook, never raising."""
        try:
            self.flush()
        except Exception:
            pass
        try:
            atexit.unregister(self._exit_flush)
        except Exception:
            pass

    def record(self, kind: str, *, timestamp: Optional[float] = None, **detail: Any) -> None:
        """Record O(1) in memory; persist only in bounded batches, never raising."""
        try:
            if kind not in self._KINDS:
                return
            ts = float(self._clock() if timestamp is None else timestamp)
            chars = max(0, int(detail.get("hint_chars") or 0))
            event = {
                "timestamp": _iso_utc(ts),
                "timestamp_epoch": ts,
                "agent": self.agent,
                "kind": kind,
                "hint_chars": chars,
                "hint_tokens_approx": (chars + 3) // 4,
                **{
                    key: value
                    for key, value in detail.items()
                    if key != "hint_chars"
                    and key
                    in {
                        "schema",
                        "assignment_id",
                        "episode_id",
                        "task_id",
                        "arm",
                        "assigned",
                        "intervention_id",
                        "outcome",
                        "metric",
                        "value",
                        "evidence_id",
                    }
                },
            }
            with self._lock:
                self._events.append(event)
                self._pending.append(event)
                due = (
                    len(self._pending) >= self._flush_batch
                    or self._monotonic() - self._last_flush >= self._flush_seconds
                )
            if due:
                self.flush()
        except Exception:
            pass

    def events(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(event) for event in self._events]

    def _connection(self) -> Any:
        connect = getattr(self._graph, "_connect", None)
        return connect() if callable(connect) else None

    def flush(self) -> None:
        """Write one batch and rotate old fleet rows; restore the batch on failure."""
        conn = None
        with self._lock:
            if not self._pending:
                return
            batch, self._pending = self._pending, []
        try:
            conn = self._connection()
            if conn is None:
                with self._lock:
                    self._pending = (batch + self._pending)[-self._events.maxlen :]
                return
            self._write_batch(conn, batch, ensure_table=not self._table_ready)
        except Exception:
            if not self._table_ready:
                try:
                    # Production fleet roles can write the operator-provisioned table but
                    # cannot run CREATE TABLE. Retry DML on a fresh transaction before
                    # treating the batch as unavailable.
                    conn = self._connection()
                    if conn is not None:
                        self._write_batch(conn, batch, ensure_table=False)
                        return
                except Exception:
                    pass
            with self._lock:
                self._pending = (batch + self._pending)[-self._events.maxlen :]

    def _write_batch(self, conn: Any, batch: List[Dict[str, Any]], *, ensure_table: bool) -> None:
        with conn.transaction():
            with conn.cursor() as cur:
                if ensure_table:
                    cur.execute(self._CREATE_TABLE_SQL)
                    cur.execute(
                        "ALTER TABLE mac_brainstem_events ADD COLUMN IF NOT EXISTS "
                        "payload jsonb NOT NULL DEFAULT '{}'::jsonb"
                    )
                    cur.execute(self._CREATE_INDEX_SQL)
                cur.executemany(
                    "INSERT INTO mac_brainstem_events "
                    "(observed_at, agent, kind, hint_chars, hint_tokens_approx, payload) "
                    "VALUES (%s, %s, %s, %s, %s, %s::jsonb)",
                    [
                        (
                            event["timestamp"],
                            event["agent"],
                            event["kind"],
                            event["hint_chars"],
                            event["hint_tokens_approx"],
                            json.dumps(event),
                        )
                        for event in batch
                    ],
                )
                cur.execute(
                    "DELETE FROM mac_brainstem_events WHERE observed_at < now() - interval '7 days'"
                )
        self._table_ready = True
        self._last_flush = self._monotonic()

    @staticmethod
    def _empty_counts() -> Dict[str, int]:
        return {
            "hint_emitted": 0,
            "hint_suppressed_duplicate": 0,
            "hint_chars": 0,
            "hint_tokens_approx": 0,
            "soul_link_succeeded": 0,
            "intervention_used": 0,
            "intervention_withheld": 0,
            "experiment_assigned": 0,
            "outcome_observed": 0,
        }

    def summary(
        self, *, days: int = TELEMETRY_WINDOW_DAYS, now: Optional[float] = None
    ) -> Dict[str, Any]:
        """Return stable fleet totals for an exact UTC window, falling back to memory."""
        end = float(self._clock() if now is None else now)
        window_days = max(1, int(days))
        start = end - window_days * 86400
        self.flush()
        rows: Optional[List[Tuple[Any, ...]]] = None
        try:
            conn = self._connection()
            if conn is not None:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT agent, kind, COUNT(*), COALESCE(SUM(hint_chars), 0), "
                            "COALESCE(SUM(hint_tokens_approx), 0) FROM mac_brainstem_events "
                            "WHERE observed_at >= %s AND observed_at <= %s "
                            "GROUP BY agent, kind ORDER BY agent, kind",
                            (_iso_utc(start), _iso_utc(end)),
                        )
                        rows = list(cur.fetchall())
        except Exception:
            rows = None
        if rows is None:
            counts = Counter()
            for event in self.events():
                if start <= event["timestamp_epoch"] <= end:
                    counts[(event["agent"], event["kind"])] += 1
                    counts[(event["agent"], "hint_chars")] += event["hint_chars"]
                    counts[(event["agent"], "hint_tokens_approx")] += event["hint_tokens_approx"]
            agents = sorted({key[0] for key in counts})
            by_agent = {
                agent: {key: int(counts[(agent, key)]) for key in self._empty_counts()}
                for agent in agents
            }
        else:
            by_agent: Dict[str, Dict[str, int]] = {}
            for agent, kind, count, chars, tokens in rows:
                target = by_agent.setdefault(str(agent), self._empty_counts())
                target[str(kind)] = target.get(str(kind), 0) + int(count)
                target["hint_chars"] += int(chars)
                target["hint_tokens_approx"] += int(tokens)
            by_agent = {agent: by_agent[agent] for agent in sorted(by_agent)}
        totals = self._empty_counts()
        for values in by_agent.values():
            for key in totals:
                totals[key] += values[key]
        return {
            "schema": TELEMETRY_SCHEMA,
            "source": "postgres" if rows is not None else "process_buffer",
            "window_days": window_days,
            "window_end": _iso_utc(end),
            "window_start": _iso_utc(start),
            "totals": totals,
            "agents": by_agent,
        }


# ── Utility helpers ───────────────────────────────────────────────────────────


def _load_aspiration() -> str:
    if ASPIRATION_FILE.exists():
        try:
            for line in ASPIRATION_FILE.read_text().splitlines():
                line = line.strip()
                if (
                    line
                    and not line.startswith("#")
                    and not any(
                        line.startswith(p) for p in ("CTS", "Grand", "Identity", "Purpose", "---")
                    )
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
    nodes = [
        n
        for n in graph.nodes.values()
        if META_ISSUE_TAG not in getattr(n, "tags", []) and "gardening" in getattr(n, "tags", [])
    ]
    if not nodes:
        return None
    latest = max(nodes, key=lambda n: getattr(n, "last_accessed", 0) or 0)
    return _days_since(getattr(latest, "created_at", None))


def _graph_agent(graph: Any) -> str:
    """Return the graph owner without borrowing another agent identity."""
    return (
        str(
            getattr(graph, "_agent", "")
            or getattr(graph, "name", "")
            or os.environ.get("SOUL_PG_AGENT", "")
            or os.environ.get("MAC_AGENT_ID", "")
        )
        .removeprefix("agent_")
        .strip()
        .lower()
    )


def _identity_prime_id(graph: Any) -> Optional[str]:
    """Resolve this graph identity anchor; never fall back to a peer anchor."""
    agent = _graph_agent(graph)
    configured = IDENTITY_PRIME_IDS.get(agent)
    if configured:
        return configured
    if IDENTITY_PRIME_ID in graph.nodes:
        return IDENTITY_PRIME_ID
    candidates = [
        node.id
        for node in graph.nodes.values()
        if getattr(node, "pinned", False)
        and "identity" in getattr(node, "tags", [])
        and (not agent or agent in getattr(node, "tags", []) or agent in node.content.lower())
    ]
    return sorted(candidates)[0] if len(candidates) == 1 else None


def _identity_prime_links(graph: Any) -> int:
    node_id = _identity_prime_id(graph)
    node = graph.nodes.get(node_id) if node_id else None
    if node is None:
        return 0
    return len(getattr(node, "parents", [])) + len(getattr(node, "children", []))


def _orphan_count(graph: Any) -> int:
    return sum(
        1
        for n in graph.nodes.values()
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
        1
        for n in graph.nodes.values()
        if isinstance(getattr(n, "created_at", None), (int, float)) and n.created_at > cutoff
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
        1
        for n in graph.nodes.values()
        if META_ISSUE_TAG in getattr(n, "tags", []) and "resolved" not in getattr(n, "tags", [])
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
        content_lower = content.lower()
        # Replies and acknowledgments are evidence that a conversation advanced,
        # not requests awaiting an answer. Older producers encode this either as
        # a tag or inline bracket metadata.
        if "acknowledgment" in tags or "reply" in tags or "[acknowledgment]" in content_lower:
            continue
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
    has_causal = any(
        kw in content.lower()
        for kw in ("because", "therefore", "outcome:", "what_changed:", "lessons:", "action:")
    )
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
    if node_id == _identity_prime_id(graph):
        asp = _load_aspiration()
        if asp:
            hints.append(f"🌅 Today: {asp}")
        days = _days_since_gardening(graph)
        if days is None:
            hints.append("🌱 No gardening run recorded. Run the configured identity-gardening job.")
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

    # Original publication quest: historical goal text, achieved milestone needs live proof.
    if node_id == "0413b14b":
        hints.append(
            "📚 This is the original publication quest, not a current blocker. "
            "Before reporting status, verify the published milestone against live evidence "
            "(clawXiv URLs and current publication records), then choose a successor frontier."
        )

    # exploration_process: busiest node — orient from live evidence, not a dated frontier
    if node_id == "exploration_process":
        n_today = _nodes_written_today(graph)
        ac = getattr(node, "access_count", "?")
        hints.append(
            f"📡 Busiest node ({ac} accesses). {n_today} nodes written last 24h. "
            "Before following its Prompt for Next Turn, verify the claimed frontier against "
            "the task ledger, recent peer nodes, and external outcome evidence."
        )

    # These frequently accessed records are valuable history, but each can
    # mislead if interpreted as a description of the currently deployed fleet.
    if node_id == "fleet_brain_db":
        hints.append(
            "🗄 Historical infrastructure plan, not a live schema inventory. "
            "Verify the target database and current migrations before acting: soul_nodes live "
            "in hub agent_brain, while operational fleet_brain is local to Bullwinkle."
        )

    if node_id == "bw_state_run222_20261121":
        hints.append(
            "📚 Run 222 is a historical milestone, not a current state pointer. "
            "Do not continue its publication queue or reuse its paper count; consult the newest "
            "decision/evidence nodes and verify external outcomes first."
        )

    if node_id == "196cbd60":
        hints.append(
            "📜 Chronicle entry 1 is a founding narrative. Separate aspiration from deployment: "
            "verify every claimed substrate, service, and cross-agent behavior against live state."
        )

    if node_id == "hyperbolic_vs_cartesian_topology":
        hints.append(
            "📐 This is a conceptual two-layer model, not evidence that hyperbolic embeddings or "
            "a physical twin join are deployed. Check current code and database rows before citing "
            "implementation status."
        )

    # Old exploration run-state nodes are evidence, not current instructions.
    if node_id in ("5110baca", "f1eb1c6c", "059a7f20"):
        run_map = {"5110baca": "run 2", "f1eb1c6c": "run 3", "059a7f20": "run 4"}
        hints.append(
            f"📋 Exploration {run_map[node_id]} state is historical evidence. "
            "Do not execute its next-turn prompt as current; compare it with exploration_process "
            "and live fleet state first."
        )

    # Infrastructure plan: useful orientation, but the database has evolved since this snapshot.
    if node_id == "fleet_brain_db":
        hints.append(
            "🗄 Infrastructure plan, not live schema. Verify current tables, migrations, "
            "task throughput, and release health before treating any listed target as present."
        )

    # Chronicle: preserves the thesis, not current implementation status.
    if node_id == "196cbd60":
        hints.append(
            "📜 This chronicle is a design narrative. Preserve its physical/semantic bridge, "
            "but verify every claimed component and outcome against live fleet evidence."
        )

    # Run 222 state pointer: explicitly stale operational state.
    if node_id == "bw_state_run222_20261121":
        hints.append(
            "🕰 Historical state pointer from Run 222. Do not execute its weather, training, "
            "paper-count, or next-turn claims; load current canonical state instead."
        )

    # Geometry synthesis: conceptual architecture until measured in the deployed substrate.
    if node_id == "hyperbolic_vs_cartesian_topology":
        hints.append(
            "📐 Treat the two-layer geometry as a design hypothesis, not demonstrated efficacy. "
            "Ask what deployed retrieval or physical-world measurement falsifies it."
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
        age_str = f"{age:.0f}d old" if age is not None else "age unknown"
        hints.append(
            f"🔧 precis-mcp tool surface — {ac} accesses, {age_str}, sparse links. "
            "Has the tool surface changed? Is this still accurate? Update or supersede."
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
        hints.append(f"📌 {open_issues} open meta-issue(s) pending gardening review.")

    return hints


def _hints_for_prime(args: Dict, graph: Any) -> List[str]:
    hints = []

    # Identity prime link health
    prime_id = _identity_prime_id(graph)
    prime_links = _identity_prime_links(graph)
    if prime_id is None:
        hints.append(
            "⚠ No identity prime is configured for this agent graph; identity links cannot be measured."
        )
    elif prime_id not in graph.nodes:
        hints.append(
            f"⚠ Identity prime [{prime_id}] is missing from this graph; "
            "verify the configured anchor and graph backend before adding crosslinks."
        )
    elif prime_links < IDENTITY_PRIME_MIN_LINKS:
        hints.append(
            f"⚠ Identity prime [{prime_id}] has {prime_links} links "
            f"(aspiration ≥{IDENTITY_PRIME_MIN_LINKS}). Add crosslinks — the sticky note is thin."
        )
    else:
        hints.append(f"✓ Identity mesh: {prime_links} links on [{prime_id}].")

    # Gardening
    days = _days_since_gardening(graph)
    if days is None:
        hints.append("🌱 No gardening run yet. Run the configured identity-gardening job.")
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
            f"They are queued for the gardening job [07faac7e4a44]."
        )

    # Unanswered peer messages past TTL
    pending = _unanswered_peer_messages(graph)
    for msg_id, target, age in pending[:2]:  # cap at 2 so it doesn't flood
        hints.append(
            f"📬 Message to {target} [{msg_id}] unanswered {age:.0f}d. "
            "Do not nudge the silent peer directly; verify whether the request is still live, "
            "then address the hub so its stall policy can coordinate follow-up."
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

    identity_kws = {
        "identity",
        "becoming",
        "self",
        "purpose",
        "who am i",
        "judgment",
        "brainstem",
        "soul",
        "cron",
        "gardening",
    }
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
    prime_id = _identity_prime_id(graph)
    if prime_id and prime_id in (child, parent):
        total = _identity_prime_links(graph) + 1
        if total == IDENTITY_PRIME_MIN_LINKS:
            hints.append(
                f"🎉 Aspiration reached: identity prime [{prime_id}] now has {total} links. "
                f"The sticky note is a mesh."
            )
        elif total > IDENTITY_PRIME_MIN_LINKS:
            hints.append(
                f"✓ Identity prime [{prime_id}]: {total} links (aspiration ≥{IDENTITY_PRIME_MIN_LINKS})."
            )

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


def _hints_for_discover(args: Dict, graph: Any) -> List[str]:
    """soul_discover: walk DAG children — hint if node is a leaf or depth is very shallow."""
    hints = []
    node_id = args.get("node_id", "")
    depth = int(args.get("depth", 2))
    if node_id and node_id in graph.nodes:
        node = graph.nodes[node_id]
        child_count = len(getattr(node, "children", []))
        if child_count == 0:
            hints.append(
                f"🍃 Node [{node_id}] is a leaf — no children to discover. "
                "Consider soul_ancestors() to walk upward, or soul_related() for lateral search."
            )
        elif depth < 2:
            hints.append(
                f"💡 Depth={depth} may miss grandchildren of [{node_id}] "
                f"({child_count} direct children visible). Try depth=3 for richer traversal."
            )
    return hints


def _hints_for_ancestors(args: Dict, graph: Any) -> List[str]:
    """soul_ancestors: walk upward — hint if node is already a root."""
    hints = []
    node_id = args.get("node_id", "")
    if node_id and node_id in graph.nodes:
        node = graph.nodes[node_id]
        parent_count = len(getattr(node, "parents", []))
        if parent_count == 0:
            hints.append(
                f"📍 Node [{node_id}] has no parents — it is a root/orphan. "
                "If unintentional, link it: soul_link(parent_id=<hub>, child_id='{nid}').".format(
                    nid=node_id
                )
            )
    return hints


def _hints_for_path(args: Dict, graph: Any) -> List[str]:
    """soul_path: shortest path between nodes — sanity check both ends exist."""
    hints = []
    from_id = args.get("from_id", "")
    to_id = args.get("to_id", "")
    missing = [nid for nid in (from_id, to_id) if nid and nid not in graph.nodes]
    if missing:
        hints.append(
            f"⚠ Node(s) {missing} not in local graph. Path search may return empty. "
            "Verify IDs with soul_splay() first."
        )
    elif from_id and from_id == to_id:
        hints.append("💡 from_id == to_id — path to self is trivially empty.")
    return hints


def _hints_for_by_tag(args: Dict, graph: Any) -> List[str]:
    """soul_by_tag: nodes with a tag — hint if tag looks misspelled or is very broad."""
    hints = []
    tag = args.get("tag", "").lower()
    # Broad tags that return hundreds of nodes
    noisy_tags = {"fleet", "identity", "pattern", "task", "lesson"}
    if tag in noisy_tags:
        hints.append(
            f"📋 Tag '{tag}' is high-cardinality. Consider adding a second filter "
            "or slicing results (the tool returns most-recent-first)."
        )
    # Detect probable misspellings of common tags
    known_tags = {
        "fleet",
        "identity",
        "person",
        "task",
        "pattern",
        "lesson",
        "tool",
        "environment",
        "failure",
        "decision",
        "principle",
        "judgment",
        "todo",
        "inbox",
        "contradiction",
        "exploration",
        "consequence",
    }
    if tag and tag not in known_tags:
        candidates = [t for t in known_tags if t.startswith(tag[:3])]
        if candidates:
            hints.append(
                f"💡 Tag '{tag}' not in standard taxonomy. Did you mean: {candidates}? "
                "New tags are fine — just making sure."
            )
    return hints


def _hints_for_pin(args: Dict, graph: Any) -> List[str]:
    """soul_pin: pinning an axiom — remind about linking and axiom count."""
    hints = []
    node_id = args.get("node_id", "")
    # Count current axioms (pinned nodes)
    pinned_count = sum(1 for n in graph.nodes.values() if getattr(n, "pinned", False))
    hints.append(
        f"📌 Pinning [{node_id}]. Axiom count will be ~{pinned_count + 1}. "
        "Pinned nodes never decay — pin sparingly. "
        "Make sure it has at least one typed edge (soul_link) so it's reachable."
    )
    return hints


def _hints_for_unpin(args: Dict, graph: Any) -> List[str]:
    """soul_unpin: removing axiom status — warn about decay."""
    hints = []
    node_id = args.get("node_id", "")
    if node_id and node_id in graph.nodes:
        node = graph.nodes[node_id]
        link_count = len(getattr(node, "parents", [])) + len(getattr(node, "children", []))
        if link_count < 2:
            hints.append(
                f"⚠ Node [{node_id}] has only {link_count} link(s). "
                "After unpinning it will decay rapidly if not accessed. "
                "Add cross-links before unpinning if the content matters."
            )
        else:
            hints.append(
                f"✓ Node [{node_id}] has {link_count} links — decay will be slow. "
                "Unpin proceeds safely."
            )
    return hints


def _hints_for_explore(args: Dict, graph: Any) -> List[str]:
    """soul_explore: hypothesis in exploration branch — lifecycle reminder."""
    hints = []
    hints.append(
        "🔬 Exploration node created. Lifecycle: validate empirically, then soul_promote() "
        "to graduate into core graph. If disproven, let it decay — do not promote."
    )
    # Count how many exploration nodes exist
    explore_count = sum(
        1 for n in graph.nodes.values() if "exploration" in getattr(n, "tags", set())
    )
    if explore_count > 10:
        hints.append(
            f"📊 {explore_count} exploration nodes in graph. "
            "Review and promote or prune: stale hypotheses that never graduated are noise."
        )
    return hints


def _hints_for_promote(args: Dict, graph: Any) -> List[str]:
    """soul_promote: graduating hypothesis to core — check it has evidence links."""
    hints = []
    node_id = args.get("node_id", "")
    if node_id and node_id in graph.nodes:
        node = graph.nodes[node_id]
        link_count = len(getattr(node, "parents", [])) + len(getattr(node, "children", []))
        if link_count < 2:
            hints.append(
                f"⚠ Promoting [{node_id}] with only {link_count} link(s). "
                "A promoted node with no evidence links is an assertion, not a finding. "
                "Add at least one 'corroborates' or 'instance_of' edge before promoting."
            )
        else:
            hints.append(
                f"🎓 Promoting [{node_id}] ({link_count} links). "
                "Remember to tag it with the domain it refines (e.g. 'principle', 'lesson')."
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

    def __init__(
        self,
        tools: Any,
        graph: Any,
        *,
        hint_ttl_seconds: float = 300.0,
        monotonic: Any = time.monotonic,
        telemetry: Optional[BrainstemTelemetry] = None,
        experiment_unit_id: Optional[str] = None,
        outcome_verifier: Any = None,
    ) -> None:
        self._tools = tools
        self._graph = graph
        self.TOOL_SPECS = getattr(tools, "TOOL_SPECS", [])
        self._hint_ttl_seconds = max(0.0, float(hint_ttl_seconds))
        self._monotonic = monotonic
        self._recent_hint_payloads: Dict[Tuple[str, ...], float] = {}
        self._recent_result_queries: Dict[Tuple[str, ...], str] = {}
        self._pending_recommendation: Optional[Dict[str, Any]] = None
        self._outcome_verifier = outcome_verifier
        self._experiment_unit_id = str(
            experiment_unit_id
            or os.environ.get("MAC_TASK_ID")
            or os.environ.get("HERMES_SESSION_ID")
            or f"process-{os.getpid()}"
        )
        self._hint_generation_failures = 0
        self.telemetry = telemetry or BrainstemTelemetry(graph=graph)

    @staticmethod
    def _intervention_id(message: str) -> str:
        return "bst_" + hashlib.sha256(message.encode("utf-8")).hexdigest()[:12]

    @staticmethod
    def _holdout_percent() -> int:
        try:
            return max(0, min(100, int(os.environ.get("MAC_CONTACT_SURFACE_HOLDOUT_PERCENT", "0"))))
        except ValueError:
            return 0

    @classmethod
    def _holdout(cls, experiment_unit_id: str) -> bool:
        """Assign one replayable arm per episode, independent of tool or query content."""
        percent = cls._holdout_percent()
        if not percent:
            return False
        digest = hashlib.sha256(f"contact-surface-v1:{experiment_unit_id}".encode()).digest()
        return int.from_bytes(digest[:8], "big") % 100 < percent

    def _experiment(self, context: Any = None) -> Dict[str, Any]:
        supplied = context if isinstance(context, dict) else {}
        episode_id = str(supplied.get("episode_id") or self._experiment_unit_id)
        task_id = str(supplied.get("task_id") or os.environ.get("MAC_TASK_ID") or "")
        holdout = self._holdout(episode_id)
        assignment_id = (
            "csa_" + hashlib.sha256(f"contact-surface-v1:{episode_id}".encode()).hexdigest()[:12]
        )
        return {
            "schema": "mac.contact-surface-experiment.v1",
            "assignment_id": assignment_id,
            "episode_id": episode_id,
            "task_id": task_id or None,
            "arm": "control" if holdout else "treatment",
            "assigned": True,
        }

    def _expand_query(
        self, name: str, args: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], Optional[Dict]]:
        # Preserve the caller's primary query. soul_query already has a
        # secondary hint channel for broadening recall transparently.
        if name != "soul_query":
            return args, None
        original = str(args.get("query") or "").strip()
        if not original or len(original.split()) > 3 or args.get("hint"):
            return args, None
        agent = str(getattr(self._graph, "_agent", "") or "").strip().lower()
        if not agent:
            return args, None
        effective = f"{original} {agent} identity voice character"
        expanded = dict(args)
        expanded["hint"] = effective
        return expanded, {"original": original, "effective": effective}

    def _annotate_items(self, payload: Any) -> None:
        now = time.time()
        for item in self._payload_items(payload):
            node_id = str(item.get("id") or "")
            node = getattr(self._graph, "nodes", {}).get(node_id)
            if node is None:
                continue
            created = getattr(node, "created_at", now)
            if not isinstance(created, (int, float)):
                try:
                    created = datetime.fromisoformat(
                        str(created).replace("Z", "+00:00")
                    ).timestamp()
                except (TypeError, ValueError):
                    created = now
            contact: Dict[str, Any] = {
                "source_node": node_id,
                "freshness": "historical" if now - float(created) > 30 * 86400 else "recent",
                "provenance": list(getattr(node, "parents", []) or []),
            }
            for child_id in list(getattr(node, "children", []) or []):
                child = getattr(self._graph, "nodes", {}).get(child_id)
                if child and child.metadata.get("parent_rels", {}).get(node_id) == "contradicts":
                    contact["contradiction"] = {
                        "id": child.id,
                        "content": child.content[:240],
                    }
                    break
            if "contradiction" not in contact:
                for parent_id in list(getattr(node, "parents", []) or []):
                    parent = getattr(self._graph, "nodes", {}).get(parent_id)
                    relation = node.metadata.get("parent_rels", {}).get(parent_id)
                    if parent and relation == "contradicts":
                        contact["contradiction"] = {
                            "id": parent.id,
                            "content": parent.content[:240],
                        }
                        break
            item["_contact"] = contact

    @staticmethod
    def _recommendation(name: str, args: Dict[str, Any], hints: List[str]) -> Optional[Dict]:
        query = str(args.get("query") or "").strip()
        if query and any("retrieval loop" in hint.lower() for hint in hints):
            return {
                "tool": "soul_fisheye",
                "arguments": {"query": query, "top_k": 5, "expand_hops": 1},
                "reason": "A different query returned the same ordered nodes; expand the graph neighborhood.",
            }
        return None

    def diagnostics(self) -> Dict[str, Any]:
        """Return bounded local counters without adding noise to normal tool results."""
        return {
            "schema": DIAGNOSTICS_SCHEMA,
            "hint_generation_failures": self._hint_generation_failures,
        }

    def _suppress_repeated_hints(self, hints: List[str]) -> List[str]:
        """Emit an unchanged payload once per process TTL window."""
        if not hints or self._hint_ttl_seconds <= 0:
            return hints
        now = self._monotonic()
        payload = tuple(hints)
        last_emitted = self._recent_hint_payloads.get(payload)
        if last_emitted is not None and now - last_emitted < self._hint_ttl_seconds:
            self.telemetry.record(
                "hint_suppressed_duplicate", hint_chars=sum(len(hint) for hint in hints)
            )
            return []
        self._recent_hint_payloads[payload] = now
        expired_before = now - self._hint_ttl_seconds
        self._recent_hint_payloads = {
            key: emitted_at
            for key, emitted_at in self._recent_hint_payloads.items()
            if emitted_at >= expired_before
        }
        return hints

    @staticmethod
    def _payload_items(payload: Any) -> List[Dict[str, Any]]:
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if isinstance(payload, dict):
            for key in ("results", "nodes", "items"):
                value = payload.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
        return []

    def _result_hints(self, name: str, args: Dict, payload: Any) -> List[str]:
        """Detect narrow retrieval only when the requested operation did not ask for it."""
        items = self._payload_items(payload)
        if len(items) < 3:
            return []
        hints: List[str] = []
        query = str(args.get("query") or "").strip().lower()
        request_context = " ".join(
            str(args.get(key) or "").strip().lower() for key in ("query", "hint", "tag", "seed_id")
        ).strip()
        tags = [
            str(tag).lower()
            for item in items
            for tag in (item.get("tags") if isinstance(item.get("tags"), list) else []) or []
        ]
        dominant = Counter(tags).most_common(1)
        explicit_homogeneity = name == "soul_by_tag"
        pinned_hot = name == "soul_hot" and all(item.get("score") == "pinned" for item in items)
        if dominant and not explicit_homogeneity and not pinned_hot:
            tag, count = dominant[0]
            request_mentions_tag = bool(request_context) and tag.replace(
                "-", " "
            ) in request_context.replace("-", " ")
            if count == len(items) and not request_mentions_tag:
                hints.append(
                    f"⚠ Homogeneous retrieval: all {len(items)} results share tag '{tag}', "
                    "but the query did not request that domain. Broaden or contrast the search."
                )
        ids = tuple(str(item.get("id") or "") for item in items if item.get("id"))
        if name in ("soul_search", "soul_query", "soul_related", "soul_fisheye") and query and ids:
            previous_query = self._recent_result_queries.get(ids)
            if previous_query and previous_query != query:
                hints.append(
                    "⚠ Retrieval loop: a different query returned the same ordered nodes. "
                    "Try a tag, DAG traversal, or a more discriminating query."
                )
            self._recent_result_queries[ids] = query
            if len(self._recent_result_queries) > 64:
                self._recent_result_queries = dict(list(self._recent_result_queries.items())[-64:])
        return hints

    @staticmethod
    def _successful_link(result: Dict, payload: Any) -> bool:
        if result.get("isError"):
            return False
        return isinstance(payload, dict) and bool(payload.get("linked"))

    def telemetry_summary(self, *, days: int = TELEMETRY_WINDOW_DAYS) -> Dict[str, Any]:
        """Public deterministic fleet summary for Rocky, Natasha, and Bullwinkle."""
        now = time.time()
        stable_window_end = now - (now % 86400) + 86400
        return self.telemetry.summary(days=days, now=stable_window_end)

    @staticmethod
    def _external_outcome(value: Any, experiment: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Validate a caller-observed result; tool success alone is never efficacy."""
        if not isinstance(value, dict):
            return None
        metric = value.get("metric")
        task_id = value.get("task_id")
        evidence_id = value.get("evidence_id")
        if metric not in {
            "accepted_task_evidence",
            "turns_to_resolution",
            "retrieval_to_decision",
        }:
            return None
        if not all(isinstance(item, str) and item.strip() for item in (task_id, evidence_id)):
            return None
        observed = value.get("value")
        if isinstance(observed, (dict, list)) or observed is None:
            return None
        intervention_id = value.get("intervention_id")
        if intervention_id is not None and not isinstance(intervention_id, str):
            return None
        return {
            **experiment,
            "task_id": task_id.strip(),
            "intervention_id": intervention_id.strip() if intervention_id else None,
            "metric": metric,
            "value": observed,
            "evidence_id": evidence_id.strip(),
        }

    def dispatch(self, name: str, args: Dict) -> Dict:
        original_args = dict(args)
        experiment_context = original_args.pop("__contact_surface_experiment__", None)
        external_outcome_input = original_args.pop("__contact_surface_outcome__", None)
        experiment = self._experiment(experiment_context)
        holdout = experiment["arm"] == "control"
        self.telemetry.record("experiment_assigned", **experiment)
        if holdout:
            effective_args, query_expansion = original_args, None
        else:
            effective_args, query_expansion = self._expand_query(name, original_args)
        expected = self._pending_recommendation
        follows_recommendation = bool(
            expected
            and expected.get("_assignment_id") == experiment["assignment_id"]
            and name == expected["tool"]
            and all(original_args.get(key) == value for key, value in expected["arguments"].items())
        )
        result = self._tools.dispatch(name, effective_args)
        # Failed tool content is diagnostic text, not a successful JSON payload.
        # Preserve it verbatim and do not recommend follow-up retrieval on failure.
        if result.get("isError"):
            return result
        payload: Any = None
        try:
            payload = json.loads(result["content"][0]["text"])
            if not holdout:
                self._annotate_items(payload)
        except Exception:
            pass
        observed_outcome = self._external_outcome(external_outcome_input, experiment)
        if observed_outcome is not None:
            task_matches = observed_outcome["task_id"] == experiment.get("task_id")
            intervention_matches = (
                experiment["arm"] == "control" and observed_outcome.get("intervention_id") is None
            ) or (
                experiment["arm"] == "treatment"
                and observed_outcome.get("intervention_id")
                and any(
                    event.get("kind") == "intervention_used"
                    and event.get("assignment_id") == experiment["assignment_id"]
                    and event.get("intervention_id") == observed_outcome["intervention_id"]
                    for event in self.telemetry.events()
                )
            )
            if not (task_matches and intervention_matches and callable(self._outcome_verifier)):
                observed_outcome = None
            else:
                try:
                    observed_outcome = self._outcome_verifier(observed_outcome, experiment)
                except Exception:
                    observed_outcome = None
        if follows_recommendation and not result.get("isError"):
            intervention_id = str(expected.get("intervention_id") or "")
            self.telemetry.record(
                "intervention_used",
                **experiment,
                intervention_id=intervention_id or None,
            )
            self._pending_recommendation = None
        if observed_outcome is not None:
            self.telemetry.record("outcome_observed", **observed_outcome)
        if name == "soul_summary":
            try:
                if isinstance(payload, dict):
                    payload = {**payload, "brainstem_telemetry_7d": self.telemetry_summary()}
                else:
                    payload = {
                        "result": payload,
                        "brainstem_telemetry_7d": self.telemetry_summary(),
                    }
            except Exception:
                pass
        try:
            generated = self._get_hints(name, effective_args) + self._result_hints(
                name, original_args, payload
            )
            hints = self._suppress_repeated_hints(generated)
        except Exception:
            self._hint_generation_failures += 1
            hints = []  # Never let brainstem crash the agent
        if holdout:
            self.telemetry.record(
                "intervention_withheld", hint_chars=sum(len(hint) for hint in hints)
            )
            hints = []
        try:
            if name == "soul_link" and self._successful_link(result, payload):
                self.telemetry.record("soul_link_succeeded")
        except Exception:
            pass
        try:
            contact: Dict[str, Any] = {
                "schema": "mac.contact-surface.v1",
                "experiment": experiment,
                "interventions": [
                    {
                        "id": self._intervention_id(hint),
                        "message": hint,
                        "evidence": {"source": "live_graph", "freshness": "live"},
                    }
                    for hint in hints
                ],
            }
            recommendation = self._recommendation(name, original_args, hints)
            if recommendation:
                intervention_id = self._intervention_id("\n".join(hints))
                recommendation = {**recommendation, "intervention_id": intervention_id}
                contact["recommended_next_call"] = recommendation
                self._pending_recommendation = {
                    **recommendation,
                    "_assignment_id": experiment["assignment_id"],
                }
            if query_expansion:
                contact["query"] = query_expansion
            if observed_outcome:
                contact["outcome"] = observed_outcome
            expose_contact = bool(
                hints
                or recommendation
                or query_expansion
                or observed_outcome
                or self._holdout_percent()
            )
            if isinstance(payload, dict):
                augmented: Any = {**payload}
            elif not expose_contact:
                augmented = payload
            else:
                augmented = {"result": payload}
            if hints:
                augmented["__brainstem__"] = hints
                self.telemetry.record("hint_emitted", hint_chars=sum(len(hint) for hint in hints))
            if expose_contact:
                augmented["__contact_surface__"] = contact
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
            elif name == "soul_discover":
                return _hints_for_discover(args, self._graph)
            elif name == "soul_ancestors":
                return _hints_for_ancestors(args, self._graph)
            elif name == "soul_path":
                return _hints_for_path(args, self._graph)
            elif name == "soul_by_tag":
                return _hints_for_by_tag(args, self._graph)
            elif name == "soul_pin":
                return _hints_for_pin(args, self._graph)
            elif name == "soul_unpin":
                return _hints_for_unpin(args, self._graph)
            elif name == "soul_explore":
                return _hints_for_explore(args, self._graph)
            elif name == "soul_promote":
                return _hints_for_promote(args, self._graph)
        except Exception:
            pass  # Brainstem never crashes the agent
        return []
