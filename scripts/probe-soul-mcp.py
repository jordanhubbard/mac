#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import os
import selectors
import subprocess
import sys
import time


def classify(*, process_running: bool, probe_ok: bool) -> str:
    if probe_ok:
        return "healthy_active" if process_running else "healthy_lazy"
    return "broken"


def request(
    process: subprocess.Popen[str],
    request_id: int,
    method: str,
    params: dict,
    *,
    timeout: float,
) -> dict:
    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(
        json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}) + "\n"
    )
    process.stdin.flush()
    deadline = time.monotonic() + timeout
    line = bytearray()
    selector = selectors.DefaultSelector()
    selector.register(process.stdout, selectors.EVENT_READ)
    try:
        while True:
            line.clear()
            while not line.endswith(b"\n"):
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise RuntimeError(f"MCP request {method} timed out after {timeout:g}s")
                chunk = os.read(process.stdout.fileno(), 1)
                if not chunk:
                    raise RuntimeError("MCP transport closed before replying")
                line.extend(chunk)
            reply = json.loads(line)
            if not isinstance(reply, dict):
                raise RuntimeError("MCP response must be an object")
            if reply.get("jsonrpc") != "2.0":
                raise RuntimeError("MCP response jsonrpc must be 2.0")
            if (
                "id" not in reply
                and isinstance(reply.get("method"), str)
                and reply["method"].startswith("notifications/")
                and "result" not in reply
                and "error" not in reply
            ):
                continue
            if (
                reply.get("method") == "ping"
                and type(reply.get("id")) in (int, str)
                and "result" not in reply
                and "error" not in reply
            ):
                process.stdin.write(
                    json.dumps({"jsonrpc": "2.0", "id": reply["id"], "result": {}}) + "\n"
                )
                process.stdin.flush()
                continue
            if "method" in reply:
                raise RuntimeError("MCP response must not contain a method")
            reply_id = reply.get("id")
            if type(reply_id) is not type(request_id) or reply_id != request_id:
                raise RuntimeError(
                    f"MCP reply id {reply_id!r} does not match request id {request_id!r}"
                )
            if "error" in reply:
                raise RuntimeError(f"MCP request {method} failed: {reply['error']}")
            result = reply.get("result")
            if not isinstance(result, dict):
                raise RuntimeError("MCP response result must be an object")
            return result
    finally:
        selector.close()


def tool_text(result: dict) -> object:
    content = result.get("content", [])
    if result.get("isError"):
        raise RuntimeError(f"MCP tool failed: {json.dumps(content)}")
    if not isinstance(content, list) or any(not isinstance(block, dict) for block in content):
        raise RuntimeError("MCP tool returned no text content")
    block = next((block for block in content if block.get("type") == "text"), None)
    if block is None:
        raise RuntimeError("MCP tool returned no text content")
    text = block.get("text")
    if not isinstance(text, str):
        raise RuntimeError("MCP tool text must be a string")
    return json.loads(text)


def process_running() -> bool:
    result = subprocess.run(
        ["pgrep", "-f", "[m]ac.soul_mcp"], capture_output=True, text=True, check=False
    )
    return result.returncode == 0 and bool(result.stdout.strip())


def probe(command: list[str], *, timeout: float = 5.0) -> dict:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    running = process_running()
    process = subprocess.Popen(
        # Diagnostics are not consumed by this probe; an unread pipe can fill
        # and block a healthy server before it writes its protocol response.
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        initialized = request(
            process,
            1,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "soul-health-probe", "version": "1.0"},
            },
            timeout=timeout,
        )
        version = initialized.get("protocolVersion")
        if not isinstance(version, str) or not version:
            raise RuntimeError("initialize protocolVersion must be a non-empty string")
        if version != "2024-11-05":
            raise RuntimeError(f"initialize returned unsupported protocolVersion: {version!r}")
        assert process.stdin is not None
        process.stdin.write(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
        )
        process.stdin.flush()
        discovery_deadline = time.monotonic() + timeout
        params = {}
        seen_cursors = set()
        request_id = 2
        while True:
            remaining = discovery_deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(f"MCP tool discovery timed out after {timeout:g}s")
            tools = request(process, request_id, "tools/list", params, timeout=remaining)
            request_id += 1
            tool_list = tools.get("tools")
            if not isinstance(tool_list, list) or any(
                not isinstance(tool, dict)
                or not isinstance(tool.get("name"), str)
                or not tool["name"]
                for tool in tool_list
            ):
                raise RuntimeError(
                    "tools/list must return a list of tool objects with non-empty string names"
                )
            if any(tool["name"] == "soul_summary" for tool in tool_list):
                break
            cursor = tools.get("nextCursor")
            if cursor is None:
                raise RuntimeError("missing required tool: soul_summary")
            if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
                raise RuntimeError("tools/list returned an invalid or repeated nextCursor")
            seen_cursors.add(cursor)
            params = {"cursor": cursor}
        summary = tool_text(
            request(
                process,
                request_id,
                "tools/call",
                {"name": "soul_summary", "arguments": {}},
                timeout=timeout,
            )
        )
        # The base tool returns a JSON-encoded report string; the optional
        # brainstem wraps that report in an object. Both are valid replies.
        if not isinstance(summary, (dict, str)) or not summary:
            raise RuntimeError("soul_summary returned an invalid payload")
        return {
            "initialize": "ok",
            "process_running": running,
            "status": classify(process_running=running, probe_ok=True),
            "summary": summary,
            "tools": "ok",
        }
    finally:
        try:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        finally:
            try:
                process.stdin.close()
            finally:
                process.stdout.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe a soul MCP stdio command end to end.")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("a command is required after --")
    try:
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            parser.error("--timeout must be finite and positive")
        print(json.dumps(probe(command, timeout=args.timeout), sort_keys=True))
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc), "status": "broken"}, sort_keys=True))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
