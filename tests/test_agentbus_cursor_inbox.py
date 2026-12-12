from __future__ import annotations
import json
from pathlib import Path
from subprocess import CompletedProcess
from mac.agentbus_cursor_inbox import (
    atomic_write,
    check_inbox,
    default_cursor_path,
    receive_messages,
)


class Runner:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.commands = []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        return CompletedProcess(command, 0, json.dumps(next(self.responses)), "")


def message(cursor, payload=None, content_type="text/plain"):
    return {
        "status": "message",
        "next_cursor": cursor,
        "messages": [
            {
                "sender_agent_id": "agent_peer",
                "content_type": content_type,
                "payload": payload or {"question": "please review"},
            }
        ],
    }


def timeout(cursor=""):
    return {"status": "timeout", "next_cursor": cursor, "messages": []}


def test_first_run_drains_backlog_and_persists_cursor(tmp_path):
    runner = Runner(
        [
            message("c1", content_type="application/vnd.mac.telemetry+json"),
            message("c2"),
            timeout("c2"),
        ]
    )
    cursor = tmp_path / "state" / "cursor"
    assert check_inbox("agent_natasha", cursor, run=runner) == ["agent_peer: please review"]
    assert cursor.read_text().strip() == "c2"
    assert "--after-cursor" not in runner.commands[0]
    assert runner.commands[1][-2:] == ["--after-cursor", "c1"]


def test_second_run_resumes_without_replaying_backlog(tmp_path):
    cursor = tmp_path / "cursor"
    cursor.write_text("c2\n")
    runner = Runner([timeout("c2")])
    assert check_inbox("agent_natasha", cursor, run=runner) == []
    assert runner.commands[0][-2:] == ["--after-cursor", "c2"]


def test_timeout_without_cursor_is_quiet(tmp_path):
    runner = Runner([timeout()])
    assert check_inbox("agent_natasha", tmp_path / "cursor", run=runner) == []


def test_atomic_write_replaces_cursor_and_leaves_no_temporary_file(tmp_path):
    cursor = tmp_path / "state" / "cursor"
    atomic_write(cursor, "old")
    atomic_write(cursor, "new")
    assert cursor.read_text() == "new\n"
    assert list(cursor.parent.iterdir()) == [cursor]


def test_receive_messages_preserves_raw_actionable_payloads_and_cursor(tmp_path):
    runner = Runner([message("c1", payload={"question": "ship it"}), timeout("c1")])
    cursor = tmp_path / "cursor"

    messages = receive_messages("agent_bullwinkle", cursor, run=runner)

    assert messages == [
        {
            "sender_agent_id": "agent_peer",
            "content_type": "text/plain",
            "payload": {"question": "ship it"},
        }
    ]
    assert cursor.read_text().strip() == "c1"


def test_generic_agent_inbox_uses_cursor_aware_receiver():
    script = Path("scripts/agent-inbox.py").read_text(encoding="utf-8")
    assert "from mac.agentbus_cursor_inbox import receive_messages" in script
    assert "agent-inbox" in script and ".cursor" in script
    assert '["mac", "admin", "agentbus", "wait"' not in script


def test_receive_messages_limit_does_not_advance_past_unreturned_messages(tmp_path):
    runner = Runner(
        [
            message("c1", payload={"question": "first"}),
            message("c2", payload={"question": "second"}),
        ]
    )
    cursor = tmp_path / "cursor"

    messages = receive_messages("agent_bullwinkle", cursor, run=runner, limit=1)

    assert [item["payload"]["question"] for item in messages] == ["first"]
    assert cursor.read_text().strip() == "c1"
    assert "--limit" in runner.commands[0]
    assert runner.commands[0][runner.commands[0].index("--limit") + 1] == "1"


def test_default_cursor_path_is_scoped_to_selected_agent(monkeypatch, tmp_path):
    monkeypatch.setenv("MAC_HOME", str(tmp_path))

    assert default_cursor_path("agent_bullwinkle") == (
        tmp_path / "data" / "bullwinkle-coding" / "agentbus.cursor"
    )
    assert default_cursor_path("natasha") == (
        tmp_path / "data" / "natasha-coding" / "agentbus.cursor"
    )
