from __future__ import annotations

import hashlib
import json
import os
import threading
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
import yaml

from mac import client_profiles
from mac.client_principals import (
    ClientPrincipalStore,
    _active_mapping_from_registry,
    enrollment_manifest,
)
from mac.dispatch import resolve_dispatch
from mac.http_client import HubClientError
from mac.mcp_server import MCPServer, MacTools


@pytest.fixture
def hub(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("MAC_") and not key.startswith("MAC_TEST_"):
            monkeypatch.delenv(key)
    monkeypatch.delenv("HGMAC_URL", raising=False)
    monkeypatch.setenv("MAC_HOME", str(tmp_path / "client"))
    store = ClientPrincipalStore(tmp_path / "issuer" / "principals.json")
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            token = self.headers.get("Authorization", "").removeprefix("Bearer ")
            principal = _active_mapping_from_registry(store.read()).get(
                "sha256:" + hashlib.sha256(token.encode()).hexdigest()
            )
            requests.append(principal.get("client_id") if principal else None)
            self.send_response(200 if principal else 401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps([] if principal else {"error": "credential_rejected"}).encode()
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = "http://127.0.0.1:%d" % server.server_port
    first = store.enroll(
        "session-client", fleet="test-fleet", profile="session", scopes=["read"], api_url=url
    )
    client_profiles.install_enrollment_manifest(enrollment_manifest(first))
    try:
        yield SimpleNamespace(store=store, first=first, requests=requests, url=url)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def plane(**overrides):
    return resolve_dispatch(SimpleNamespace(**{"profile": "session", **overrides}))


def rotate(hub):
    issued = hub.store.renew("session-client")
    client_profiles.install_enrollment_manifest(enrollment_manifest(issued), activate=False)


def test_existing_mcp_server_survives_real_credential_rotation(hub):
    server = MCPServer(MacTools(plane()))
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "mac_task_list", "arguments": {}},
    }
    assert not server.handle(request)["result"].get("isError", False)
    rotate(hub)
    assert not server.handle(request)["result"].get("isError", False)
    assert hub.requests == ["session-client", "session-client"]


def test_existing_stream_client_uses_replacement_credential(hub):
    client = plane()._client
    assert list(client.stream_lines("/events")) == ["[]"]
    rotate(hub)
    assert list(client.stream_lines("/events")) == ["[]"]
    assert hub.requests == ["session-client", "session-client"]


def test_changing_active_profile_does_not_retarget_existing_session(hub):
    client = plane()._client
    other = hub.store.enroll(
        "other-client", fleet="test-fleet", profile="other", scopes=["read"], api_url=hub.url
    )
    client_profiles.install_enrollment_manifest(enrollment_manifest(other))
    rotate(hub)
    assert client.request("GET", "/tasks") == []
    assert hub.requests == ["session-client"]
    assert client_profiles.active_profile_name() == "other"


@pytest.mark.parametrize("change", ["client", "fleet", "url", "ssh", "capabilities", "scopes"])
def test_rebinding_profile_fails_before_sending_a_credential(hub, change):
    client = plane()._client
    current = client_profiles.load_profile("session")
    if change == "client":
        current["client_id"] = "another-client"
    elif change == "fleet":
        current["fleet"] = "another-fleet"
    elif change == "url":
        current["connection"]["api_url"] = "http://another.invalid:8789"
    elif change == "ssh":
        current["ssh"] = {"target": "another.invalid"}
    elif change == "capabilities":
        current["capabilities"] = ["task.execute"]
    else:
        current["credential"]["scopes"] = ["read", "write"]
    client_profiles._atomic_text(
        client_profiles.clients_root() / "session.yaml", yaml.safe_dump(current), mode=0o600
    )
    with pytest.raises(HubClientError, match="identity or authority changed"):
        client.request("GET", "/tasks")
    assert hub.requests == []


def test_malformed_profile_fails_before_sending_a_credential(hub):
    client = plane()._client
    current = client_profiles.load_profile("session")
    current["unsupported_authority"] = "another-principal"
    client_profiles._atomic_text(
        client_profiles.clients_root() / "session.yaml", yaml.safe_dump(current), mode=0o600
    )
    with pytest.raises(HubClientError, match="credential is unavailable"):
        client.request("GET", "/tasks")
    assert hub.requests == []


def test_removed_profile_has_no_cached_credential_fallback(hub):
    client = plane()._client
    client_profiles.remove_profile("session")
    with pytest.raises(HubClientError, match="credential is unavailable"):
        client.request("GET", "/tasks")
    assert hub.requests == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("missing", "credential is unavailable"),
        ("empty", "credential is empty"),
        pytest.param(
            "permissions",
            "credential is unavailable",
            marks=pytest.mark.skipif(os.name != "posix", reason="POSIX credential permissions"),
        ),
    ],
)
def test_invalid_credential_store_has_no_cached_or_anonymous_fallback(hub, change, message):
    client = plane()._client
    path = client_profiles._credential_path_from_profile(client_profiles.load_profile("session"))
    if change == "missing":
        path.unlink()
    elif change == "empty":
        path.write_text("")
    else:
        path.chmod(0o644)
    with pytest.raises(HubClientError, match=message):
        client.request("GET", "/tasks")
    assert hub.requests == []


def test_explicit_token_remains_independent_of_profile_renewal(hub):
    client = plane(token=hub.first.token)._client
    client_profiles.remove_profile("session")
    assert client.request("GET", "/tasks") == []
    assert hub.requests == ["session-client"]


def test_explicit_hub_url_remains_fixed_across_profile_renewal(hub):
    selected_url = hub.url + "/proxy"
    client = plane(hub_url=selected_url)._client
    assert client.request("GET", "/tasks") == []
    rotate(hub)
    assert client.request("GET", "/tasks") == []
    assert client.base_url == selected_url
    assert hub.requests == ["session-client", "session-client"]


def test_credential_snapshot_waits_for_the_profile_publisher(hub, monkeypatch):
    original_lock = client_profiles._profiles_lock
    attempted = threading.Event()

    @contextmanager
    def observed_lock():
        attempted.set()
        with original_lock():
            yield

    monkeypatch.setattr(client_profiles, "_profiles_lock", observed_lock)
    client = plane()._client
    attempted.clear()
    with ThreadPoolExecutor(max_workers=1) as executor:
        with original_lock():
            future = executor.submit(client.request, "GET", "/tasks")
            assert attempted.wait(5), "request never attempted to read the credential snapshot"
            assert not future.done(), "request escaped an in-progress profile publication"
        assert future.result(timeout=5) == []
    assert hub.requests == ["session-client"]
