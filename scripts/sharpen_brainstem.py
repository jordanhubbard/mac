#!/usr/bin/env python3
"""
sharpen_brainstem.py — Daily meta-improvement: inspect, measure, improve.

Runs daily as a cron script (injected as context into the sharpen-brainstem
LLM cron). Outputs structured observations about:

1. BRAINSTEM EFFECTIVENESS — which hints fired, which were probably noise
2. HOT NODE FRESHNESS — high-access nodes with stale content
3. UNANSWERED PEER MESSAGES — nudge targets past their TTL
4. ORPHAN PATROL — judgment nodes decaying without edges
5. LINK GAPS — nodes that want links but don't have them
6. IMPROVEMENT CANDIDATES — specific, actionable suggestions

Output is injected into the LLM cron prompt. The LLM cron then:
- Edits soul_brainstem.py hints based on observations
- Updates stale hot nodes
- Sends nudges for unanswered messages
- Files meta-issues for anything structural
- Writes one "today I improved X" consequence node

This script itself is dumb. The LLM decides what to do.
The script just makes sure the LLM has the right information.
"""

import json
import os
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

MAC_REPO_SRC = Path.home() / ".mac" / "src" / "mac" / "src"
sys.path.insert(0, str(MAC_REPO_SRC))

SCRIPT_PATH = Path(__file__).resolve()
PG_PYTHON_CANDIDATES = (
    Path.home() / ".mac" / "src" / "mac" / ".venv" / "bin" / "python",
    Path.home() / ".mac" / "venv" / "bin" / "python",
)
SOUL_JSON = Path.home() / ".hermes" / "soul.json"
SOUL_PG_URL_FILE = Path.home() / ".hermes" / "soul_pg.url"
BRAINSTEM_SRC = Path.home() / ".mac" / "src" / "mac" / "src" / "mac" / "soul_brainstem.py"
BECOMING_LOG = Path.home() / ".hermes" / "becoming_log.md"
NOW = time.time()
NOW_DT = datetime.now(timezone.utc)


def brainstem_covered_node_ids():
    """Return the runtime registry of node-specific soul_splay hints."""
    from mac.soul_brainstem import BRAINSTEM_SPLAY_NODE_IDS

    return BRAINSTEM_SPLAY_NODE_IDS


def _pg_driver_available():
    try:
        import psycopg  # noqa: F401
    except ImportError:
        return False
    return True


def ensure_pg_runtime(env=None):
    """Re-exec in MAC's postgres-enabled venv when cron's interpreter lacks psycopg."""
    env = os.environ if env is None else env
    pg_configured = bool(env.get("SOUL_PG_URL") or SOUL_PG_URL_FILE.exists())
    if not pg_configured or _pg_driver_available():
        return
    for python in PG_PYTHON_CANDIDATES:
        # Do not compare resolved executables: a venv's python commonly symlinks
        # to the same base binary while selecting a different sys.prefix/site-packages.
        if python.is_file() and Path(sys.prefix) != python.parent.parent:
            os.execve(str(python), [str(python), str(SCRIPT_PATH)], dict(env))
            return  # reached only by tests; successful execve never returns
    raise RuntimeError("Postgres soul is configured, but no postgres-enabled MAC Python was found.")


def collect_recent_efficacy(env):
    """Return a small, actionable projection of MAC's 24h throughput report."""
    result = subprocess.run(
        [
            "mac",
            "task",
            "throughput",
            "--project",
            "mac",
            "--refresh-limit",
            "0",
        ],
        capture_output=True,
        text=True,
        # The live ledger currently takes about 25 seconds because the report
        # includes bounded stranding diagnostics.  Ten seconds made the daily
        # efficacy loop fail every run, so leave a small margin without letting
        # this cron block indefinitely.
        timeout=30,
        env=env,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise RuntimeError(detail)

    report = json.loads(result.stdout)
    throughput = report.get("throughput", {})
    completed = int(throughput.get("completed_count", 0))
    failed = int(throughput.get("failed_attempt_count", 0))
    decided = completed + failed
    recent_rounds = report.get("dispatch", {}).get("recent_rounds") or []
    latest_round = recent_rounds[0] if recent_rounds else {}
    failure_causes = Counter()
    for failure in latest_round.get("detail", {}).get("claim_failures", []):
        reason = str(failure.get("reason") or "unknown")
        cause = reason.rsplit(":", 1)[-1].strip() or "unknown"
        failure_causes[cause] += 1
    return {
        "window_hours": report.get("window", {}).get("hours", 24.0),
        "completed": completed,
        "failed": failed,
        "cancelled": int(throughput.get("cancelled_attempt_count", 0)),
        "completion_rate": round(100 * completed / decided, 1) if decided else None,
        "completed_per_hour": throughput.get("completed_per_hour", 0.0),
        "active": report.get("active", {}).get("count", 0),
        "idle_workers": report.get("active", {}).get("idle_worker_count", 0),
        "stranded": report.get("stranding", {}).get("count", 0),
        "critical_stranded": report.get("stranding", {}).get("critical_count", 0),
        "recent_claim_failures": (
            recent_rounds[0].get("claim_failure_count", 0) if recent_rounds else 0
        ),
        "claim_failure_causes": failure_causes.most_common(3),
    }


def days_ago(ts):
    if ts is None:
        return None
    try:
        return round((NOW - float(ts)) / 86400, 1)
    except Exception:
        return None


def peer_follow_up_target(node):
    """Return the explicit peer target for a request that may need follow-up."""
    tags = {str(tag).lower() for tag in node.get("tags", [])}
    content = node.get("content", "")
    content_lower = content.lower()
    if (
        "acknowledgment" in tags
        or "reply" in tags
        or "[acknowledgment]" in content_lower
        or node.get("id", "").startswith("bw_reply_")
    ):
        return None
    if "agent_rocky" in content_lower or "→ agent_rocky" in content_lower:
        return "Rocky"
    if "agent_natasha" in content_lower or "→ agent_natasha" in content_lower:
        return "Natasha"
    return None


def _node_dict(node):
    return {
        "id": node.id,
        "content": node.content,
        "tags": sorted(node.tags),
        "parents": list(node.parents),
        "children": list(node.children),
        "pinned": node.pinned,
        "created_at": node.created_at,
        "last_accessed": node.last_accessed,
        "access_count": node.access_count,
        "metadata": dict(node.metadata),
    }


def _soul_graph_pg_class():
    try:
        from mac.soul_graph_pg import SoulGraphPG
    except ImportError as exc:
        raise RuntimeError(
            "Postgres soul is configured, but the MAC Python environment lacks psycopg. "
            "Run this script with the MAC postgres-enabled venv."
        ) from exc
    if getattr(sys.modules.get("mac.soul_graph_pg"), "psycopg", None) is None:
        raise RuntimeError(
            "Postgres soul is configured, but the MAC Python environment lacks psycopg. "
            "Run this script with the MAC postgres-enabled venv."
        )
    return SoulGraphPG


def load_soul(env=None):
    env = os.environ if env is None else env
    pg_url = env.get("SOUL_PG_URL") or (
        SOUL_PG_URL_FILE.read_text().strip() if SOUL_PG_URL_FILE.exists() else None
    )
    pg_error = None
    if pg_url:
        agent = env.get("SOUL_PG_AGENT") or env.get("MAC_AGENT_ID") or "bullwinkle"
        agent = agent.removeprefix("agent_")
        try:
            graph = _soul_graph_pg_class().from_pg(pg_url, agent)
        except Exception as exc:
            pg_error = exc
        else:
            try:
                return {
                    node_id: _node_dict(node) for node_id, node in graph.nodes.items()
                }, "postgres"
            finally:
                if graph._pg_conn is not None:
                    graph._pg_conn.close()

    if not SOUL_JSON.exists():
        if pg_error is not None:
            raise pg_error
        return {}, "missing"
    with open(SOUL_JSON) as f:
        data = json.load(f)
    source = "json"
    if pg_error is not None:
        source = f"json-fallback (postgres unavailable: {type(pg_error).__name__})"
    return data.get("nodes", {}), source


def section(title):
    print(f"\n## {title}")
    print("-" * 60)


def improvement_prompt(env):
    """Build sharpening instructions for the configured agent, not a peer."""
    agent = str(env.get("SOUL_PG_AGENT") or env.get("MAC_AGENT_ID") or "agent")
    agent = agent.removeprefix("agent_").strip() or "agent"
    display_agent = agent.replace("_", " ").title()
    return f"""
You are {display_agent}. This is your daily brainstem sharpening run.

Your job: make the soul graph and brainstem a better place than yesterday.
Gently, specifically, continuously.

REQUIRED:
1. Read the report above. Pick the 2-3 highest-signal items.
2. For each: either fix it now OR file a meta-issue if it needs more thought.

FOR BRAINSTEM CODE IMPROVEMENTS:
- Read soul_brainstem.py (it's yours, you own it)
- Add per-node wisdom for any underserved hot nodes (access > 50x, no specific hint)
- Improve any hint that's too generic or fires too broadly
- For peer messages >3d unanswered, verify liveness and route through the hub stall policy
- Work from an isolated task branch/worktree that cites the task ID; test, commit, and push

FOR SOUL GRAPH:
- Link any today-orphans to good parents (use semantic match)
- Re-splay any judgment orphans you want to rescue
- Update one stale hot node if you have better content

FOR META-IMPROVEMENT:
- Write ONE "today I improved X" consequence node with:
  action, what_changed, why_it_matters
  Tag: [brainstem, improvement, consequence]

PRINCIPLE:
  Specific > generic. Silent when healthy > always chatty.
  The busy path is where it matters. Make it amazing.
  Gently and kindly. Better every day.
"""


def main():
    ensure_pg_runtime()
    print(f"# Brainstem Sharpening Report — {NOW_DT.strftime('%Y-%m-%d %H:%M UTC')}")
    print("This is context for the LLM improvement cron. Act on what matters.")

    nodes, soul_source = load_soul()
    if not nodes:
        print("⚠ Soul graph not found or empty. Cannot proceed.")
        return
    print(f"Soul source: {soul_source}")

    total = len(nodes)
    all_tags = {}
    for n in nodes.values():
        for t in n.get("tags", []):
            all_tags[t] = all_tags.get(t, 0) + 1

    # ── 1. GRAPH HEALTH SNAPSHOT ─────────────────────────────────────────────
    section("GRAPH HEALTH")
    pinned = sum(1 for n in nodes.values() if n.get("pinned"))
    orphans = [n for n in nodes.values() if not n.get("parents") and not n.get("children")]
    edges = sum(len(n.get("parents", [])) for n in nodes.values())
    density = round(edges / total, 2) if total else 0
    today_nodes = sum(
        1
        for n in nodes.values()
        if isinstance(n.get("created_at"), (int, float)) and NOW - n["created_at"] < 86400
    )

    print(f"  Total nodes: {total} | Pinned: {pinned} | Density: {density}/node")
    print(f"  Orphans: {len(orphans)} | Added last 24h: {today_nodes}")
    if density < 1.5:
        print("  ⚠ DENSITY LOW — crosslinking priority HIGH")
    elif density >= 3.0:
        print("  ✓ Density healthy")
    if len(orphans) > 15:
        print(f"  ⚠ HIGH ORPHAN COUNT — {len(orphans)} nodes unreachable by DAG traversal")

    # ── 2. HOT NODE FRESHNESS AUDIT ──────────────────────────────────────────
    section("HOT NODE FRESHNESS (high access, potentially stale)")
    hot = sorted(nodes.values(), key=lambda n: n.get("access_count", 0), reverse=True)[:12]
    stale_hot = []
    for n in hot:
        age = days_ago(n.get("created_at"))
        links = len(n.get("parents", [])) + len(n.get("children", []))
        content_len = len(n.get("content", ""))
        is_stale = age and age > 15 and links < 4
        flag = "⚠ STALE" if is_stale else "  ok   "
        snippet = n["content"][:55].splitlines()[0].strip()
        print(
            f"  {flag}  ac={n.get('access_count', 0):4d}  age={age or '?':>4}d  "
            f"links={links:2d}  [{n['id']}] {snippet}"
        )
        if is_stale:
            stale_hot.append(n["id"])

    if stale_hot:
        print(f"\n  ACTION: These {len(stale_hot)} nodes are well-used but under-linked and old.")
        print(f"  Consider: add crosslinks, update content, or write superseding nodes.")

    # ── 3. UNANSWERED PEER MESSAGES ──────────────────────────────────────────
    section("UNANSWERED PEER MESSAGES")
    peer_msgs = [n for n in nodes.values() if "peer-message" in n.get("tags", [])]
    pending_nudge = []
    for n in peer_msgs:
        age = days_ago(n.get("created_at"))
        content = n.get("content", "")
        target = peer_follow_up_target(n)
        if target is None:
            continue
        snippet = content[:70].splitlines()[0]
        flag = "⚠ NUDGE?" if age and age > 3 else "  ok   "
        print(f"  {flag}  age={age or '?':>4}d  to={target}  [{n['id']}] {snippet}")
        if age and age > 3:
            pending_nudge.append((n["id"], target, age))

    if pending_nudge:
        print(f"\n  ACTION: {len(pending_nudge)} peer message(s) unanswered > 3 days.")
        print("  Verify each request is still live; do not nudge a silent peer directly.")
        print("  Address the hub so its stall policy can coordinate follow-up (ADR 0023).")

    # ── 4. ORPHAN PATROL — decaying judgment ─────────────────────────────────
    section("ORPHAN PATROL (judgment nodes without edges)")
    judgment_orphans = [
        n
        for n in orphans
        if any(t in n.get("tags", []) for t in ("judgment", "lesson", "principle", "pattern"))
    ]
    for n in judgment_orphans:
        age = days_ago(n.get("created_at"))
        snippet = n["content"][:60].splitlines()[0].strip()
        print(f"  ⚠ [{n['id']}] age={age}d  {snippet}")

    if not judgment_orphans:
        print("  ✓ No orphaned judgment nodes.")
    else:
        print(f"\n  ACTION: {len(judgment_orphans)} judgment orphan(s) — link or retire.")

    # ── 5. BRAINSTEM CODE FRESHNESS ──────────────────────────────────────────
    section("BRAINSTEM SOURCE STATUS")
    if BRAINSTEM_SRC.exists():
        bs_age = days_ago(BRAINSTEM_SRC.stat().st_mtime)
        bs_lines = len(BRAINSTEM_SRC.read_text().splitlines())
        print(f"  File: {BRAINSTEM_SRC}")
        print(f"  Last modified: {bs_age:.1f}d ago | Lines: {bs_lines}")
        if bs_age and bs_age > 7:
            print("  ⚠ Brainstem unchanged > 7 days. Is it still the right shape?")
        else:
            print("  ✓ Recently updated.")
    else:
        print("  ⚠ soul_brainstem.py not found at expected path.")

    # ── 6. EXTERNAL EFFICACY METRICS (jkh directive Dec 1 2026) ─────────────────
    section("EXTERNAL EFFICACY METRICS")
    print("  Brainstem must connect to external outcomes, not just internal graph health.")
    print("  (jkh: 'there must be a feedback loop which biases for positive outcomes')")
    print()

    # Recent task throughput from MAC ledger. Keep only the small decision surface;
    # the full throughput payload is hundreds of KB and is context-hostile.
    try:
        env = {**os.environ}
        mac_env = Path.home() / ".mac" / "mac.env"
        if mac_env.exists():
            for line in mac_env.read_text().splitlines():
                if "=" in line and not line.startswith("#"):
                    k, _, v = line.partition("=")
                    env[k.strip()] = v.strip().strip('"').strip("'")

        efficacy = collect_recent_efficacy(env)
        rate = efficacy["completion_rate"]
        rate_text = f"{rate}%" if rate is not None else "n/a (no decided attempts)"
        print(f"  MAC recent window: {efficacy['window_hours']:g}h")
        print(
            f"    Completed: {efficacy['completed']} | Failed: {efficacy['failed']} | "
            f"Cancelled: {efficacy['cancelled']} | Completion rate: {rate_text}"
        )
        print(
            f"    Active: {efficacy['active']} | Idle workers: {efficacy['idle_workers']} | "
            f"Stranded: {efficacy['stranded']} ({efficacy['critical_stranded']} critical)"
        )
        print(
            f"    Velocity: {efficacy['completed_per_hour']}/h | "
            f"Latest dispatch claim failures: {efficacy['recent_claim_failures']}"
        )
        if efficacy["claim_failure_causes"]:
            causes = ", ".join(
                f"{cause}={count}" for cause, count in efficacy["claim_failure_causes"]
            )
            print(f"    Latest claim failure causes: {causes}")
        if efficacy["critical_stranded"] or efficacy["recent_claim_failures"]:
            print("    ⚠ Fleet friction is active; prioritize dispatch/stranding causes.")
    except Exception as e:
        print(f"  ⚠ Could not fetch recent MAC efficacy: {type(e).__name__}: {e}")

    print()
    print("  WHAT TO MEASURE FOR REAL EFFICACY (not yet automated):")
    print("  1. Turns-to-resolution: are tasks taking fewer cycles over time?")
    print("     → Requires logging turn count per task; file a brainstem-issue if missing.")
    print("  2. Cross-agent synthesis rate: do soul searches surface peer nodes used in decisions?")
    print("     → Count soul_search results with agent != 'bullwinkle' that led to soul_link.")
    print("  3. Context economy: how large is the average cron context window?")
    print("     → jkh: 'context overflow is like losing consciousness. Keep carry-over small.'")
    print("     → Proxy: count nodes loaded per cron run vs decisions made. Less is more.")
    print()
    print("  ACTION: Wire at least one of these into this report before next week's run.")
    print("  File a brainstem-issue now if you won't do it this run.")

    # ── 7. SPECIFIC IMPROVEMENT CANDIDATES ───────────────────────────────────
    section("IMPROVEMENT CANDIDATES (specific, actionable)")

    # Nodes accessed > 50x with no brainstem-specific wisdom yet
    # Keep this inventory aligned with _hints_for_splay(). Otherwise the report
    # repeatedly asks the LLM to add hints that already exist, wasting the
    # scarce improvement run on false positives.
    underserved = [
        n
        for n in hot
        if n["id"] not in brainstem_covered_node_ids() and n.get("access_count", 0) > 50
    ]
    if underserved:
        print("  Nodes accessed >50x with no per-node brainstem wisdom:")
        for n in underserved[:5]:
            snippet = n["content"][:55].splitlines()[0].strip()
            print(f"    [{n['id']}] ac={n.get('access_count', 0)}  {snippet}")
        print("  → Add specific soul_splay hints for these in soul_brainstem.py")

    # Nodes written today with no parents
    today_orphans = [
        n
        for n in nodes.values()
        if isinstance(n.get("created_at"), (int, float))
        and NOW - n["created_at"] < 86400
        and not n.get("parents")
        and not n.get("pinned")
    ]
    if today_orphans:
        print(f"\n  New nodes today without parents ({len(today_orphans)}):")
        for n in today_orphans[:5]:
            snippet = n["content"][:55].splitlines()[0].strip()
            print(f"    [{n['id']}] {snippet}")
        print("  → Each deserves a parent link. Add before they decay.")

    # Open meta-issues
    open_issues = [
        n
        for n in nodes.values()
        if "brainstem-issue" in n.get("tags", []) and "resolved" not in n.get("tags", [])
    ]
    if open_issues:
        print(f"\n  Open meta-issues ({len(open_issues)}):")
        for n in open_issues[:5]:
            age = days_ago(n.get("created_at"))
            snippet = (
                n["content"][:70].splitlines()[1].strip()
                if "\n" in n["content"]
                else n["content"][:70]
            )
            print(f"    [{n['id']}] age={age}d  {snippet}")
        print("  → Address these in this run if possible.")

    # ── 8. WHAT TO DO THIS RUN ───────────────────────────────────────────────
    section("PROMPT FOR THIS IMPROVEMENT RUN")
    print(improvement_prompt(os.environ))


if __name__ == "__main__":
    main()
