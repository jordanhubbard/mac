"""Publish the hub as a ``_mac._tcp`` service without taking the hostname.

WebMux browses ``_mac._tcp`` and enables its bridge when the TXT record has
``v=1`` and ``GET /persona-instances`` answers. The personality it shows is
that response's ``name`` field. The same name is copied into the TXT record
so a browser of the service can see it; nothing here maps a host to a name.

avahi (Linux) and Bonjour (macOS) already own the hostname and its A/AAAA
records. This module asks them to add PTR, SRV, and TXT only. The SRV target
is left empty so the daemon fills in the hostname it already publishes. An
empty host is not a request to register one, and a non-empty host is refused.
"""

from __future__ import annotations

import ctypes
import logging
import os
import selectors
import shutil
import socket
import subprocess
import sys
import threading
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, Sequence

_LOG = logging.getLogger("mac.mdns_service")

SERVICE_TYPE = "_mac._tcp"
# Bonjour's flag for "do not rename this service instance". It does not set
# or replace the machine hostname; a NULL host argument is what leaves that
# with mDNSResponder.
BONJOUR_NO_AUTO_RENAME = 8
AVAHI_IF_UNSPEC = -1
AVAHI_PROTO_UNSPEC = -1
# AvahiEntryGroupState: registering, established. Collision and failure are
# not healthy, and the response to them is to retry the same service name.
AVAHI_STATE_REGISTERING = 1
AVAHI_STATE_ESTABLISHED = 2
DBUS_BUS_SYSTEM = 1
_DBUS_TYPE_BYTE = ord("y")
_DBUS_TYPE_INT32 = ord("i")
_DBUS_TYPE_UINT16 = ord("q")
_DBUS_TYPE_UINT32 = ord("u")
_DBUS_TYPE_STRING = ord("s")
_DBUS_TYPE_ARRAY = ord("a")
_PERSONALITY_KEY = "personality"
_MAX_PERSONALITY_LEN = 128
_DEFAULT_PORT = 8789
_DEFAULT_INTERVAL = 30.0


class AdvertiseUnavailable(RuntimeError):
    """The hostname authority could not publish the service record."""


@dataclass(frozen=True)
class DnsRecord:
    """One record this process is willing to publish."""

    type: str
    name: str
    target: str = ""
    port: int = 0
    txt: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ServiceAdvertisement:
    """PTR, SRV, and TXT for ``_mac._tcp``. No address records and no hostname."""

    instance: str
    service: str
    port: int
    txt: tuple[tuple[str, str], ...]

    @property
    def personality(self) -> str:
        for key, value in self.txt:
            if key == _PERSONALITY_KEY:
                return value
        return ""


def personality_names(instances: Sequence[Any]) -> tuple[str, ...]:
    """Names ``GET /persona-instances`` would show, in a stable order.

    WebMux skips a row whose status is set and not ``active``. The same filter
    is applied here so the TXT name and the HTTP report stay the same. Host
    names are not consulted.
    """
    names: list[str] = []
    seen: set[str] = set()
    for instance in instances:
        status = str(_field(instance, "status") or "")
        if status not in {"", "active"}:
            continue
        name = str(_field(instance, "name") or "")
        if not _valid_personality(name) or name in seen:
            continue
        seen.add(name)
        names.append(name)
    names.sort()
    return tuple(names)


def instance_name(hostname: str) -> str:
    """Service instance label. This is not registered as a hostname."""
    label = str(hostname or "").strip().split(".")[0].lower()
    cleaned = []
    for char in label:
        if char.isascii() and (char.isalnum() or char == "-"):
            cleaned.append(char)
        else:
            cleaned.append("-")
    text = "".join(cleaned).strip("-")
    if not text:
        return "mac"
    name = f"mac-{text}"
    if len(name) > 63:
        name = name[:63].rstrip("-")
    return name or "mac"


def build_advertisement(
    *,
    port: int,
    personalities: Sequence[str],
    hostname: str,
    tls: bool = False,
) -> ServiceAdvertisement:
    """Build the service WebMux browses. ``personalities`` are API names."""
    if not 1 <= int(port) <= 65535:
        raise ValueError("service port out of range")
    txt = [("v", "1"), ("tls", "1" if tls else "0")]
    names = [name for name in personalities if _valid_personality(name)]
    if names:
        txt.append((_PERSONALITY_KEY, ",".join(names)))
    return ServiceAdvertisement(
        instance=instance_name(hostname),
        service=SERVICE_TYPE,
        port=int(port),
        txt=tuple(txt),
    )


def dns_records(advertisement: ServiceAdvertisement) -> tuple[DnsRecord, ...]:
    """The only records published: PTR, SRV, and TXT.

    The SRV target is empty on purpose. The hostname authority fills in the
    name it already answers for. This process does not add an A or AAAA record.
    """
    owner = f"{advertisement.instance}.{advertisement.service}.local"
    return (
        DnsRecord("PTR", f"{advertisement.service}.local", target=owner),
        DnsRecord("SRV", owner, target="", port=advertisement.port),
        DnsRecord("TXT", owner, txt=advertisement.txt),
    )


def avahi_add_service_arguments(advertisement: ServiceAdvertisement) -> dict[str, Any]:
    """Arguments for Avahi ``EntryGroup.AddService``.

    ``host`` is an empty string. Avahi treats that as "use the hostname I
    already publish" and does not register a new one. ``domain`` is empty for
    the same reason.
    """
    return {
        "interface": AVAHI_IF_UNSPEC,
        "protocol": AVAHI_PROTO_UNSPEC,
        "flags": 0,
        "name": advertisement.instance,
        "type": advertisement.service,
        "domain": "",
        "host": "",
        "port": advertisement.port,
        "txt": [f"{key}={value}".encode() for key, value in advertisement.txt],
        "method": "AddService",
    }


def bonjour_register_arguments(advertisement: ServiceAdvertisement) -> dict[str, Any]:
    """Arguments for ``DNSServiceRegister``.

    ``host`` is ``None``, which is a NULL pointer to the system API. Bonjour
    then keeps the hostname it already owns. The port is network byte order,
    which is what that call requires.
    """
    return {
        "flags": BONJOUR_NO_AUTO_RENAME,
        "name": advertisement.instance,
        "regtype": advertisement.service,
        "domain": None,
        "host": None,
        "port": socket.htons(advertisement.port),
        "txt": _encode_txt(advertisement.txt),
    }


def publish_service(bus: Any, advertisement: ServiceAdvertisement) -> None:
    """Hand PTR/SRV/TXT to a hostname authority. Refuse any other shape."""
    records = dns_records(advertisement)
    types = [record.type for record in records]
    if types != ["PTR", "SRV", "TXT"]:
        raise AdvertiseUnavailable("advertisement must be PTR, SRV, and TXT only")
    if any(record.type in {"A", "AAAA"} for record in records):
        raise AdvertiseUnavailable("advertisement must not publish an address")
    if records[1].target:
        raise AdvertiseUnavailable("SRV target must stay with the hostname authority")
    kind = getattr(bus, "kind", "")
    if kind == "avahi":
        bus.add_service(avahi_add_service_arguments(advertisement))
        bus.commit()
        return
    if kind == "bonjour":
        bus.register(bonjour_register_arguments(advertisement))
        return
    raise AdvertiseUnavailable("unknown mDNS publisher")


class AvahiPublishBus:
    """``avahi-publish-service`` with no host argument.

    The helper publishes through the running avahi daemon. Omitting a host
    argument is what leaves the hostname alone; passing one is refused.
    """

    kind = "avahi"

    def __init__(self, binary: str = "avahi-publish-service") -> None:
        self._binary = binary
        self._proc: Optional[subprocess.Popen[bytes]] = None

    def add_service(self, arguments: Mapping[str, Any]) -> None:
        if arguments.get("host"):
            raise AdvertiseUnavailable("refusing to publish a hostname")
        if arguments.get("method") != "AddService":
            raise AdvertiseUnavailable("refusing to publish anything but a service")
        argv = [
            self._binary,
            "--no-fail",
            str(arguments["name"]),
            str(arguments["type"]),
            str(arguments["port"]),
        ]
        for blob in arguments["txt"]:
            argv.append(blob.decode() if isinstance(blob, bytes) else str(blob))
        self._proc = subprocess.Popen(
            argv,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def commit(self) -> None:
        return None

    def healthy(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()


class _DBusError(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char_p),
        ("message", ctypes.c_char_p),
        ("pad", ctypes.c_byte * 64),
    ]


class _DBusMessageIter(ctypes.Structure):
    # The real struct is smaller. Extra bytes keep libdbus from writing off
    # the end if a newer library grows the iterator.
    _fields_ = [("pad", ctypes.c_byte * 256)]


_LIBDBUS: Any = None


def load_libdbus() -> Any:
    """Load libdbus, which avahi-daemon already links. No Python D-Bus package."""
    global _LIBDBUS
    if _LIBDBUS is not None:
        return _LIBDBUS
    try:
        lib = ctypes.CDLL("libdbus-1.so.3")
    except OSError as exc:
        raise AdvertiseUnavailable("libdbus is not available") from exc
    _bind_libdbus(lib)
    _LIBDBUS = lib
    return lib


class Libdbus:
    """The few libdbus calls used to publish one Avahi service."""

    def __init__(self, lib: Any = None) -> None:
        self.lib = lib if lib is not None else load_libdbus()
        self._threads = False

    def bus_get_private(self) -> Any:
        if not self._threads:
            self.lib.dbus_threads_init_default()
            self._threads = True
        error = _DBusError()
        self.lib.dbus_error_init(ctypes.byref(error))
        try:
            conn = self.lib.dbus_bus_get_private(DBUS_BUS_SYSTEM, ctypes.byref(error))
            if not conn:
                detail = error.message.decode() if error.message else "system bus unavailable"
                raise AdvertiseUnavailable(detail)
        finally:
            self.lib.dbus_error_free(ctypes.byref(error))
        # A disconnect must not terminate the hub. libdbus does that by default.
        self.lib.dbus_connection_set_exit_on_disconnect(conn, 0)
        return conn

    def entry_group_new(self, conn: Any) -> str:
        message = self._method("/", "org.freedesktop.Avahi.Server", "EntryGroupNew")
        try:
            reply = self._roundtrip(conn, message)
        finally:
            self.lib.dbus_message_unref(message)
        try:
            path = self._read_basic(reply, ord("o"))
        finally:
            self.lib.dbus_message_unref(reply)
        if not isinstance(path, bytes) or not path:
            raise AdvertiseUnavailable("Avahi did not return an entry group")
        return path.decode()

    def send_add_service(self, conn: Any, path: str, arguments: Mapping[str, Any]) -> None:
        message = self.build_add_service_message(path, arguments)
        try:
            reply = self._roundtrip(conn, message)
        finally:
            self.lib.dbus_message_unref(message)
        self.lib.dbus_message_unref(reply)

    def call_member(self, conn: Any, path: str, member: str) -> None:
        message = self._method(path, "org.freedesktop.Avahi.EntryGroup", member)
        try:
            reply = self._roundtrip(conn, message)
        finally:
            self.lib.dbus_message_unref(message)
        self.lib.dbus_message_unref(reply)

    def get_state(self, conn: Any, path: str) -> int:
        message = self._method(path, "org.freedesktop.Avahi.EntryGroup", "GetState")
        try:
            reply = self._roundtrip(conn, message)
        finally:
            self.lib.dbus_message_unref(message)
        try:
            state = self._read_basic(reply, _DBUS_TYPE_INT32)
        finally:
            self.lib.dbus_message_unref(reply)
        return int(state)

    def close(self, conn: Any) -> None:
        if conn is None:
            return
        self.lib.dbus_connection_close(conn)
        self.lib.dbus_connection_unref(conn)

    def build_add_service_message(self, path: str, arguments: Mapping[str, Any]) -> Any:
        message = self._method(path, "org.freedesktop.Avahi.EntryGroup", "AddService")
        iterator = _DBusMessageIter()
        self.lib.dbus_message_iter_init_append(message, ctypes.byref(iterator))
        self._append_int(iterator, int(arguments["interface"]))
        self._append_int(iterator, int(arguments["protocol"]))
        self._append_uint(iterator, int(arguments["flags"]))
        for key in ("name", "type", "domain", "host"):
            self._append_string(iterator, str(arguments[key]))
        self._append_uint16(iterator, int(arguments["port"]))
        self._append_txt(iterator, list(arguments["txt"]))
        return message

    def read_add_service_message(self, message: Any) -> dict[str, Any]:
        iterator = _DBusMessageIter()
        if not self.lib.dbus_message_iter_init(message, ctypes.byref(iterator)):
            raise AdvertiseUnavailable("AddService message has no body")
        values: list[Any] = []
        while True:
            kind = self.lib.dbus_message_iter_get_arg_type(ctypes.byref(iterator))
            if kind == 0:
                break
            if kind == _DBUS_TYPE_ARRAY:
                values.append(self._read_txt(iterator))
            elif kind == _DBUS_TYPE_INT32:
                values.append(int(self._basic(iterator, ctypes.c_int32)))
            elif kind == _DBUS_TYPE_UINT32:
                values.append(int(self._basic(iterator, ctypes.c_uint32)))
            elif kind == _DBUS_TYPE_UINT16:
                values.append(int(self._basic(iterator, ctypes.c_uint16)))
            elif kind == _DBUS_TYPE_STRING:
                values.append(self._basic(iterator, ctypes.c_char_p))
            else:
                raise AdvertiseUnavailable("unexpected AddService field")
            if not self.lib.dbus_message_iter_next(ctypes.byref(iterator)):
                break
        if len(values) != 9:
            raise AdvertiseUnavailable("AddService body was incomplete")
        return {
            "interface": values[0],
            "protocol": values[1],
            "flags": values[2],
            "name": values[3],
            "type": values[4],
            "domain": values[5],
            "host": values[6],
            "port": values[7],
            "txt": values[8],
        }

    def _method(self, path: str, interface: str, member: str) -> Any:
        message = self.lib.dbus_message_new_method_call(
            b"org.freedesktop.Avahi",
            path.encode(),
            interface.encode(),
            member.encode(),
        )
        if not message:
            raise AdvertiseUnavailable("could not build a D-Bus message")
        return message

    def _roundtrip(self, conn: Any, message: Any) -> Any:
        error = _DBusError()
        self.lib.dbus_error_init(ctypes.byref(error))
        try:
            reply = self.lib.dbus_connection_send_with_reply_and_block(
                conn, message, 3000, ctypes.byref(error)
            )
            if not reply:
                detail = error.message.decode() if error.message else "Avahi call failed"
                raise AdvertiseUnavailable(detail)
            return reply
        finally:
            self.lib.dbus_error_free(ctypes.byref(error))

    def _append_int(self, iterator: _DBusMessageIter, value: int) -> None:
        holder = ctypes.c_int32(value)
        self._append(iterator, _DBUS_TYPE_INT32, holder)

    def _append_uint(self, iterator: _DBusMessageIter, value: int) -> None:
        holder = ctypes.c_uint32(value)
        self._append(iterator, _DBUS_TYPE_UINT32, holder)

    def _append_uint16(self, iterator: _DBusMessageIter, value: int) -> None:
        holder = ctypes.c_uint16(value)
        self._append(iterator, _DBUS_TYPE_UINT16, holder)

    def _append_string(self, iterator: _DBusMessageIter, value: str) -> None:
        holder = ctypes.c_char_p(value.encode())
        self._append(iterator, _DBUS_TYPE_STRING, holder)

    def _append(self, iterator: _DBusMessageIter, kind: int, holder: Any) -> None:
        ok = self.lib.dbus_message_iter_append_basic(
            ctypes.byref(iterator), kind, ctypes.byref(holder)
        )
        if not ok:
            raise AdvertiseUnavailable("could not encode a D-Bus value")

    def _append_txt(self, iterator: _DBusMessageIter, blobs: list[bytes]) -> None:
        outer = _DBusMessageIter()
        if not self.lib.dbus_message_iter_open_container(
            ctypes.byref(iterator), _DBUS_TYPE_ARRAY, b"ay", ctypes.byref(outer)
        ):
            raise AdvertiseUnavailable("could not encode service text")
        for blob in blobs:
            inner = _DBusMessageIter()
            if not self.lib.dbus_message_iter_open_container(
                ctypes.byref(outer), _DBUS_TYPE_ARRAY, b"y", ctypes.byref(inner)
            ):
                raise AdvertiseUnavailable("could not encode a service text entry")
            for byte in blob:
                holder = ctypes.c_uint8(byte)
                if not self.lib.dbus_message_iter_append_basic(
                    ctypes.byref(inner), _DBUS_TYPE_BYTE, ctypes.byref(holder)
                ):
                    raise AdvertiseUnavailable("could not encode a service text byte")
            if not self.lib.dbus_message_iter_close_container(
                ctypes.byref(outer), ctypes.byref(inner)
            ):
                raise AdvertiseUnavailable("could not finish a service text entry")
        if not self.lib.dbus_message_iter_close_container(
            ctypes.byref(iterator), ctypes.byref(outer)
        ):
            raise AdvertiseUnavailable("could not finish service text")

    def _read_basic(self, message: Any, expected: int) -> Any:
        iterator = _DBusMessageIter()
        if not self.lib.dbus_message_iter_init(message, ctypes.byref(iterator)):
            raise AdvertiseUnavailable("D-Bus reply was empty")
        kind = self.lib.dbus_message_iter_get_arg_type(ctypes.byref(iterator))
        if kind != expected:
            raise AdvertiseUnavailable("D-Bus reply had an unexpected type")
        if expected == _DBUS_TYPE_INT32:
            return int(self._basic(iterator, ctypes.c_int32))
        holder = ctypes.c_char_p()
        self.lib.dbus_message_iter_get_basic(ctypes.byref(iterator), ctypes.byref(holder))
        return holder.value

    def _basic(self, iterator: _DBusMessageIter, holder_type: Any) -> Any:
        holder = holder_type()
        self.lib.dbus_message_iter_get_basic(ctypes.byref(iterator), ctypes.byref(holder))
        return holder.value

    def _read_txt(self, iterator: _DBusMessageIter) -> list[bytes]:
        outer = _DBusMessageIter()
        self.lib.dbus_message_iter_recurse(ctypes.byref(iterator), ctypes.byref(outer))
        blobs: list[bytes] = []
        while self.lib.dbus_message_iter_get_arg_type(ctypes.byref(outer)) != 0:
            inner = _DBusMessageIter()
            self.lib.dbus_message_iter_recurse(ctypes.byref(outer), ctypes.byref(inner))
            raw = bytearray()
            while self.lib.dbus_message_iter_get_arg_type(ctypes.byref(inner)) == _DBUS_TYPE_BYTE:
                raw.append(int(self._basic(inner, ctypes.c_uint8)))
                if not self.lib.dbus_message_iter_next(ctypes.byref(inner)):
                    break
            blobs.append(bytes(raw))
            if not self.lib.dbus_message_iter_next(ctypes.byref(outer)):
                break
        return blobs


class AvahiDbusBus:
    """Publish through the system bus. The daemon keeps the hostname.

    Allowed calls are EntryGroupNew, AddService, Commit, GetState, and Free.
    A non-empty host is refused before it is sent.
    """

    kind = "avahi"

    def __init__(self, api: Any = None) -> None:
        self._api = api if api is not None else Libdbus()
        self._conn = self._api.bus_get_private()
        self._group: Optional[str] = None

    def add_service(self, arguments: Mapping[str, Any]) -> None:
        if arguments.get("host"):
            raise AdvertiseUnavailable("refusing to publish a hostname")
        if arguments.get("method") != "AddService":
            raise AdvertiseUnavailable("refusing to publish anything but a service")
        if self._group is None:
            self._group = self._api.entry_group_new(self._conn)
        self._api.send_add_service(self._conn, self._group, arguments)

    def commit(self) -> None:
        if self._group is None:
            raise AdvertiseUnavailable("service was not added")
        self._api.call_member(self._conn, self._group, "Commit")

    def healthy(self) -> bool:
        if self._group is None:
            return False
        try:
            state = int(self._api.get_state(self._conn, self._group))
        except AdvertiseUnavailable:
            return False
        return state in {AVAHI_STATE_REGISTERING, AVAHI_STATE_ESTABLISHED}

    def close(self) -> None:
        try:
            if self._group is not None and self._conn is not None:
                self._api.call_member(self._conn, self._group, "Free")
        except AdvertiseUnavailable:
            _LOG.debug("Avahi entry group was already gone", exc_info=True)
        finally:
            self._group = None
            conn = self._conn
            self._conn = None
            self._api.close(conn)


_BONJOUR_CALLBACK: Any = None


def _bonjour_callback() -> Any:
    global _BONJOUR_CALLBACK
    if _BONJOUR_CALLBACK is not None:
        return _BONJOUR_CALLBACK
    prototype = ctypes.CFUNCTYPE(
        None,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_int32,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_void_p,
    )

    def _reply(
        _sdref: Any,
        _flags: int,
        error: int,
        _name: Any,
        _regtype: Any,
        _domain: Any,
        _context: Any,
    ) -> None:
        if error:
            _LOG.warning(
                "Bonjour service registration failed (%s); the hostname was left unchanged",
                error,
            )

    _BONJOUR_CALLBACK = prototype(_reply)
    return _BONJOUR_CALLBACK


def load_bonjour() -> Any:
    if sys.platform != "darwin":
        raise AdvertiseUnavailable("Bonjour is the hostname authority only on macOS")
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    lib.DNSServiceRegister.argtypes = [
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_uint16,
        ctypes.c_uint16,
        ctypes.c_char_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    lib.DNSServiceRegister.restype = ctypes.c_int32
    lib.DNSServiceRefSockFD.argtypes = [ctypes.c_void_p]
    lib.DNSServiceRefSockFD.restype = ctypes.c_int
    lib.DNSServiceProcessResult.argtypes = [ctypes.c_void_p]
    lib.DNSServiceProcessResult.restype = ctypes.c_int32
    lib.DNSServiceRefDeallocate.argtypes = [ctypes.c_void_p]
    return lib


class BonjourBus:
    """Register a service with mDNSResponder. The host pointer stays NULL."""

    kind = "bonjour"

    def __init__(self, lib: Any = None) -> None:
        self._lib = lib if lib is not None else load_bonjour()
        self._ref: Optional[ctypes.c_void_p] = None
        self._name = b""
        self._regtype = b""
        self._txt = b""
        self._txt_buf: Any = None
        self._thread: Optional[threading.Thread] = None
        self._stopped = False
        self._wake_r: Optional[int] = None
        self._wake_w: Optional[int] = None
        self._lock = threading.Lock()

    def register(self, arguments: Mapping[str, Any]) -> None:
        if arguments.get("host") is not None:
            raise AdvertiseUnavailable("refusing to register a hostname")
        self._name = str(arguments["name"]).encode()
        self._regtype = str(arguments["regtype"]).encode()
        self._txt = bytes(arguments["txt"])
        # Keep the buffer alive for the life of the registration. The length
        # we pass stops the trailing NUL from becoming part of the text record.
        self._txt_buf = ctypes.create_string_buffer(self._txt) if self._txt else None
        ref = ctypes.c_void_p()
        error = int(
            self._lib.DNSServiceRegister(
                ctypes.byref(ref),
                int(arguments["flags"]),
                0,
                self._name,
                self._regtype,
                None,
                None,
                int(arguments["port"]),
                len(self._txt),
                self._txt_buf,
                _bonjour_callback(),
                None,
            )
        )
        if error != 0:
            raise AdvertiseUnavailable(f"Bonjour registration failed ({error})")
        self._ref = ref
        sock = getattr(self._lib, "DNSServiceRefSockFD", None)
        if sock is None:
            return
        fd = int(sock(ref))
        if fd >= 0:
            self._start_pump(fd)

    def commit(self) -> None:
        return None

    def healthy(self) -> bool:
        return self._ref is not None and not self._stopped

    def close(self) -> None:
        self._stopped = True
        if self._wake_w is not None:
            try:
                os.write(self._wake_w, b"x")
            except OSError:
                pass
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=2)
        self._deallocate()
        self._close_pipe()

    def _start_pump(self, fd: int) -> None:
        read_fd, write_fd = os.pipe()
        os.set_inheritable(read_fd, False)
        os.set_inheritable(write_fd, False)
        self._wake_r = read_fd
        self._wake_w = write_fd
        self._thread = threading.Thread(
            target=self._pump,
            args=(fd,),
            name="mac-bonjour",
            daemon=True,
        )
        self._thread.start()

    def _pump(self, fd: int) -> None:
        selector = selectors.DefaultSelector()
        try:
            selector.register(fd, selectors.EVENT_READ)
            assert self._wake_r is not None
            selector.register(self._wake_r, selectors.EVENT_READ)
            while not self._stopped:
                events = selector.select(timeout=1.0)
                for key, _mask in events:
                    if key.fileobj == self._wake_r or self._stopped:
                        return
                    result = int(self._lib.DNSServiceProcessResult(self._ref))
                    if result != 0:
                        _LOG.warning(
                            "Bonjour result %s; the hostname was left unchanged",
                            result,
                        )
                        return
        finally:
            selector.close()

    def _deallocate(self) -> None:
        with self._lock:
            ref = self._ref
            self._ref = None
        dealloc = getattr(self._lib, "DNSServiceRefDeallocate", None)
        if ref is not None and dealloc is not None:
            dealloc(ref)

    def _close_pipe(self) -> None:
        for fd in (self._wake_r, self._wake_w):
            if fd is None:
                continue
            try:
                os.close(fd)
            except OSError:
                pass
        self._wake_r = None
        self._wake_w = None


def open_avahi_bus() -> Any:
    try:
        return AvahiDbusBus()
    except AdvertiseUnavailable as exc:
        binary = shutil.which("avahi-publish-service")
        if not binary:
            raise
        _LOG.debug("Avahi bus unavailable (%s); using avahi-publish-service", exc)
        return AvahiPublishBus(binary)


def open_bus() -> Any:
    """The platform hostname authority. Never a userspace address responder."""
    if sys.platform == "darwin":
        return BonjourBus()
    return open_avahi_bus()


class MacServiceAdvertiser:
    """Background publisher. ``start`` does not touch the hostname."""

    def __init__(
        self,
        plane: Any,
        *,
        port: int,
        tls: bool = False,
        hostname: Optional[Callable[[], str]] = None,
        bus_factory: Optional[Callable[[], Any]] = None,
        interval: float = _DEFAULT_INTERVAL,
    ) -> None:
        self._plane = plane
        self._port = port
        self._tls = tls
        self._hostname = hostname or socket.gethostname
        self._bus_factory = bus_factory or open_bus
        self._interval = interval if interval > 0 else _DEFAULT_INTERVAL
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_failure = ""

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="mac-mdns-advertise",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=5)
            if thread.is_alive():
                _LOG.warning("mDNS advertisement thread did not stop within 5s")

    def advertisement(self) -> ServiceAdvertisement:
        return build_advertisement(
            port=self._port,
            personalities=personality_names(self._plane.list_persona_instances()),
            hostname=self._hostname(),
            tls=self._tls,
        )

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                changed = self._publish_once()
            except Exception as exc:  # noqa: BLE001 - the hub must stay up
                self._note_failure(exc)
                self._stop.wait(self._interval)
                continue
            if not changed or self._stop.is_set():
                return

    def _publish_once(self) -> bool:
        bus = self._bus_factory()
        try:
            current = self.advertisement()
            publish_service(bus, current)
            self._note_success(current)
            while not self._stop.wait(self._interval):
                if not bus.healthy():
                    raise AdvertiseUnavailable(
                        "mDNS registration dropped; the hostname was left unchanged"
                    )
                nxt = self.advertisement()
                if nxt != current:
                    return True
            return False
        finally:
            bus.close()

    def _note_success(self, advertisement: ServiceAdvertisement) -> None:
        self._last_failure = ""
        _LOG.info(
            "advertising %s instance %s port %s personality %s",
            advertisement.service,
            advertisement.instance,
            advertisement.port,
            advertisement.personality or "(none yet)",
        )

    def _note_failure(self, exc: BaseException) -> None:
        message = str(exc)
        if message == self._last_failure:
            _LOG.debug("mDNS advertisement still unavailable: %s", message)
            return
        self._last_failure = message
        _LOG.warning("mDNS advertisement unavailable: %s", message)


def listen_port(environ: Optional[Mapping[str, str]] = None) -> int:
    """The hub listen port the SRV record points at. Default 8789."""
    env = os.environ if environ is None else environ
    raw = str(env.get("MAC_PORT") or _DEFAULT_PORT).strip()
    try:
        port = int(raw)
    except ValueError as exc:
        raise ValueError("MAC_PORT must be an integer") from exc
    if not 1 <= port <= 65535:
        raise ValueError("MAC_PORT out of range")
    return port


def mdns_tls(environ: Optional[Mapping[str, str]] = None) -> bool:
    """True only when the listener itself is TLS. The hub's own port is HTTP."""
    env = os.environ if environ is None else environ
    return str(env.get("MAC_MDNS_TLS") or "").strip().lower() in {"1", "true", "yes", "on"}


def advertise_enabled(environ: Optional[Mapping[str, str]] = None) -> bool:
    """Publish by default. An explicit off switch wins, including under pytest.

    The test suite constructs the hub in-process. It must not publish onto the
    machine's mDNS unless a test sets ``MAC_MDNS_ADVERTISE=1``.
    """
    env = os.environ if environ is None else environ
    flag = str(env.get("MAC_MDNS_ADVERTISE") or "").strip().lower()
    if flag in {"0", "false", "no", "off"}:
        return False
    if flag in {"1", "true", "yes", "on"}:
        return True
    if env.get("PYTEST_CURRENT_TEST"):
        return False
    return True


def should_advertise(
    *,
    injected_app: bool,
    environ: Optional[Mapping[str, str]] = None,
) -> bool:
    """Embedded and test apps do not publish. The production factory does."""
    if injected_app:
        return False
    return advertise_enabled(environ)


def _field(instance: Any, key: str) -> Any:
    if isinstance(instance, Mapping):
        return instance.get(key, "")
    return getattr(instance, key, "")


def _valid_personality(name: str) -> bool:
    if not name or len(name) > _MAX_PERSONALITY_LEN or name != name.strip():
        return False
    return all(unicodedata.category(char)[0] != "C" for char in name)


def _encode_txt(entries: Sequence[tuple[str, str]]) -> bytes:
    out = bytearray()
    for key, value in entries:
        item = f"{key}={value}".encode()
        if len(item) > 255:
            raise ValueError("DNS-SD text entry is longer than 255 bytes")
        out.append(len(item))
        out.extend(item)
    if len(out) > 65535:
        raise ValueError("DNS-SD text record is too long")
    return bytes(out)


def _bind_libdbus(lib: Any) -> None:
    lib.dbus_error_init.argtypes = [ctypes.POINTER(_DBusError)]
    lib.dbus_error_free.argtypes = [ctypes.POINTER(_DBusError)]
    lib.dbus_threads_init_default.restype = ctypes.c_int
    lib.dbus_bus_get_private.argtypes = [ctypes.c_int, ctypes.POINTER(_DBusError)]
    lib.dbus_bus_get_private.restype = ctypes.c_void_p
    lib.dbus_connection_set_exit_on_disconnect.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.dbus_connection_close.argtypes = [ctypes.c_void_p]
    lib.dbus_connection_unref.argtypes = [ctypes.c_void_p]
    lib.dbus_message_new_method_call.argtypes = [
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_char_p,
    ]
    lib.dbus_message_new_method_call.restype = ctypes.c_void_p
    lib.dbus_message_unref.argtypes = [ctypes.c_void_p]
    lib.dbus_message_iter_init_append.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_DBusMessageIter),
    ]
    lib.dbus_message_iter_append_basic.argtypes = [
        ctypes.POINTER(_DBusMessageIter),
        ctypes.c_int,
        ctypes.c_void_p,
    ]
    lib.dbus_message_iter_append_basic.restype = ctypes.c_int
    lib.dbus_message_iter_open_container.argtypes = [
        ctypes.POINTER(_DBusMessageIter),
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.POINTER(_DBusMessageIter),
    ]
    lib.dbus_message_iter_open_container.restype = ctypes.c_int
    lib.dbus_message_iter_close_container.argtypes = [
        ctypes.POINTER(_DBusMessageIter),
        ctypes.POINTER(_DBusMessageIter),
    ]
    lib.dbus_message_iter_close_container.restype = ctypes.c_int
    lib.dbus_message_iter_init.argtypes = [ctypes.c_void_p, ctypes.POINTER(_DBusMessageIter)]
    lib.dbus_message_iter_init.restype = ctypes.c_int
    lib.dbus_message_iter_get_arg_type.argtypes = [ctypes.POINTER(_DBusMessageIter)]
    lib.dbus_message_iter_get_arg_type.restype = ctypes.c_int
    lib.dbus_message_iter_get_basic.argtypes = [
        ctypes.POINTER(_DBusMessageIter),
        ctypes.c_void_p,
    ]
    lib.dbus_message_iter_next.argtypes = [ctypes.POINTER(_DBusMessageIter)]
    lib.dbus_message_iter_next.restype = ctypes.c_int
    lib.dbus_message_iter_recurse.argtypes = [
        ctypes.POINTER(_DBusMessageIter),
        ctypes.POINTER(_DBusMessageIter),
    ]
    lib.dbus_connection_send_with_reply_and_block.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.POINTER(_DBusError),
    ]
    lib.dbus_connection_send_with_reply_and_block.restype = ctypes.c_void_p
