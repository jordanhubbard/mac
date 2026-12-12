from __future__ import annotations
import argparse, json, os, subprocess, tempfile
from pathlib import Path
from typing import Any, Callable

from mac.mac_paths import mac_home

NOISE = (
    "application/vnd.mac.telemetry",
    "application/vnd.mac.repo-update",
    "application/vnd.mac.artifact-publish",
)


def atomic_write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(value + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def actionable(message: dict[str, Any]) -> bool:
    if str(message.get("content_type") or "").startswith(NOISE):
        return False
    payload = message.get("payload")
    return not (isinstance(payload, dict) and payload.get("kind") == "probe")


def summary(message: dict[str, Any]) -> str:
    sender = str(message.get("sender_agent_id") or "unknown")
    payload = message.get("payload")
    if isinstance(payload, dict):
        text = next(
            (
                str(payload[k])
                for k in ("question", "summary", "message", "body", "content", "status")
                if payload.get(k)
            ),
            json.dumps(payload, sort_keys=True),
        )
    else:
        text = str(payload or message.get("content_type") or "message")
    return sender + ": " + text.replace("\n", " ")[:240]


def default_cursor_path(agent_id: str) -> Path:
    """Return an agent-scoped coding-inbox cursor path."""
    name = agent_id.removeprefix("agent_")
    return mac_home() / "data" / f"{name}-coding" / "agentbus.cursor"


def receive_messages(
    agent_id: str,
    cursor_path: Path,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    max_batches: int = 100,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Drain actionable messages after the durable cursor and return raw records."""
    cursor = cursor_path.read_text(encoding="utf-8").strip() if cursor_path.exists() else ""
    found: list[dict[str, Any]] = []
    for _ in range(max_batches):
        command = [
            "mac",
            "--profile",
            "default",
            "admin",
            "agentbus",
            "wait",
            agent_id,
            "--timeout-seconds",
            "1",
            "--poll-interval-seconds",
            "0.1",
            "--limit",
            str(max(1, limit - len(found))),
        ]
        if cursor:
            command += ["--after-cursor", cursor]
        result = run(command, capture_output=True, text=True, timeout=5, check=False)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "agentbus wait failed")
        response = json.loads(result.stdout)
        next_cursor = str(response.get("next_cursor") or cursor)
        if next_cursor != cursor:
            atomic_write(cursor_path, next_cursor)
            cursor = next_cursor
        messages = response.get("messages") or []
        found += [message for message in messages if actionable(message)]
        if len(found) >= limit:
            break
        if response.get("status") != "message" or not messages:
            break
    return found


def check_inbox(
    agent_id: str,
    cursor_path: Path,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    max_batches: int = 100,
) -> list[str]:
    """Drain actionable messages and return compact human-readable summaries."""
    return [
        summary(message)
        for message in receive_messages(agent_id, cursor_path, run=run, max_batches=max_batches)
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Cursor-aware quiet AgentBus inbox check")
    parser.add_argument("--agent", default="agent_natasha")
    parser.add_argument("--cursor-file", type=Path)
    args = parser.parse_args()
    cursor_file = args.cursor_file or default_cursor_path(args.agent)
    messages = check_inbox(args.agent, cursor_file)
    for message in messages:
        print("INBOX: " + message)
    print(f"Inbox: {len(messages)} actionable new message(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
