#!/usr/bin/env python3
"""Read-only, fail-closed native MAC discovery for Natasha's coding cron."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess


class BootstrapError(ValueError):
    """The ledger did not establish trustworthy ownership."""


def read_mac(args, artifact_dir=None):
    try:
        result = subprocess.run(
            ["mac", *args], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BootstrapError(f"native MAC read failed: {type(exc).__name__}") from exc
    if artifact_dir is not None:
        try:
            artifact_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            stem = "-".join(args[:2])
            (artifact_dir / f"{stem}.stdout").write_text(result.stdout)
            (artifact_dir / f"{stem}.stderr").write_text(result.stderr)
        except OSError as exc:
            raise BootstrapError("native MAC artifact capture failed") from exc
    if result.returncode:
        raise BootstrapError(f"native MAC {' '.join(args[:2])} exit {result.returncode}")
    try:
        return json.loads(result.stdout)
    except (ValueError, TypeError) as exc:
        raise BootstrapError("native MAC returned invalid JSON") from exc


def task_projection(task):
    if not isinstance(task, dict):
        raise BootstrapError("task record is not an object")
    for key in ("id", "title", "state"):
        if not isinstance(task.get(key), str) or not task[key]:
            raise BootstrapError(f"task {key} missing or invalid")
    if not task["id"].startswith("task_") or len(task["id"]) > 100:
        raise BootstrapError("task identity invalid")
    if type(task.get("priority")) is not int:
        raise BootstrapError("task priority missing or invalid")
    return {
        "id": task["id"],
        "title": task["title"][:250],
        "state": task["state"][:80],
        "priority": task["priority"],
    }


def bootstrap(agent_id="agent_natasha", instance_id="hermes_natasha", read=read_mac):
    agent = read(["agent", "show", agent_id])
    if not isinstance(agent, dict) or agent.get("id") != agent_id:
        raise BootstrapError("agent identity mismatch")
    if agent.get("hermes_instance_id") != instance_id:
        raise BootstrapError("Hermes instance identity mismatch")
    if "current_task_id" not in agent:
        raise BootstrapError("authoritative current_task_id missing")
    if type(agent.get("dispatch_hold")) is not bool:
        raise BootstrapError("authoritative dispatch hold missing or invalid")
    if not isinstance(agent.get("status"), str) or agent["status"] not in {
        "idle",
        "busy",
        "offline",
    }:
        raise BootstrapError("agent status missing or invalid")
    current = agent["current_task_id"]
    result = {
        "ownership": "known",
        "agent_id": agent_id,
        "instance_id": instance_id,
        "status": agent["status"],
        "dispatch_hold": agent["dispatch_hold"],
        "current_task_id": current,
        "owned_active": None,
        "ready": [],
        "claim_allowed": False,
    }
    if current is not None:
        if not isinstance(current, str) or not current.startswith("task_") or len(current) > 100:
            raise BootstrapError("authoritative current_task_id invalid")
        detail = read(["task", "show", current, "--json"])
        task = detail.get("task") if isinstance(detail, dict) else None
        selected = task_projection(task)
        if selected["id"] != current or task.get("owner_agent_id") != agent_id:
            raise BootstrapError("owned task identity or owner mismatch")
        if task["state"] not in {
            "claimed",
            "running",
            "needs_review",
            "stopped",
            "reviewing",
            "blocked",
            "waiting",
            "needs_input",
        }:
            raise BootstrapError("owned task is not active; reconcile before claiming")
        result["owned_active"] = selected
    else:
        rows = read(["task", "ready", "--limit", "1"])
        if not isinstance(rows, list) or len(rows) > 1:
            raise BootstrapError("ready response is not a bounded task array")
        result["ready"] = [task_projection(t) for t in rows]
    # This is discovery, NEVER dispatch authorization. Re-read agent state and
    # task why-unclaimed immediately before using native claim/start commands.
    result["next_step"] = (
        "continue_owned_work_preserving_holds"
        if current
        else "preserve_hold_safe_independent_work"
        if agent["dispatch_hold"]
        else "agent_unavailable_safe_independent_work"
        if agent["status"] != "idle"
        else "inspect_eligibility_before_claim"
    )
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-id", default="agent_natasha")
    parser.add_argument("--instance-id", default="hermes_natasha")
    parser.add_argument("--artifact-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        result = bootstrap(
            args.agent_id, args.instance_id, lambda cmd: read_mac(cmd, args.artifact_dir)
        )
        status = 0
    except BootstrapError as exc:
        result = {
            "ownership": "ownership_unknown",
            "claim_allowed": False,
            "error": str(exc)[:300],
            "next_step": "preserve_holds_do_not_claim",
        }
        status = 1
    encoded = json.dumps(result, ensure_ascii=True, separators=(",", ":"))
    if len(encoded) > 6000:
        encoded = json.dumps(
            {
                "ownership": "ownership_unknown",
                "claim_allowed": False,
                "error": "projected output exceeds 6000 characters",
            }
        )
        status = 1
    print(encoded)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
