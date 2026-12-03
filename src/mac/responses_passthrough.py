"""The router's OpenAI Responses front door: ``POST /v1/responses``.

Codex speaks the OpenAI Responses API, not the chat-completions API the rest of
the router serves and not the Anthropic Messages API of
:mod:`mac.anthropic_passthrough`. A task sandbox gets a per-task inference
token, not the hub's OpenAI key, so the hub forwards the request to the
configured OpenAI provider and adds the key itself (the same arrangement
opencode has through ``/v1/chat/completions`` and Claude Code has through
``/v1/messages``).

The body is passed through unchanged apart from the model id, which goes
through the provider's aliases. Streaming responses are relayed byte for byte.

The providers are the ones named, in order, by ``MAC_ROUTER_RESPONSES_PROVIDER``
(comma-separated), or else every configured provider whose base URL is on
``api.openai.com``, by priority. A request that one provider cannot serve
(unreachable, 401/402/403, 429, 5xx) goes to the next, so one account running
out of credit does not stop the route. With no provider the route is not
mounted, so a hub without an OpenAI key answers 404 rather than pretending, and
the executor's in-sandbox preflight then moves on to the next coding CLI.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlparse

from fastapi import Request

from mac.anthropic_passthrough import _drain, _fails_over, _serves
from mac.provider_router import Provider, providers_from_env

logger = logging.getLogger("mac.router")

OPENAI_HOST = "api.openai.com"
PATH = "/responses"
#: Request headers relayed upstream. Everything else, in particular the
#: caller's Authorization, stays at the hub.
FORWARDED_HEADERS = ("openai-beta", "openai-organization", "openai-project")

SecretResolver = Callable[[str], Optional[str]]


def select_responses_providers(providers: List[Provider], env: Mapping[str, str]) -> List[Provider]:
    """The providers that serve /v1/responses, in failover order."""
    wanted = [
        name.strip()
        for name in str(env.get("MAC_ROUTER_RESPONSES_PROVIDER") or "").split(",")
        if name.strip()
    ]
    if wanted:
        by_name = {p.name: p for p in providers if p.enabled}
        return [by_name[name] for name in dict.fromkeys(wanted) if name in by_name]
    return [
        provider
        for provider in sorted(providers, key=lambda p: (p.priority, p.name))
        if provider.enabled and (urlparse(provider.base_url).hostname or "") == OPENAI_HOST
    ]


def _upstream_headers(key: str, incoming: Mapping[str, str]) -> Dict[str, str]:
    headers = {"Content-Type": "application/json"}
    for name in FORWARDED_HEADERS:
        value = incoming.get(name)
        if value:
            headers[name] = value
    if key:
        headers["Authorization"] = "Bearer " + key
    return headers


def _error_body(message: str, kind: str = "api_error") -> Dict[str, Any]:
    return {"error": {"type": kind, "message": message[:500], "code": None, "param": None}}


def forward(
    provider: Provider,
    payload: Dict[str, Any],
    incoming_headers: Mapping[str, str],
    *,
    key: str,
    stream: bool,
    timeout: float,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> Tuple[int, Any, str]:
    """Send one request upstream. Returns ``(status, body_or_chunks, media_type)``.

    On a 2xx streaming reply the body is an iterator of raw bytes; otherwise it
    is a decoded JSON object. A transport failure is reported as 502.
    """
    body = dict(payload)
    model = str(body.get("model") or "").strip()
    if model:
        body["model"] = provider.upstream_model(model)
    request = urllib.request.Request(
        provider.base_url.rstrip("/") + PATH,
        data=json.dumps(body).encode("utf-8"),
        headers=_upstream_headers(key, incoming_headers),
        method="POST",
    )
    try:
        resp = opener(request, timeout=timeout)  # noqa: S310 (operator-configured upstream)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(detail) if detail.strip() else {}
        except ValueError:
            parsed = {}
        if not isinstance(parsed, dict) or not parsed:
            parsed = _error_body(detail)
        return exc.code, parsed, "application/json"
    except Exception as exc:  # noqa: BLE001 - unreachable/timeout
        return 502, _error_body("upstream: %s" % exc), "application/json"
    if stream:
        return resp.status, _drain(resp), "text/event-stream"
    try:
        raw = resp.read().decode("utf-8", "replace")
    finally:
        resp.close()
    return resp.status, (json.loads(raw) if raw.strip() else {}), "application/json"


def mount_openai_responses(
    app: Any,
    *,
    env: Optional[Mapping[str, str]] = None,
    secret_resolver: Optional[SecretResolver] = None,
    opener: Callable[..., Any] = urllib.request.urlopen,
    route_observer: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> bool:
    """Mount ``POST /v1/responses``; False (nothing mounted) with no provider.

    Every request is reported to ``route_observer`` as a ``mac.llm_route.v1``
    record, as the other routes do, so an auth, rate-limit or upstream failure
    on this route is visible per task without reading any transcript.
    """
    import os

    from fastapi.responses import JSONResponse, StreamingResponse

    from mac.router_app import resolve_provider_key

    env = os.environ if env is None else env
    chain = select_responses_providers(providers_from_env(dict(env)), env)
    if not chain:
        return False
    try:
        timeout = float(env.get("MAC_ROUTER_RESPONSES_TIMEOUT_SECONDS") or 600)
    except ValueError:
        timeout = 600.0

    def _handle(request: Request, payload: Dict[str, Any]) -> Any:
        principal = getattr(request.state, "principal", None)
        stream = bool(payload.get("stream"))
        model = str(payload.get("model") or "").strip()
        candidates = [p for p in chain if _serves(p, model)] or chain
        for index, provider in enumerate(candidates):
            started = time.monotonic()
            # Only a 2xx reply streams, so a failed attempt never sends the
            # client a byte and the next provider can still answer cleanly.
            status, body, media_type = forward(
                provider,
                payload,
                request.headers,
                key=resolve_provider_key(provider, secret_resolver),
                stream=stream,
                timeout=timeout,
                opener=opener,
            )
            more = index + 1 < len(candidates)
            logger.info(
                "router: route path=/v1%s provider=%s model=%s status=%s agent=%s%s",
                PATH,
                provider.name,
                model,
                status,
                getattr(principal, "agent_id", None) or "",
                " failover" if more and _fails_over(int(status)) else "",
            )
            _observe(payload, request, principal, provider, status, body, started)
            if not (more and _fails_over(int(status))):
                break
        if media_type == "text/event-stream" and 200 <= status < 300:
            return StreamingResponse(body, media_type=media_type)
        return JSONResponse(body if isinstance(body, dict) else {}, status_code=status)

    def _observe(
        payload: Dict[str, Any],
        request: Request,
        principal: Any,
        provider: Provider,
        status: int,
        body: Any,
        started: float,
    ) -> None:
        if route_observer is None:
            return
        detail: Dict[str, Any] = {
            "schema": "mac.llm_route.v1",
            "path": "/v1" + PATH,
            "stream": bool(payload.get("stream")),
            "requested_model": str(payload.get("model") or ""),
            "resolved_model": provider.upstream_model(str(payload.get("model") or "")),
            "provider": provider.name,
            "status_code": int(status),
            "outcome": "answered" if 200 <= int(status) < 300 else "provider_failure",
            "duration_ms": round((time.monotonic() - started) * 1000.0, 3),
        }
        agent_id = str(getattr(principal, "agent_id", None) or "").strip()
        task_id = (
            str(getattr(principal, "task_id", None) or "").strip()
            or str(request.headers.get("X-MAC-Task-ID") or "").strip()
        )
        if agent_id:
            detail["agent_id"] = agent_id[:256]
        if task_id:
            detail["task_id"] = task_id[:256]
        if isinstance(body, dict) and isinstance(body.get("usage"), dict):
            detail["usage"] = {
                str(k): v
                for k, v in body["usage"].items()
                if isinstance(v, (int, float)) and not isinstance(v, bool)
            }
        try:
            route_observer(detail)
        except Exception:  # noqa: BLE001 - observability must never break routing
            logger.warning("failed to record the /v1/responses route", exc_info=True)

    async def _read(request: Request) -> Dict[str, Any]:
        try:
            payload = await request.json()
        except ValueError:
            payload = None
        return payload if isinstance(payload, dict) else {}

    @app.post("/v1/responses")
    async def _responses(request: Request) -> Any:  # noqa: ANN401
        payload = await _read(request)
        from starlette.concurrency import run_in_threadpool

        return await run_in_threadpool(_handle, request, payload)

    return True
