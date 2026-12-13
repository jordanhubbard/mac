from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "probe-world4d-mcp.py"


def test_probe_verifies_initialize_checkin_and_receive(tmp_path: Path) -> None:
    server = tmp_path / "server.py"
    server.write_text("""import json, sys
for line in sys.stdin:
    request = json.loads(line)
    method = request['method']
    if method == 'initialize':
        result = {'protocolVersion': '2024-11-05', 'capabilities': {'tools': {}}}
    elif method == 'tools/list':
        result = {'tools': [{'name': n} for n in ('world4d_checkin', 'world4d_receive_signals')]}
    elif request['params']['name'] == 'world4d_checkin':
        result = {'content': [{'type': 'text', 'text': json.dumps({'handle': 'agent_test'})}]}
    else:
        result = {'content': [{'type': 'text', 'text': '[]'}]}
    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)
""")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "checkin_handle": "agent_test",
        "initialize": "ok",
        "receive_count": 0,
        "tools": "ok",
    }


def test_probe_fails_when_required_tool_is_missing(tmp_path: Path) -> None:
    server = tmp_path / "server.py"
    server.write_text("""import json, sys
for line in sys.stdin:
    request = json.loads(line)
    result = {'protocolVersion': '2024-11-05'} if request['method'] == 'initialize' else {'tools': []}
    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)
""")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 1
    assert "missing required tools" in result.stderr
