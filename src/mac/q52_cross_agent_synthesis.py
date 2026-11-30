"""Q52: Fleet-level compounding experiment -- cross-agent synthesis edge seeder.

The fleet graph has nodes from bullwinkle, natasha, and rocky, but very few
cross-agent edges. Per Rocky's compounding theorem, the fleet as a whole is not
compounding -- it is three parallel silos on shared Postgres.

This module finds soul_nodes that share tags across agents, writes synthesis
nodes that explicitly synthesise content from multiple agents, and links them
with cross-agent edges in both soul_edges and fleet_memory.edges.

CLI::

    python -m mac.q52_cross_agent_synthesis --dry-run      # inspect candidates
    python -m mac.q52_cross_agent_synthesis --seed 20      # write 20 synthesis nodes

"""

from __future__ import annotations

import argparse
import json
import uuid
import sys
from datetime import datetime, timezone
from typing import Any

PG_URL = "postgresql://fleet_agent@100.72.16.110:5432/agent_brain"
SEEDER_AGENT = "agent_bullwinkle"


def _connect(pg_url: str = PG_URL):
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(pg_url, row_factory=dict_row)


def cross_agent_baseline(conn) -> dict[str, Any]:
    """Measure current cross-agent edge density."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT COUNT(*) AS n FROM soul_edges se
            JOIN soul_nodes p ON p.id = se.parent_id
            JOIN soul_nodes c ON c.id = se.child_id
            WHERE p.agent != c.agent
        """)
        soul_cross = cur.fetchone()["n"]

        cur.execute("""
            SELECT COUNT(*) AS n FROM fleet_memory.edges e
            JOIN fleet_memory.nodes fn ON fn.id = e.from_id
            JOIN fleet_memory.nodes tn ON tn.id = e.to_id
            WHERE fn.owner_agent != tn.owner_agent
        """)
        fleet_cross = cur.fetchone()["n"]

        cur.execute("""
            SELECT agent, COUNT(*) AS n FROM soul_nodes GROUP BY agent ORDER BY n DESC
        """)
        per_agent = {row["agent"]: row["n"] for row in cur.fetchall()}

    return {
        "soul_cross_agent_edges": soul_cross,
        "fleet_memory_cross_agent_edges": fleet_cross,
        "per_agent_node_counts": per_agent,
        "total_soul_nodes": sum(per_agent.values()),
    }


def find_synthesis_candidates(conn, limit: int = 50) -> list[dict]:
    """Find pairs of nodes from different agents that share tags.

    Strategy: for each tag that appears in nodes from >= 2 agents, pick
    the highest-scoring node from each of two agents. Return (a, b) pairs.
    This avoids tsquery syntax errors from arbitrary content.
    """
    with conn.cursor() as cur:
        # Tags that appear in nodes from multiple agents (excluding generic ones)
        cur.execute("""
            SELECT
                tag,
                array_agg(DISTINCT agent ORDER BY agent) AS agents,
                COUNT(DISTINCT agent) AS agent_count
            FROM (
                SELECT sn.agent, unnest(sn.tags) AS tag
                FROM soul_nodes sn
                WHERE sn.tags IS NOT NULL AND array_length(sn.tags, 1) > 0
            ) sub
            WHERE tag NOT IN ('fleet', 'identity', 'person', 'task', 'synthesis', 'q52',
                              'cross-agent', 'lesson', 'pattern', 'principle', 'judgment',
                              'environment', 'tool', 'decision', 'failure')
              AND length(tag) > 3
            GROUP BY tag
            HAVING COUNT(DISTINCT agent) >= 2
            ORDER BY agent_count DESC, COUNT(*) DESC
            LIMIT 60
        """)
        tag_rows = cur.fetchall()

        candidates = []
        seen_pairs: set[tuple[str, str]] = set()

        for row in tag_rows:
            tag = row["tag"]
            agents = list(row["agents"])
            if len(agents) < 2:
                continue

            agent_a = agents[0]
            agent_b = agents[1]

            # Best node per agent for this tag
            cur.execute(
                """
                SELECT id, agent, content, tags
                FROM soul_nodes
                WHERE %s = ANY(tags) AND agent = %s
                ORDER BY score DESC NULLS LAST, length(content) DESC
                LIMIT 1
            """,
                (tag, agent_a),
            )
            row_a = cur.fetchone()

            cur.execute(
                """
                SELECT id, agent, content, tags
                FROM soul_nodes
                WHERE %s = ANY(tags) AND agent = %s
                ORDER BY score DESC NULLS LAST, length(content) DESC
                LIMIT 1
            """,
                (tag, agent_b),
            )
            row_b = cur.fetchone()

            if not row_a or not row_b:
                continue
            if row_a["agent"] == row_b["agent"]:
                continue

            pair_key = tuple(sorted([row_a["id"], row_b["id"]]))
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)

            candidates.append(
                {
                    "term": tag,
                    "agents": agents,
                    "node_a": row_a,
                    "node_b": row_b,
                }
            )
            if len(candidates) >= limit:
                break

    return candidates


def write_synthesis_node_and_edges(conn, candidate: dict, dry_run: bool = False) -> str | None:
    """Write a synthesis soul_node that cites two nodes from different agents."""
    node_a = candidate["node_a"]
    node_b = candidate["node_b"]
    term = candidate["term"]

    content_a = node_a["content"][:300].rstrip()
    content_b = node_b["content"][:300].rstrip()
    synthesis_content = (
        f"Q52 SYNTHESIS [{term}]: Fleet convergence across {node_a['agent']} and {node_b['agent']}.\n\n"
        f"[{node_a['agent']}] {content_a}\n\n"
        f"[{node_b['agent']}] {content_b}\n\n"
        f"Synthesis: Both agents independently encode understanding related to '{term}'. "
        f"This cross-agent synthesis node seeds the fleet-level compounding graph by "
        f"making the shared conceptual territory explicit. "
        f"Source nodes: {node_a['id']} ({node_a['agent']}) + {node_b['id']} ({node_b['agent']})."
    )

    new_id = f"q52_synth_{uuid.uuid4().hex[:12]}"
    tags = ["fleet", "synthesis", "q52", "cross-agent", term]
    now = datetime.now(timezone.utc)

    if dry_run:
        print(f"  [dry] would write synthesis node {new_id}")
        print(f"        term={term}, {node_a['agent']} + {node_b['agent']}")
        print(f"        A[{node_a['id']}]: {content_a[:80]}...")
        print(f"        B[{node_b['id']}]: {content_b[:80]}...")
        return None

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO soul_nodes
              (id, content, tags, parents, pinned, score, created_at, updated_at,
               last_accessed, access_count, metadata, agent)
            VALUES (%s, %s, %s, %s, false, 1.0, %s, %s, %s, 0, %s, %s)
            ON CONFLICT (id) DO NOTHING
            RETURNING id
        """,
            (
                new_id,
                synthesis_content,
                tags,
                [node_a["id"], node_b["id"]],
                now,
                now,
                now,
                json.dumps(
                    {
                        "q52": True,
                        "term": term,
                        "source_a": node_a["id"],
                        "agent_a": node_a["agent"],
                        "source_b": node_b["id"],
                        "agent_b": node_b["agent"],
                        "visibility": "fleet",
                    }
                ),
                SEEDER_AGENT,
            ),
        )
        inserted = cur.fetchone()
        if not inserted:
            return None

        # Cross-agent soul_edges: synthesis node -> each source (typed "synthesises")
        for source_id in [node_a["id"], node_b["id"]]:
            cur.execute(
                """
                INSERT INTO soul_edges (parent_id, child_id, relation)
                VALUES (%s, %s, 'converges_with')
                ON CONFLICT DO NOTHING
            """,
                (new_id, source_id),
            )

        # Also seed fleet_memory.edges if the source nodes exist there
        cur.execute(
            """
            SELECT fn.id AS fleet_id, fn.owner_agent
            FROM fleet_memory.nodes fn
            WHERE fn.ext_id IN (%s, %s)
        """,
            (node_a["id"], node_b["id"]),
        )
        fleet_rows = {r["owner_agent"]: r["fleet_id"] for r in cur.fetchall()}

        if len(fleet_rows) >= 2:
            agent_keys = list(fleet_rows.keys())
            id1 = fleet_rows[agent_keys[0]]
            id2 = fleet_rows[agent_keys[1]]
            cur.execute(
                """
                INSERT INTO fleet_memory.edges
                  (from_id, to_id, relation_type, weight, created_by, metadata)
                VALUES (%s, %s, 'cross-agent-synthesis', 1.0, %s, %s)
                ON CONFLICT DO NOTHING
            """,
                (
                    id1,
                    id2,
                    SEEDER_AGENT,
                    json.dumps(
                        {
                            "q52": True,
                            "term": term,
                            "synthesis_node": new_id,
                        }
                    ),
                ),
            )

    conn.commit()
    return new_id


def run_q52(pg_url: str, seed: int, dry_run: bool) -> None:
    with _connect(pg_url) as conn:
        print("=== Q52 Cross-Agent Synthesis Seeder ===")
        baseline = cross_agent_baseline(conn)
        print("BASELINE:")
        print(f"  soul_nodes cross-agent edges: {baseline['soul_cross_agent_edges']}")
        print(f"  fleet_memory cross-agent edges: {baseline['fleet_memory_cross_agent_edges']}")
        print(f"  per-agent nodes: {baseline['per_agent_node_counts']}")
        print()

        candidates = find_synthesis_candidates(conn, limit=seed * 3)
        print(f"Found {len(candidates)} candidate tag-pairs (targeting {seed} synthesis nodes)")
        print()

        written = 0
        for i, cand in enumerate(candidates):
            if written >= seed:
                break
            print(
                f"[{i + 1}] tag='{cand['term']}' "
                f"agents={cand['node_a']['agent']} + {cand['node_b']['agent']}"
            )
            node_id = write_synthesis_node_and_edges(conn, cand, dry_run=dry_run)
            if node_id:
                print(f"  -> wrote {node_id}")
                written += 1
            elif not dry_run:
                print(f"  -> skipped (conflict or no match)")

        print()
        if not dry_run:
            after = cross_agent_baseline(conn)
            delta_soul = after["soul_cross_agent_edges"] - baseline["soul_cross_agent_edges"]
            delta_fleet = (
                after["fleet_memory_cross_agent_edges"] - baseline["fleet_memory_cross_agent_edges"]
            )
            print("AFTER:")
            print(
                f"  soul_nodes cross-agent edges: {after['soul_cross_agent_edges']} (+{delta_soul})"
            )
            print(
                f"  fleet_memory cross-agent edges: {after['fleet_memory_cross_agent_edges']} (+{delta_fleet})"
            )
            print(f"  synthesis nodes written: {written}")
        else:
            print(f"[dry-run] would write up to {min(seed, len(candidates))} nodes")


def main() -> None:
    parser = argparse.ArgumentParser(description="Q52 cross-agent synthesis seeder")
    parser.add_argument("--pg-url", default=PG_URL)
    parser.add_argument(
        "--seed", type=int, default=20, help="Number of synthesis nodes to write (default 20)"
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    run_q52(args.pg_url, args.seed, args.dry_run)


if __name__ == "__main__":
    main()
