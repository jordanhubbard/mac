#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys

REQUIRED_TOOLS = {"world4d_checkin", "world4d_receive_signals"}


def request(process: subprocess.Popen[str], request_id: int, method: str, params: dict) -> dict:
    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(
        json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}) + "\n"
    )
    process.stdin.flush()
    line = process.stdout.readline()
    if not line:
        raise RuntimeError("MCP transport closed before replying")
    reply = json.loads(line)
    if "error" in reply:
        raise RuntimeError(f"MCP request {method} failed: {reply['error']}")
    return reply["result"]


def tool_text(result: dict) -> object:
    content = result.get("content", [])
    if not content or content[0].get("type") != "text":
        raise RuntimeError("MCP tool returned no text content")
    return json.loads(content[0]["text"])


def probe(command: list[str]) -> dict:
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        initialized = request(process, 1, "initialize", {})
        if not initialized.get("protocolVersion"):
            raise RuntimeError("initialize response omitted protocolVersion")
        tools = request(process, 2, "tools/list", {})
        names = {tool.get("name") for tool in tools.get("tools", [])}
        missing = REQUIRED_TOOLS - names
        if missing:
            raise RuntimeError("missing required tools: " + ", ".join(sorted(missing)))
        checkin = tool_text(
            request(
                process,
                3,
                "tools/call",
                {"name": "world4d_checkin", "arguments": {"note": "transport probe"}},
            )
        )
        signals = tool_text(
            request(
                process,
                4,
                "tools/call",
                {"name": "world4d_receive_signals", "arguments": {"consume": False}},
            )
        )
        if not isinstance(checkin, dict) or not checkin.get("handle"):
            raise RuntimeError("check-in returned no agent handle")
        if not isinstance(signals, list):
            raise RuntimeError("receive returned a non-list payload")
        return {
            "checkin_handle": checkin["handle"],
            "initialize": "ok",
            "receive_count": len(signals),
            "tools": "ok",
        }
    finally:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe a World4D MCP stdio command end to end.")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("a command is required after --")
    try:
        print(json.dumps(probe(command), sort_keys=True))
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"world4d MCP probe failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
