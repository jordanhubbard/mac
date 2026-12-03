"""The router's OpenAI Responses front door (``POST /v1/responses``) for Codex."""

from __future__ import annotations

import io
import json
import urllib.error
from typing import Any, Dict, List

import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from mac.provider_router import Provider  # noqa: E402
from mac.responses_passthrough import (  # noqa: E402
    mount_openai_responses,
    select_responses_providers,
)


class _Resp:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._buf = io.BytesIO(body)

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def close(self) -> None:
        pass


class _Upstream:
    """Fake ``urlopen``: replies per provider host, records every request."""

    def __init__(self, replies: Dict[str, Any]) -> None:
        self.replies = replies
        self.requests: List[Any] = []

    def __call__(self, request: Any, timeout: float = 0) -> Any:
        self.requests.append(request)
        reply = self.replies[request.full_url.split("/")[2]]
        if isinstance(reply, int):
            raise urllib.error.HTTPError(
                request.full_url, reply, "err", {}, io.BytesIO(b'{"error":{"message":"no"}}')
            )
        return _Resp(200, reply)


def _env(**extra: str) -> Dict[str, str]:
    base = {
        "MAC_ROUTER_PROVIDERS": (
            "openai=https://api.openai.com/v1,0,models=*,key=OPENAI_KEY;"
            "nvidia=https://inference-api.nvidia.com/v1,1,models=*,key=NV_KEY"
        ),
        "OPENAI_KEY": "sk-hub-secret",
        "NV_KEY": "nv-hub-secret",
    }
    base.update(extra)
    return base


def _client(env: Dict[str, str], opener: Any, observed: List[Dict[str, Any]]) -> TestClient:
    app = FastAPI()
    assert mount_openai_responses(app, env=env, opener=opener, route_observer=observed.append)
    return TestClient(app)


def test_select_defaults_to_api_openai_com_only() -> None:
    providers = [
        Provider(name="nv", base_url="https://inference-api.nvidia.com/v1", priority=0),
        Provider(name="oa2", base_url="https://api.openai.com/v1", priority=5),
        Provider(name="oa1", base_url="https://api.openai.com/v1", priority=1),
    ]
    assert [p.name for p in select_responses_providers(providers, {})] == ["oa1", "oa2"]


def test_select_honours_explicit_provider_order() -> None:
    providers = [
        Provider(name="nv", base_url="https://inference-api.nvidia.com/v1"),
        Provider(name="oa", base_url="https://api.openai.com/v1"),
    ]
    env = {"MAC_ROUTER_RESPONSES_PROVIDER": "nv, oa, missing"}
    assert [p.name for p in select_responses_providers(providers, env)] == ["nv", "oa"]


def test_not_mounted_without_an_openai_provider() -> None:
    app = FastAPI()
    env = {"MAC_ROUTER_PROVIDERS": "nvidia=https://inference-api.nvidia.com/v1,0,key=NV_KEY"}
    assert mount_openai_responses(app, env=env) is False
    assert TestClient(app).post("/v1/responses", json={}).status_code == 404


def test_forwards_with_the_hub_key_never_the_callers_token(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_KEY", "sk-hub-secret")
    upstream = _Upstream({"api.openai.com": b'{"id":"resp_1","usage":{"input_tokens":3}}'})
    observed: List[Dict[str, Any]] = []
    client = _client(_env(), upstream, observed)

    reply = client.post(
        "/v1/responses",
        json={"model": "gpt-5.6-sol", "input": "hi"},
        headers={"Authorization": "Bearer inference-task-token", "OpenAI-Beta": "responses=v1"},
    )

    assert reply.status_code == 200
    assert reply.json()["id"] == "resp_1"
    sent = upstream.requests[0]
    assert sent.full_url == "https://api.openai.com/v1/responses"
    headers = {k.lower(): v for k, v in sent.header_items()}
    assert headers["authorization"] == "Bearer sk-hub-secret"
    assert headers["openai-beta"] == "responses=v1"
    assert "inference-task-token" not in json.dumps(headers)
    assert observed[0]["schema"] == "mac.llm_route.v1"
    assert observed[0]["path"] == "/v1/responses"
    assert observed[0]["outcome"] == "answered"
    assert observed[0]["usage"] == {"input_tokens": 3}


@pytest.mark.parametrize("status", [401, 402, 403, 429, 500, 503])
def test_fails_over_to_the_next_provider(status: int) -> None:
    upstream = _Upstream({"api.openai.com": status, "inference-api.nvidia.com": b'{"id":"r2"}'})
    env = _env(MAC_ROUTER_RESPONSES_PROVIDER="openai,nvidia")
    observed: List[Dict[str, Any]] = []
    client = _client(env, upstream, observed)

    reply = client.post("/v1/responses", json={"model": "m", "input": "x"})

    assert reply.status_code == 200 and reply.json()["id"] == "r2"
    assert [o["provider"] for o in observed] == ["openai", "nvidia"]
    assert observed[0]["outcome"] == "provider_failure"


def test_a_client_error_does_not_fail_over() -> None:
    upstream = _Upstream({"api.openai.com": 400, "inference-api.nvidia.com": b"{}"})
    env = _env(MAC_ROUTER_RESPONSES_PROVIDER="openai,nvidia")
    client = _client(env, upstream, [])

    reply = client.post("/v1/responses", json={"model": "m"})

    assert reply.status_code == 400
    assert len(upstream.requests) == 1


def test_streaming_is_relayed_byte_for_byte() -> None:
    sse = b'event: response.created\ndata: {"type":"response.created"}\n\n'
    upstream = _Upstream({"api.openai.com": sse})
    client = _client(_env(), upstream, [])

    reply = client.post("/v1/responses", json={"model": "m", "stream": True})

    assert reply.status_code == 200
    assert reply.headers["content-type"].startswith("text/event-stream")
    assert reply.content == sse
