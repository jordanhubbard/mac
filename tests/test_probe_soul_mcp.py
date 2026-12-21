from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "probe-soul-mcp.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("probe_soul_mcp", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_classify_lazy_sidecar_as_healthy_after_successful_probe() -> None:
    module = _load_module()

    assert module.classify(process_running=False, probe_ok=True) == "healthy_lazy"


def test_classify_failed_probe_as_broken() -> None:
    module = _load_module()

    assert module.classify(process_running=False, probe_ok=False) == "broken"


def test_probe_verifies_initialize_tools_and_soul_summary(tmp_path: Path) -> None:
    server = tmp_path / "server.py"
    server.write_text("""import json, sys
for line in sys.stdin:
    request = json.loads(line)
    method = request['method']
    if method == 'initialize':
        result = {'protocolVersion': '2024-11-05', 'capabilities': {'tools': {}}}
    elif method == 'tools/list':
        result = {'tools': [{'name': 'soul_summary'}]}
    else:
        result = {'content': [{'type': 'text', 'text': json.dumps({'nodes': 3})}]}
    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)
""")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["initialize"] == "ok"
    assert payload["summary"] == {"nodes": 3}
    assert payload["tools"] == "ok"
    expected = "healthy_active" if payload["process_running"] else "healthy_lazy"
    assert payload["status"] == expected


def test_probe_reports_broken_when_transport_closes(tmp_path: Path) -> None:
    server = tmp_path / "server.py"
    server.write_text("pass\n")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["status"] == "broken"
    assert "transport closed" in payload["error"]


def test_probe_times_out_when_server_never_replies(tmp_path: Path) -> None:
    server = tmp_path / "server.py"
    server.write_text("import time\ntime.sleep(30)\n")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--timeout", "0.1", "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["status"] == "broken"
    assert "timed out" in payload["error"]


def test_probe_times_out_when_server_only_writes_partial_reply(tmp_path: Path) -> None:
    server = tmp_path / "partial_server.py"
    server.write_text(
        'import sys, time\nsys.stdin.readline()\nsys.stdout.write("{")\nsys.stdout.flush()\ntime.sleep(2)\n'
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--timeout", "0.1", "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=1,
    )

    assert completed.returncode == 1
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "timed out" in payload["error"]


@pytest.mark.parametrize("timeout", ["nan", "inf", "-inf"])
def test_probe_rejects_nonfinite_timeout_before_launch(timeout: str) -> None:
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), f"--timeout={timeout}", "--", "missing-mcp-command"],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 2
    assert "--timeout must be finite and positive" in completed.stderr
    assert "Traceback" not in completed.stderr


def test_probe_rejects_reply_for_a_different_request(tmp_path: Path) -> None:
    server = tmp_path / "wrong_id_server.py"
    server.write_text("""import json, sys
for line in sys.stdin:
    request = json.loads(line)
    if request["method"] == "initialize":
        result = {"protocolVersion": "2024-11-05"}
    elif request["method"] == "tools/list":
        result = {"tools": [{"name": "soul_summary"}]}
    else:
        result = {"content": [{"type": "text", "text": "{}"}]}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"] + 1, "result": result}), flush=True)
""")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "response id" in payload["error"]
