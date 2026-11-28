"""Stdlib-only application identity fixture, also loaded by owned test payloads.

A TCP handshake is recorded, never equated with an application listener. The
request contains only a fresh challenge; a matching reply also requires the
server's separately assigned identity, which a transparent acceptor cannot
obtain by echoing the request. These are synthetic test IDs, not credentials.
"""

import errno
import os
import select
import socket
import time
import uuid

REQUEST = b"world4d-fixture-request/v1 "
REPLY = b"world4d-fixture-reply/v1 "
LIMIT = 128
PROBE_SECONDS = 0.2


def _line(connection, deadline):
    data = bytearray()
    while not data.endswith(b"\n"):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        connection.settimeout(remaining)
        part = connection.recv(LIMIT + 1 - len(data))
        if not part:
            return bytes(data)
        data.extend(part)
        if len(data) > LIMIT:
            return bytes(data)
    return bytes(data)


def probe(port, identity):
    """Bounded real transport observation; caller asserts its intended meaning."""
    challenge = uuid.uuid4().hex.encode("ascii")
    expected = REPLY + identity.encode("ascii") + b" " + challenge + b"\n"
    result = {"tcp_result": None, "nonce_reply": False, "outcome": "connect_error", "errno": None}
    deadline = time.monotonic() + PROBE_SECONDS
    with socket.socket() as connection:
        connection.settimeout(PROBE_SECONDS)
        try:
            result["tcp_result"] = connection.connect_ex(("127.0.0.1", port))
            if result["tcp_result"]:
                result["errno"] = result["tcp_result"]
                return result
            connection.settimeout(max(0.001, deadline - time.monotonic()))
            connection.sendall(REQUEST + challenge + b"\n")
            response = _line(connection, deadline)
            result["nonce_reply"] = response == expected
            result["outcome"] = "matched" if result["nonce_reply"] else "no_match"
        except TimeoutError:
            result["outcome"] = "timeout"
        except OSError as exc:
            result["outcome"] = "socket_error"
            result["errno"] = exc.errno if type(exc.errno) is int else None
    return result


def serve(listener, identity, deadline, *, stop_reader=None, stop_event=None):
    """Serve one exact identity until an existing autonomous/EOF deadline."""
    watched = [listener] + ([] if stop_reader is None else [stop_reader])
    while time.monotonic() < deadline and not (stop_event and stop_event.is_set()):
        ready, _, _ = select.select(watched, [], [], min(0.05, max(0, deadline - time.monotonic())))
        if stop_reader is not None and stop_reader in ready:
            if not os.read(stop_reader.fileno(), 1):
                return
        if listener not in ready:
            continue
        connection, _address = listener.accept()
        with connection:
            try:
                request = _line(connection, min(deadline, time.monotonic() + PROBE_SECONDS))
                challenge = (
                    request[len(REQUEST) : -1]
                    if request.startswith(REQUEST) and request.endswith(b"\n")
                    else b""
                )
                if len(challenge) != 32 or any(c not in b"0123456789abcdef" for c in challenge):
                    continue
                connection.settimeout(max(0.001, min(PROBE_SECONDS, deadline - time.monotonic())))
                connection.sendall(REPLY + identity.encode("ascii") + b" " + challenge + b"\n")
            except (OSError, TimeoutError):
                # A diagnostic TCP-only connect/close is deliberately not a
                # valid identity request. It must not kill the fixture server.
                continue


def bind_listener(port):
    """Actual kernel release proof: no SO_REUSEPORT and a real listen call."""
    with socket.socket() as replacement:
        replacement.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            replacement.bind(("127.0.0.1", port))
            replacement.listen(1)
        except OSError as exc:
            return {"released": False, "errno": exc.errno if type(exc.errno) is int else errno.EIO}
    return {"released": True, "errno": None}
