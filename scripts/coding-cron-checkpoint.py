#!/usr/bin/env python3
"""Read-only cron evidence planner; never authorizes skipping a merge gate.

Input JSON: request has context (head, command argv, environment with class and
boolean postgres/pgvector capabilities, peer_request), clean, and optional
escalation (peer, blocker, question). Checkpoint has verification (context,
clean, counts, artifact) and escalations. Records are caller-supplied evidence,
not authenticated attestations. No live configuration or checkpoint is written.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

PEERS = frozenset({"agent_natasha", "agent_rocky", "agent_bullwinkle"})
MAX_OUTPUT = 6000
MAX_INPUT = 1_000_000


def valid_context(value):
    if not isinstance(value, dict):
        return False
    environment = value.get("environment")
    command = value.get("command")
    if not isinstance(environment, dict):
        return False
    capabilities = environment.get("capabilities")
    return (
        isinstance(value.get("head"), str)
        and re.fullmatch(r"[0-9a-f]{40}", value["head"]) is not None
        and isinstance(command, list)
        and bool(command)
        and all(isinstance(part, str) and bool(part) for part in command)
        and isinstance(environment.get("class"), str)
        and bool(environment["class"])
        and isinstance(capabilities, dict)
        and all(type(capabilities.get(k)) is bool for k in ("postgres", "pgvector"))
        and all(isinstance(k, str) and type(v) is bool for k, v in capabilities.items())
        and (not capabilities["pgvector"] or capabilities["postgres"])
        and "peer_request" in value
        and isinstance(value["peer_request"], str)
    )


def valid_escalation(value):
    return (
        isinstance(value, dict)
        and set(value) == {"peer", "blocker", "question"}
        and isinstance(value.get("peer"), str)
        and value["peer"] in PEERS
        and all(
            isinstance(value.get(k), str) and 0 < len(value[k]) <= 2000
            for k in ("blocker", "question")
        )
    )


def worktree_matches(request, repository):
    """Check live HEAD and tracked/untracked changes without refreshing the index."""
    command = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(repository)]
    try:
        head = subprocess.run(
            [*command, "rev-parse", "--verify", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()
        status = subprocess.run(
            [*command, "status", "--porcelain=v1", "--untracked-files=normal"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return False
    return head == request["context"]["head"] and not status


def plan(request, checkpoint, repository=None):
    """Exact-context reuse is advisory; failures and missing data never reuse."""
    result = {
        "schema": "mac.coding_cron_plan.v1",
        "reuse_verification": False,
        "reason": "invalid_request",
        "merge_gate_required": True,
        "dispatch_holds_unchanged": True,
        "escalation": "none",
        "prior_escalations": [],
    }
    if not isinstance(request, dict) or not valid_context(request.get("context")):
        return result
    if not isinstance(checkpoint, dict):
        checkpoint = {}
    context = request["context"]
    records = checkpoint.get("escalations", [])
    if not isinstance(records, list):
        records = []
    # Only confirmed sent requests suppress an unchanged request; pending ones do not.
    sent = [
        r
        for r in records
        if isinstance(r, dict) and r.get("sent") is True and valid_escalation(r.get("request"))
    ]
    for record in sent[-3:]:
        prior = record["request"]
        result["prior_escalations"].append(
            {
                "peer": prior["peer"],
                "blocker": prior["blocker"][:240],
                "question": prior["question"][:240],
            }
        )
    escalation = request.get("escalation")
    if escalation is not None:
        if not valid_escalation(escalation):
            result["escalation"] = "invalid_peer_or_request"
        else:
            duplicate = any(
                r["request"] == escalation and r.get("context") == context for r in sent
            )
            result["escalation"] = "suppress_unchanged" if duplicate else "send"
    if repository is not None and not worktree_matches(request, repository):
        result["reason"] = "live_worktree_mismatch_or_unavailable"
        return result
    verification = checkpoint.get("verification")
    if not isinstance(verification, dict):
        result["reason"] = "missing_verification"
        return result
    if request.get("clean") is not True or verification.get("clean") is not True:
        result["reason"] = "dirty_or_unknown_worktree"
        return result
    previous = verification.get("context")
    if not valid_context(previous) or previous != context:
        result["reason"] = "context_changed"
        return result
    counts = verification.get("counts")
    if (
        not isinstance(counts, dict)
        or set(counts) != {"passed", "failed", "skipped"}
        or any(type(n) is not int or n < 0 for n in counts.values())
    ):
        result["reason"] = "invalid_counts"
        return result
    if counts["failed"] or counts["passed"] == 0:
        result["reason"] = "failed_or_empty_verification"
        return result
    artifact = verification.get("artifact")
    if not isinstance(artifact, str) or not artifact or len(artifact) > 1000:
        result["reason"] = "missing_artifact"
        return result
    result.update(
        reuse_verification=True,
        reason="exact_context",
        counts=counts,
        artifact=artifact,
        database_capabilities=context["environment"]["capabilities"],
        evidence_scope="same_command_and_environment_only",
    )
    return result


def render(result):
    """One complete JSON document, bounded without slicing serialized JSON."""
    output = json.dumps(result, ensure_ascii=False, sort_keys=True)
    if len(output) > MAX_OUTPUT:
        return json.dumps(
            {
                "schema": "mac.coding_cron_plan.v1",
                "reuse_verification": False,
                "reason": "output_too_large",
                "merge_gate_required": True,
                "dispatch_holds_unchanged": True,
            }
        )
    return output


def load(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        raise ValueError("input_too_large")
    return json.loads(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument(
        "--repository",
        type=Path,
        help="Optionally require live clean Git state matching the request HEAD (read-only)",
    )
    args = parser.parse_args()
    try:
        request = load(args.request)
        try:
            checkpoint = load(args.checkpoint)
        except (OSError, ValueError, RecursionError):
            checkpoint = {}
        result = plan(request, checkpoint, args.repository)
    except (OSError, ValueError, RecursionError):
        result = {
            "schema": "mac.coding_cron_plan.v1",
            "reuse_verification": False,
            "reason": "invalid_input",
            "merge_gate_required": True,
            "dispatch_holds_unchanged": True,
        }
    print(render(result))
    return 0 if result["reason"] == "exact_context" else 10


if __name__ == "__main__":
    raise SystemExit(main())
