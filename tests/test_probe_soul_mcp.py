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
    if request.get("method") == "notifications/initialized":
        continue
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


def test_probe_reports_broken_when_summary_tool_returns_error(tmp_path: Path) -> None:
    server = tmp_path / "server.py"
    server.write_text("""import json, sys
for line in sys.stdin:
    request = json.loads(line)
    if request.get("method") == "notifications/initialized":
        continue
    if request["method"] == "initialize":
        result = {"protocolVersion": "2024-11-05"}
    elif request["method"] == "tools/list":
        result = {"tools": [{"name": "soul_summary"}]}
    else:
        result = {"isError": True, "content": [{"type": "text", "text": json.dumps({"error": "summary backend unavailable"})}]}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
""")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 1, completed.stdout
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "summary backend unavailable" in payload["error"]


@pytest.mark.parametrize("reply_id", [0, None, "1", True])
def test_probe_rejects_mismatched_reply_id(tmp_path: Path, reply_id: object) -> None:
    server = tmp_path / "wrong_id_server.py"
    server.write_text(
        "import json, sys\n"
        f"reply_id = {reply_id!r}\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    if request.get('method') == 'notifications/initialized':\n"
        "        continue\n"
        "    if request['method'] == 'initialize':\n"
        "        result = {'protocolVersion': '2024-11-05'}\n"
        "    elif request['method'] == 'tools/list':\n"
        "        result = {'tools': [{'name': 'soul_summary'}]}\n"
        "    else:\n"
        "        result = {'content': [{'type': 'text', 'text': '{\"nodes\": 3}'}]}\n"
        "    print(json.dumps({'jsonrpc': '2.0', 'id': reply_id, 'result': result}), flush=True)\n"
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 1, completed.stdout
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "reply id" in payload["error"]


@pytest.mark.parametrize("protocol", [None, "1.0", 2.0])
def test_probe_rejects_mismatched_protocol(tmp_path: Path, protocol: object) -> None:
    server = tmp_path / "wrong_protocol_server.py"
    server.write_text(
        "import json, sys\n"
        f"protocol = {protocol!r}\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    if request.get('method') == 'notifications/initialized':\n"
        "        continue\n"
        "    if request['method'] == 'initialize':\n"
        "        result = {'protocolVersion': '2024-11-05'}\n"
        "    elif request['method'] == 'tools/list':\n"
        "        result = {'tools': [{'name': 'soul_summary'}]}\n"
        "    else:\n"
        "        result = {'content': [{'type': 'text', 'text': '{\"nodes\": 3}'}]}\n"
        "    print(json.dumps({'jsonrpc': protocol, 'id': request['id'], 'result': result}), flush=True)\n"
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 1, completed.stdout
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "jsonrpc" in payload["error"]


@pytest.mark.parametrize("reply", [None, [], 7, "invalid"])
def test_probe_reports_broken_for_nonobject_reply(tmp_path: Path, reply: object) -> None:
    server = tmp_path / "nonobject_server.py"
    server.write_text(
        f"import sys\nsys.stdin.readline()\nprint({json.dumps(reply)!r}, flush=True)\n"
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "response must be an object" in payload["error"]


@pytest.mark.parametrize("result_fields", [{}, {"result": None}, {"result": []}, {"result": 7}])
def test_probe_reports_broken_for_invalid_result(tmp_path: Path, result_fields: dict) -> None:
    server = tmp_path / "invalid_result_server.py"
    server.write_text(
        "import json, sys\nrequest = json.loads(sys.stdin.readline())\n"
        f"reply = {result_fields!r}\n"
        "reply.update(jsonrpc='2.0', id=request['id'])\nprint(json.dumps(reply), flush=True)\n"
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "result must be an object" in payload["error"]


@pytest.mark.parametrize("tools", [None, 7, {}, [None], [7], ["soul_summary"]])
def test_probe_reports_broken_for_malformed_tool_list(tmp_path: Path, tools: object) -> None:
    server = tmp_path / "invalid_tools_server.py"
    server.write_text(
        "import json, sys\n"
        f"tools = {tools!r}\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    if request.get('method') == 'notifications/initialized':\n"
        "        continue\n"
        "    result = ({'protocolVersion': '2024-11-05'} if request['method'] == 'initialize' else {'tools': tools})\n"
        "    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)\n"
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "tools/list must return a list of tool objects" in payload["error"]


@pytest.mark.parametrize("content", [7, {"type": "text"}, [None], [7], ["text"]])
def test_probe_reports_broken_for_malformed_tool_content(tmp_path: Path, content: object) -> None:
    server = tmp_path / "invalid_content_server.py"
    server.write_text(
        "import json, sys\n"
        f"content = {content!r}\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    if request.get('method') == 'notifications/initialized':\n"
        "        continue\n"
        '    method = request.get("method")\n'
        '    if method == "initialize":\n'
        '        result = {"protocolVersion": "2024-11-05"}\n'
        '    elif method == "tools/list":\n'
        '        result = {"tools": [{"name": "soul_summary"}]}\n'
        "    else:\n"
        '        result = {"content": content}\n'
        '    print(json.dumps({"jsonrpc": "2.0", "id": request.get("id"), "result": result}), flush=True)\n'
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "MCP tool returned no text content" in payload["error"]


@pytest.mark.parametrize(
    "block",
    [
        {"type": "text"},
        {"type": "text", "text": None},
        {"type": "text", "text": 7},
        {"type": "text", "text": []},
    ],
)
def test_probe_reports_broken_for_invalid_text_field(tmp_path: Path, block: dict) -> None:
    server = tmp_path / "invalid_content_server.py"
    server.write_text(
        "import json, sys\n"
        f"content = {[block]!r}\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    if request.get('method') == 'notifications/initialized':\n"
        "        continue\n"
        '    method = request.get("method")\n'
        '    if method == "initialize":\n'
        '        result = {"protocolVersion": "2024-11-05"}\n'
        '    elif method == "tools/list":\n'
        '        result = {"tools": [{"name": "soul_summary"}]}\n'
        "    else:\n"
        '        result = {"content": content}\n'
        '    print(json.dumps({"jsonrpc": "2.0", "id": request.get("id"), "result": result}), flush=True)\n'
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "MCP tool text must be a string" in payload["error"]


@pytest.mark.parametrize("name", [None, 7, [], {}, ""])
def test_probe_rejects_invalid_tool_names(tmp_path: Path, name: object) -> None:
    tools = [{"name": "soul_summary"}, {"name": name}]
    server = tmp_path / "invalid_tools_server.py"
    server.write_text(
        "import json, sys\n"
        f"tools = {tools!r}\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    if request.get('method') == 'notifications/initialized':\n"
        "        continue\n"
        "    result = ({'protocolVersion': '2024-11-05'} if request['method'] == 'initialize' else {'tools': tools})\n"
        "    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)\n"
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert (
        "tools/list must return a list of tool objects with non-empty string names"
        in payload["error"]
    )


@pytest.mark.parametrize("version", [True, 7, ["2024-11-05"], {"version": "2024-11-05"}])
def test_probe_rejects_nonstring_protocol_version(tmp_path: Path, version: object) -> None:
    server = tmp_path / "invalid_version_server.py"
    server.write_text(
        f"version = {version!r}\n"
        + """import json, sys
for line in sys.stdin:
    request = json.loads(line)
    if request.get("method") == "notifications/initialized":
        continue
    if request["method"] == "initialize":
        result = {"protocolVersion": version}
    elif request["method"] == "tools/list":
        result = {"tools": [{"name": "soul_summary"}]}
    else:
        result = {"content": [{"type": "text", "text": "{}"}]}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
"""
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1, completed.stdout
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "protocolVersion must be a non-empty string" in payload["error"]


def test_probe_completes_mcp_initialization_before_listing_tools(tmp_path: Path) -> None:
    server = tmp_path / "strict_lifecycle_server.py"
    server.write_text("""import json, sys
initialized = False
for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    if method == "notifications/initialized":
        assert "id" not in request
        initialized = True
        continue
    if method == "initialize":
        params = request["params"]
        if not (params.get("protocolVersion") == "2024-11-05" and isinstance(params.get("capabilities"), dict) and params.get("clientInfo", {}).get("name") and params.get("clientInfo", {}).get("version")):
            reply = {"error": {"code": -32602, "message": "missing initialization parameters"}}
        else:
            reply = {"result": {"protocolVersion": "2024-11-05"}}
    elif not initialized:
        reply = {"error": {"code": -32600, "message": "client not initialized"}}
    elif method == "tools/list":
        reply = {"result": {"tools": [{"name": "soul_summary"}]}}
    else:
        reply = {"result": {"content": [{"type": "text", "text": json.dumps({"nodes": 3})}]}}
    reply.update(jsonrpc="2.0", id=request["id"])
    print(json.dumps(reply), flush=True)
""")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["summary"] == {"nodes": 3}


def test_probe_accepts_server_notifications_before_replies(tmp_path: Path) -> None:
    server = tmp_path / "notifying_server.py"
    server.write_text(
        'import json, sys\nfor line in sys.stdin:\n    request = json.loads(line)\n    method = request["method"]\n    if method == "notifications/initialized":\n        continue\n    if method == "initialize":\n        result = {"protocolVersion": "2024-11-05"}\n    elif method == "tools/list":\n        result = {"tools": [{"name": "soul_summary"}]}\n    else:\n        result = {"content": [{"type": "text", "text": json.dumps({"nodes": 3})}]}\n    print(json.dumps({"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info", "data": "working"}}), flush=True)\n    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)\n'
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["summary"] == {"nodes": 3}


def test_probe_does_not_block_on_verbose_server_stderr(tmp_path: Path) -> None:
    server = tmp_path / "verbose_server.py"
    server.write_text(
        "import sys\nsys.stderr.write(\"startup diagnostic\\n\" * 16384)\nsys.stderr.flush()\nimport json, sys\nfor line in sys.stdin:\n    request = json.loads(line)\n    if request.get(\"method\") == \"notifications/initialized\":\n        continue\n    method = request['method']\n    if method == 'initialize':\n        result = {'protocolVersion': '2024-11-05', 'capabilities': {'tools': {}}}\n    elif method == 'tools/list':\n        result = {'tools': [{'name': 'soul_summary'}]}\n    else:\n        result = {'content': [{'type': 'text', 'text': json.dumps({'nodes': 3})}]}\n    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)\n"
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--timeout", "0.5", "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["summary"] == {"nodes": 3}


def test_probe_finds_summary_on_later_tool_page(tmp_path: Path) -> None:
    server = tmp_path / "paginated_server.py"
    server.write_text(
        'import json, sys\nfor line in sys.stdin:\n    request = json.loads(line)\n    method = request["method"]\n    if method == "notifications/initialized":\n        continue\n    if method == "initialize":\n        result = {"protocolVersion": "2024-11-05"}\n    elif method == "tools/list":\n        if request["params"].get("cursor") == "page-two":\n            result = {"tools": [{"name": "soul_summary"}]}\n        else:\n            result = {"tools": [{"name": "other_tool"}], "nextCursor": "page-two"}\n    else:\n        result = {"content": [{"type": "text", "text": json.dumps({"nodes": 3})}]}\n    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)\n'
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["summary"] == {"nodes": 3}


def test_probe_answers_server_ping_while_waiting_for_reply(tmp_path: Path) -> None:
    server = tmp_path / "pinging_server.py"
    server.write_text("""import json, sys
for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    if method == "notifications/initialized":
        continue
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05"}
    elif method == "tools/list":
        print(json.dumps({"jsonrpc": "2.0", "id": "server-ping", "method": "ping"}), flush=True)
        pong = json.loads(sys.stdin.readline())
        if pong != {"jsonrpc": "2.0", "id": "server-ping", "result": {}}:
            sys.exit(2)
        result = {"tools": [{"name": "soul_summary"}]}
    else:
        result = {"content": [{"type": "text", "text": json.dumps({"nodes": 3})}]}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
""")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["summary"] == {"nodes": 3}


@pytest.mark.parametrize("version", ["1900-01-01", "not-a-version"])
def test_probe_rejects_unsupported_protocol_version(tmp_path: Path, version: object) -> None:
    server = tmp_path / "invalid_version_server.py"
    server.write_text(
        f"version = {version!r}\n"
        + """import json, sys
for line in sys.stdin:
    request = json.loads(line)
    if request.get("method") == "notifications/initialized":
        continue
    if request["method"] == "initialize":
        result = {"protocolVersion": version}
    elif request["method"] == "tools/list":
        result = {"tools": [{"name": "soul_summary"}]}
    else:
        result = {"content": [{"type": "text", "text": "{}"}]}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
"""
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1, completed.stdout
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "unsupported protocolVersion" in payload["error"]


@pytest.mark.parametrize("brainstem", [True, False])
def test_probe_accepts_real_soul_server_summary(tmp_path: Path, brainstem: bool) -> None:
    soul_file = tmp_path / "probe-fixture.json"
    server = tmp_path / "real_server.py"
    server.write_text(
        "import sys\n"
        + ("" if brainstem else 'sys.modules["mac.soul_brainstem"] = None\n')
        + "from mac.soul_mcp import main\nmain()\n"
    )
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--",
            sys.executable,
            "-u",
            str(server),
            "--soul-file",
            str(soul_file),
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] in {"healthy_active", "healthy_lazy"}
    summary = payload["summary"]
    if isinstance(summary, dict):
        summary = summary["result"]
    assert "SoulGraph" in summary
    assert "0 nodes" in summary
    assert not soul_file.exists()


def test_probe_reads_text_after_nontext_content(tmp_path: Path) -> None:
    server = tmp_path / "mixed_content_server.py"
    server.write_text("""import json, sys
for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    if method == "notifications/initialized":
        continue
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05"}
    elif method == "tools/list":
        result = {"tools": [{"name": "soul_summary"}]}
    else:
        result = {"content": [
            {"type": "image", "data": "", "mimeType": "image/png"},
            {"type": "text", "text": json.dumps({"nodes": 3})},
        ]}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
""")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["summary"] == {"nodes": 3}


def test_probe_reaps_server_that_ignores_termination(tmp_path: Path, monkeypatch) -> None:
    module = _load_module()
    server = tmp_path / "stubborn_server.py"
    server.write_text(
        "import signal, sys, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nsys.stdin.readline()\ntime.sleep(30)\n"
    )
    children = []
    real_popen = subprocess.Popen

    def capture_child(*args, **kwargs):
        child = real_popen(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(module, "process_running", lambda: False)
    monkeypatch.setattr(module.subprocess, "Popen", capture_child)
    try:
        with pytest.raises(RuntimeError, match="timed out"):
            module.probe([sys.executable, "-u", str(server)], timeout=0.5)
        assert children[0].returncode is not None, "killed MCP server was not reaped"
    finally:
        for child in children:
            child.kill()
            child.wait(timeout=3)
            child.stdin.close()
            child.stdout.close()


def test_probe_closes_transport_pipes_after_failure(tmp_path: Path, monkeypatch) -> None:
    module = _load_module()
    server = tmp_path / "closed_server.py"
    server.write_text("pass\n")
    children = []
    real_popen = subprocess.Popen

    def capture_child(*args, **kwargs):
        child = real_popen(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(module, "process_running", lambda: False)
    monkeypatch.setattr(module.subprocess, "Popen", capture_child)
    try:
        with pytest.raises(RuntimeError, match="transport closed"):
            module.probe([sys.executable, "-u", str(server)], timeout=0.5)
        assert children[0].stdin.closed, "MCP stdin pipe leaked after probe failure"
        assert children[0].stdout.closed, "MCP stdout pipe leaked after probe failure"
    finally:
        for child in children:
            child.stdin.close()
            child.stdout.close()


def test_probe_closes_stdout_when_stdin_close_fails(tmp_path: Path, monkeypatch) -> None:
    module = _load_module()
    server = tmp_path / "closed_input_server.py"
    server.write_text(
        "import json, os, sys, time\n"
        "request = json.loads(sys.stdin.readline())\n"
        "os.close(0)\n"
        'print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {"protocolVersion": "2024-11-05"}}), flush=True)\n'
        "time.sleep(30)\n"
    )
    children = []
    real_popen = subprocess.Popen

    def capture_child(*args, **kwargs):
        child = real_popen(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(module, "process_running", lambda: False)
    monkeypatch.setattr(module.subprocess, "Popen", capture_child)
    try:
        with pytest.raises(BrokenPipeError):
            module.probe([sys.executable, "-u", str(server)], timeout=0.5)
        assert children[0].returncode is not None
        assert children[0].stdout.closed, "MCP stdout leaked when closing broken stdin"
    finally:
        for child in children:
            try:
                child.stdin.close()
            except BrokenPipeError:
                pass
            child.stdout.close()


def test_probe_notification_stream_cannot_extend_request_deadline(tmp_path: Path) -> None:
    server = tmp_path / "notifying_forever.py"
    server.write_text(
        "import json, sys, time\n"
        "sys.stdin.readline()\n"
        "for _ in range(100):\n"
        '    print(json.dumps({"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info", "data": "still starting"}}), flush=True)\n'
        "    time.sleep(0.01)\n"
        "time.sleep(2)\n"
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--timeout", "0.1", "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=0.8,
    )

    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "initialize timed out" in payload["error"]


@pytest.mark.parametrize("timeout", [float("nan"), float("inf"), -float("inf"), 0, -1])
def test_probe_api_rejects_invalid_timeout_before_launch(timeout: float) -> None:
    module = _load_module()

    with pytest.raises(ValueError, match="timeout must be finite and positive"):
        module.probe(["missing-mcp-command"], timeout=timeout)


def test_probe_tool_pages_share_one_discovery_deadline(tmp_path: Path) -> None:
    server = tmp_path / "slow_pages.py"
    server.write_text("""import json, sys, time
page = 0
for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    if method == "notifications/initialized":
        continue
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05"}
    else:
        time.sleep(0.06)
        page += 1
        result = {"tools": [], "nextCursor": str(page)}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
""")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--timeout", "0.2", "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=1.5,
    )

    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "timed out" in payload["error"]


def test_probe_rejects_repeated_tool_page_cursor(tmp_path: Path) -> None:
    server = tmp_path / "repeated_cursor.py"
    server.write_text("""import json, sys
for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    if method == "notifications/initialized":
        continue
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05"}
    else:
        result = {"tools": [], "nextCursor": "same-page"}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
""")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--timeout", "0.2", "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "invalid or repeated nextCursor" in payload["error"]


def test_probe_reports_broken_for_invalid_utf8_reply(tmp_path: Path) -> None:
    server = tmp_path / "invalid_encoding.py"
    server.write_text(
        "import sys\nsys.stdin.readline()\nsys.stdout.buffer.write(bytes([255, 10]))\nsys.stdout.buffer.flush()\n"
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "utf-8" in payload["error"]


def test_probe_rejects_response_with_request_method(tmp_path: Path) -> None:
    server = tmp_path / "hybrid_envelope.py"
    server.write_text("""import json, sys
for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    if method == "notifications/initialized":
        continue
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05"}
    elif method == "tools/list":
        result = {"tools": [{"name": "soul_summary"}]}
    else:
        result = {"content": [{"type": "text", "text": json.dumps({"nodes": 3})}]}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "method": method, "result": result}), flush=True)
""")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=3,
    )

    assert completed.returncode == 1, completed.stdout + completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "response must not contain a method" in payload["error"]


def test_probe_ping_stream_cannot_extend_request_deadline(tmp_path: Path) -> None:
    server = tmp_path / "pinging_until_timeout.py"
    server.write_text("""import json, sys, time
sys.stdin.readline()
for number in range(100):
    print(json.dumps({"jsonrpc": "2.0", "id": f"ping-{number}", "method": "ping"}), flush=True)
    pong = json.loads(sys.stdin.readline())
    assert pong == {"jsonrpc": "2.0", "id": f"ping-{number}", "result": {}}
    time.sleep(0.01)
time.sleep(2)
""")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--timeout", "0.1", "--", sys.executable, "-u", str(server)],
        capture_output=True,
        text=True,
        timeout=0.8,
    )

    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert "Traceback" not in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "broken"
    assert "initialize timed out" in payload["error"]
