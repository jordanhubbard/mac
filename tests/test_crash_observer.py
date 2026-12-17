from __future__ import annotations

import importlib.util
import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OBSERVER_PATH = ROOT / "deploy" / "mac-crash-observer.py"


def _load_observer():
    spec = importlib.util.spec_from_file_location("mac_crash_observer_test", OBSERVER_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_observer_captures_trace_and_posts_before_returning_failure(monkeypatch, tmp_path):
    observer = _load_observer()
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_GET(self):
            body = json.dumps({"current_task_id": "task_crash", "lease_id": "lease_crash"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers["Content-Length"])
            received.append(json.loads(self.rfile.read(length)))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("MAC_HOME", str(tmp_path / "mac-home"))
    monkeypatch.setenv("MAC_HUB_URL", "http://127.0.0.1:%d" % server.server_port)
    monkeypatch.setenv("MAC_WORKER_TOKEN", "secret")
    monkeypatch.setenv("MAC_AGENT_ID", "agent_test")
    monkeypatch.setattr(observer, "_enable_core_dumps", lambda: {"enabled": True})
    monkeypatch.setattr(
        observer, "_core_evidence", lambda *_a: ("core:test", {"provider": "test"}, "")
    )
    try:
        rc = observer.observe(
            "systemd",
            ["/usr/bin/env", "python3", "-c", "raise RuntimeError('observer proof')"],
        )
    finally:
        server.shutdown()
        server.server_close()
    assert rc == 1
    assert len(received) == 1
    payload = received[0]
    assert payload["schema"] == "mac.agent_crash_occurrence.v1"
    assert payload["task_id"] == "task_crash"
    assert payload["core_reference"] == "core:test"
    assert "RuntimeError: observer proof" in payload["stack_trace"]
    assert list((tmp_path / "mac-home" / "crash-spool").glob("*.json")) == []


def test_observer_spool_is_mode_0600_and_replayed(monkeypatch, tmp_path):
    observer = _load_observer()
    spool = tmp_path / "spool"
    payload = {"event_id": "evt-spooled", "reason": "offline"}
    path = observer._spool_payload(spool, payload)
    assert path.stat().st_mode & 0o777 == 0o600
    sent = []
    monkeypatch.setattr(
        observer,
        "_post_report",
        lambda _url, _token, _agent, value: sent.append(value) or True,
    )
    assert observer._flush_spool(spool, "http://hub", "token", "agent_a") == 1
    assert sent == [payload]
    assert not path.exists()


def test_worker_supervision_uses_external_crash_observer():
    unit = (ROOT / "deploy" / "systemd" / "mac-agent.service.in").read_text(encoding="utf-8")
    wrapper = (ROOT / "deploy" / "bin" / "mac-agent-service").read_text(encoding="utf-8")
    fleet_update = (ROOT / "scripts" / "fleet-update").read_text(encoding="utf-8")

    # The observer runs under a python OUTSIDE the MAC venv and wraps the agent.
    assert (
        "ExecStart=@PYTHON3@ @HOME@/.mac/bin/mac-crash-observer --supervisor systemd "
        "-- @HOME@/.mac/bin/mac-agent-service" in unit
    )
    assert "LimitCORE=infinity" in unit
    assert "ulimit -c unlimited" in wrapper
    assert "export PYTHONFAULTHANDLER=1" in wrapper
    from mac import node_files

    assert ("deploy/mac-crash-observer.py", "bin/mac-crash-observer", 0o755) in (
        node_files.MANAGED["worker"]
    )
    assert "-m mac.node_files" in fleet_update

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "PYTHONFAULTHANDLER=1" in dockerfile
    assert "deploy/mac-crash-observer.py /usr/local/bin/mac-crash-observer" in dockerfile


def test_filesystem_core_is_retained_with_bounded_permissions(tmp_path):
    observer = _load_observer()
    source = tmp_path / "core.99"
    source.write_bytes(b"core-bytes")
    retained, metadata = observer._retain_core(
        str(source),
        {"provider": "filesystem"},
        tmp_path / "mac-home",
        "event-99",
        {"MAC_CRASH_CORE_MAX_BYTES": "100", "MAC_CRASH_CORE_RETAIN_COUNT": "2"},
    )
    retained_path = Path(retained)
    assert retained_path.read_bytes() == b"core-bytes"
    assert retained_path.stat().st_mode & 0o777 == 0o600
    assert metadata["retained"] is True


def test_the_stderr_tee_forwards_a_short_line_while_the_child_is_still_running(
    monkeypatch, tmp_path
):
    """A buffered read(4096) waited for 4 KiB or EOF, so a quiet worker's log
    lines reached the journal only when it exited. read1 forwards what's there."""
    observer = _load_observer()
    read_fd, write_fd = os.pipe()
    stream = os.fdopen(read_fd, "rb")
    sink = open(tmp_path / "forwarded", "wb")
    monkeypatch.setattr(observer.sys, "stderr", type("E", (), {"buffer": sink})())
    tee = observer._StderrTee(stream)
    tee.start()
    try:
        os.write(write_fd, b"mac-agent: short line\n")
        deadline = time.monotonic() + 5
        while (
            time.monotonic() < deadline
            and b"short line" not in (tmp_path / "forwarded").read_bytes()
        ):
            time.sleep(0.05)
        assert b"mac-agent: short line\n" == (tmp_path / "forwarded").read_bytes()
        assert tee.is_alive(), "the writer is still open, so the tee must still be running"
    finally:
        os.close(write_fd)
        tee.join(timeout=5)
        sink.close()
