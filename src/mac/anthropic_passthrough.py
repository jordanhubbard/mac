"""The router's Anthropic-shaped front door: ``POST /v1/messages``.

Claude Code speaks the Anthropic Messages API, not the OpenAI chat API the
rest of the router serves. A task sandbox gets a per-task inference token, not
the hub's Anthropic key, so the hub forwards the request to the configured
Anthropic provider and adds the key itself (the same arrangement opencode has
through ``/v1/chat/completions``).

The body is passed through unchanged apart from the model id, which goes
through the provider's aliases (``azure/anthropic/claude-opus-4-8`` ->
``claude-opus-4-8``). Streaming responses are relayed byte for byte.

The providers are the ones named, in order, by ``MAC_ROUTER_ANTHROPIC_PROVIDER``
(comma-separated, e.g. ``nvidia,openrouter``), or else every configured provider
whose base URL is on ``api.anthropic.com``, by priority. A request that one
provider cannot serve (unreachable, 401/402/403, 429, 5xx) goes to the next, so
one account running out of credit does not stop the route. With no provider,
the routes are not mounted, so a hub without an Anthropic key answers 404
rather than pretending.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Tuple
from urllib.parse import urlparse

from fastapi import Request

from mac.provider_router import Provider, providers_from_env

logger = logging.getLogger("mac.router")

ANTHROPIC_HOST = "api.anthropic.com"
DEFAULT_ANTHROPIC_VERSION = "2023-06-01"
#: Request headers relayed upstream. Everything else, in particular the
#: caller's Authorization, stays at the hub.
FORWARDED_HEADERS = ("anthropic-version", "anthropic-beta")
PATHS = ("/messages", "/messages/count_tokens")

SecretResolver = Callable[[str], Optional[str]]


#: Statuses that say "this provider cannot serve the request", not "the
#: request is wrong": try the next provider. 402 is an account out of credit.
FAILOVER_STATUSES = frozenset({401, 402, 403, 429})


def _fails_over(status: int) -> bool:
    return status in FAILOVER_STATUSES or status >= 500


def select_anthropic_providers(providers: List[Provider], env: Mapping[str, str]) -> List[Provider]:
    """The providers that serve /v1/messages, in failover order."""
    wanted = [
        name.strip()
        for name in str(env.get("MAC_ROUTER_ANTHROPIC_PROVIDER") or "").split(",")
        if name.strip()
    ]
    if wanted:
        by_name = {p.name: p for p in providers if p.enabled}
        return [by_name[name] for name in dict.fromkeys(wanted) if name in by_name]
    return [
        provider
        for provider in sorted(providers, key=lambda p: (p.priority, p.name))
        if provider.enabled and (urlparse(provider.base_url).hostname or "") == ANTHROPIC_HOST
    ]


def select_anthropic_provider(
    providers: List[Provider], env: Mapping[str, str]
) -> Optional[Provider]:
    """The first provider that serves /v1/messages, or None."""
    selected = select_anthropic_providers(providers, env)
    return selected[0] if selected else None


def _serves(provider: Provider, model: str) -> bool:
    return not model or "*" in provider.models or model in provider.models


def _upstream_headers(provider: Provider, key: str, incoming: Mapping[str, str]) -> Dict[str, str]:
    headers = {"Content-Type": "application/json"}
    for name in FORWARDED_HEADERS:
        value = incoming.get(name)
        if value:
            headers[name] = value
    headers.setdefault("anthropic-version", DEFAULT_ANTHROPIC_VERSION)
    if key:
        headers["x-api-key"] = key
    return headers


def _drain(resp: Any, chunk_size: int = 8192) -> Iterator[bytes]:
    try:
        while True:
            chunk = resp.read(chunk_size)
            if not chunk:
                break
            yield chunk
    finally:
        try:
            resp.close()
        except Exception:  # noqa: BLE001
            pass


def forward(
    provider: Provider,
    path: str,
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
    url = provider.base_url.rstrip("/") + path
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers=_upstream_headers(provider, key, incoming_headers),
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
            parsed = {"type": "error", "error": {"type": "api_error", "message": detail[:500]}}
        return exc.code, parsed, "application/json"
    except Exception as exc:  # noqa: BLE001 - unreachable/timeout
        return (
            502,
            {"type": "error", "error": {"type": "api_error", "message": "upstream: %s" % exc}},
            "application/json",
        )
    if stream:
        return resp.status, _drain(resp), "text/event-stream"
    try:
        raw = resp.read().decode("utf-8", "replace")
    finally:
        resp.close()
    return resp.status, (json.loads(raw) if raw.strip() else {}), "application/json"


def mount_anthropic_messages(
    app: Any,
    *,
    env: Optional[Mapping[str, str]] = None,
    secret_resolver: Optional[SecretResolver] = None,
    opener: Callable[..., Any] = urllib.request.urlopen,
    route_observer: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> bool:
    """Mount ``POST /v1/messages`` and ``/v1/messages/count_tokens``.

    Every request is reported to ``route_observer`` as a ``mac.llm_route.v1``
    record, as the chat-completions route does, so an auth, rate-limit or
    upstream failure on this route is visible per task without reading any
    transcript.
    """
    import os

    from fastapi.responses import JSONResponse, StreamingResponse

    from mac.router_app import resolve_provider_key

    env = os.environ if env is None else env
    chain = select_anthropic_providers(providers_from_env(dict(env)), env)
    if not chain:
        return False
    try:
        timeout = float(env.get("MAC_ROUTER_ANTHROPIC_TIMEOUT_SECONDS") or 600)
    except ValueError:
        timeout = 600.0

    def _handle(path: str, request: Request, payload: Dict[str, Any]) -> Any:
        principal = getattr(request.state, "principal", None)
        stream = bool(payload.get("stream")) and path == "/messages"
        model = str(payload.get("model") or "").strip()
        candidates = [p for p in chain if _serves(p, model)] or chain
        for index, provider in enumerate(candidates):
            started = time.monotonic()
            # Only a 2xx reply streams, so a failed attempt never sends the
            # client a byte and the next provider can still answer cleanly.
            status, body, media_type = forward(
                provider,
                path,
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
                path,
                provider.name,
                model,
                status,
                getattr(principal, "agent_id", None) or "",
                " failover" if more and _fails_over(int(status)) else "",
            )
            _observe(path, payload, request, principal, provider, status, body, started)
            if not (more and _fails_over(int(status))):
                break
        if media_type == "text/event-stream" and 200 <= status < 300:
            return StreamingResponse(body, media_type=media_type)
        return JSONResponse(body if isinstance(body, dict) else {}, status_code=status)

    def _observe(
        path: str,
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
            "path": "/v1" + path,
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
            logger.warning("failed to record the /v1/messages route", exc_info=True)

    async def _read(request: Request) -> Dict[str, Any]:
        try:
            payload = await request.json()
        except ValueError:
            payload = None
        return payload if isinstance(payload, dict) else {}

    @app.post("/v1/messages")
    async def _messages(request: Request) -> Any:  # noqa: ANN401
        payload = await _read(request)
        from starlette.concurrency import run_in_threadpool

        return await run_in_threadpool(_handle, "/messages", request, payload)

    @app.post("/v1/messages/count_tokens")
    async def _count_tokens(request: Request) -> Any:  # noqa: ANN401
        payload = await _read(request)
        from starlette.concurrency import run_in_threadpool

        return await run_in_threadpool(_handle, "/messages/count_tokens", request, payload)

    return True
