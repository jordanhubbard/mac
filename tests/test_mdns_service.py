"""The hub publishes _mac._tcp without taking the hostname.

WebMux browses that service and labels Hermes windows from
GET /persona-instances. The advertisement carries the same name in TXT and
does not answer A/AAAA or register a hostname of its own.
"""

from __future__ import annotations

import socket
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from mac.mdns_service import (
    SERVICE_TYPE,
    AdvertiseUnavailable,
    AvahiDbusBus,
    AvahiPublishBus,
    BonjourBus,
    Libdbus,
    MacServiceAdvertiser,
    advertise_enabled,
    avahi_add_service_arguments,
    bonjour_register_arguments,
    build_advertisement,
    dns_records,
    load_libdbus,
    personality_names,
    publish_service,
    should_advertise,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "mac" / "mdns_service.py"

# Expected fleet reports. They must not be compiled into the publisher.
_FLEET_REPORTS = ("puck", "rocky", "sparky", "natasha", "madmax", "bullwinkle")
_HOSTNAME_CLAIMS = (
    "WithLocalNames",
    "AddAddress",
    "AddRecord",
    "SetHostName",
    "sethostname",
    "avahi-publish-address",
    "DNSServiceRegisterRecord",
)


class _Plane:
    def __init__(self, instances):
        self._instances = instances

    def list_persona_instances(self):
        return list(self._instances)


class _RecordingBus:
    kind = "avahi"

    def __init__(self):
        self.arguments = None
        self.committed = False
        self.closed = False
        self.published = threading.Event()

    def add_service(self, arguments):
        self.arguments = dict(arguments)
        self.published.set()

    def commit(self):
        self.committed = True

    def healthy(self):
        return True

    def close(self):
        self.closed = True


class _FakeDbus:
    def __init__(self):
        self.calls = []

    def bus_get_private(self):
        return "conn"

    def entry_group_new(self, conn):
        self.calls.append(("EntryGroupNew", conn))
        return "/eg"

    def send_add_service(self, conn, path, arguments):
        self.calls.append(("AddService", path, dict(arguments)))

    def call_member(self, conn, path, member):
        self.calls.append((member, path))

    def get_state(self, conn, path):
        return 2

    def close(self, conn):
        self.calls.append(("close", conn))


class _FakeBonjour:
    def DNSServiceRegister(
        self,
        ref,
        flags,
        index,
        name,
        regtype,
        domain,
        host,
        port,
        txt_len,
        txt,
        callback,
        context,
    ):
        self.host = host
        self.domain = domain
        self.regtype = regtype
        self.port = port
        self.txt = bytes(txt)[:txt_len] if txt is not None else b""
        return 0


def _persona(name, status="active"):
    return SimpleNamespace(name=name, status=status)


def test_advertisement_does_not_claim_hostname_and_includes_personality(monkeypatch):
    plane = _Plane([_persona("quill"), _persona("shelved", status="paused")])
    advertisement = MacServiceAdvertiser(
        plane,
        port=8741,
        hostname=lambda: "box.local",
    ).advertisement()
    records = dns_records(advertisement)
    assert [record.type for record in records] == ["PTR", "SRV", "TXT"]
    assert all(record.type not in {"A", "AAAA"} for record in records)
    assert records[1].target == ""
    assert records[1].port == 8741
    assert advertisement.service == SERVICE_TYPE
    assert advertisement.personality == "quill"
    assert "quill" in records[2].txt[2][1]

    avahi = avahi_add_service_arguments(advertisement)
    assert avahi["method"] == "AddService"
    assert avahi["host"] == ""
    assert avahi["domain"] == ""
    assert avahi["type"] == SERVICE_TYPE
    assert b"v=1" in avahi["txt"]
    assert b"personality=quill" in avahi["txt"]

    bonjour = bonjour_register_arguments(advertisement)
    assert bonjour["host"] is None
    assert bonjour["domain"] is None
    assert bonjour["regtype"] == SERVICE_TYPE
    assert bonjour["port"] == socket.htons(8741)
    assert b"personality=quill" in bonjour["txt"]

    source = SOURCE.read_text(encoding="utf-8")
    for forbidden in _HOSTNAME_CLAIMS + _FLEET_REPORTS:
        assert forbidden not in source

    spawned = {"calls": 0}

    def fake_popen(argv, **kwargs):
        spawned["calls"] += 1
        spawned["argv"] = list(argv)

        class _Proc:
            def poll(self):
                return None

            def terminate(self):
                return None

            def wait(self, timeout=None):
                return 0

            def kill(self):
                return None

        return _Proc()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    publish_service(AvahiPublishBus(), advertisement)
    argv = spawned["argv"]
    assert argv[0] == "avahi-publish-service"
    assert "--host" not in argv
    assert "-H" not in argv
    assert "personality=quill" in argv

    dbus = _FakeDbus()
    bus = AvahiDbusBus(api=dbus)
    publish_service(bus, advertisement)
    bus.close()
    methods = [call[0] for call in dbus.calls]
    assert methods == ["EntryGroupNew", "AddService", "Commit", "Free", "close"]
    assert dbus.calls[1][2]["host"] == ""
    assert b"personality=quill" in dbus.calls[1][2]["txt"]

    bonjour_lib = _FakeBonjour()
    BonjourBus(lib=bonjour_lib).register(bonjour)
    assert bonjour_lib.host is None
    assert bonjour_lib.domain is None
    assert b"personality=quill" in bonjour_lib.txt
    assert bytes(bonjour_lib.regtype) == SERVICE_TYPE.encode()

    tampered = dict(avahi)
    tampered["host"] = "renamed.local"
    with pytest.raises(AdvertiseUnavailable):
        AvahiPublishBus().add_service(tampered)
    with pytest.raises(AdvertiseUnavailable):
        AvahiDbusBus(api=_FakeDbus()).add_service(tampered)
    assert spawned["calls"] == 1

    libdbus = _try_libdbus()
    if libdbus is not None:
        message = libdbus.build_add_service_message("/eg", avahi)
        try:
            body = libdbus.read_add_service_message(message)
        finally:
            libdbus.lib.dbus_message_unref(message)
        assert body["host"] == b""
        assert body["type"] == SERVICE_TYPE.encode()
        assert b"personality=quill" in body["txt"]
        assert b"v=1" in body["txt"]

    recording = _RecordingBus()
    advertiser = MacServiceAdvertiser(
        plane,
        port=8741,
        hostname=lambda: "box.local",
        bus_factory=lambda: recording,
    )
    advertiser.start()
    assert recording.published.wait(timeout=2)
    advertiser.stop()
    assert recording.committed
    assert recording.closed
    assert recording.arguments["host"] == ""
    assert b"personality=quill" in recording.arguments["txt"]
    assert b"shelved" not in b"".join(recording.arguments["txt"])


def test_personality_names_follow_the_api_and_not_a_host_map():
    names = personality_names(
        [
            _persona("zeta"),
            _persona("alpha"),
            _persona("alpha"),
            _persona("gone", status="retired"),
            {"name": "  padded  ", "status": "active"},
            {"name": "blank-status", "status": ""},
        ]
    )
    assert names == ("alpha", "blank-status", "zeta")
    advertisement = build_advertisement(port=8789, personalities=names, hostname="box")
    assert advertisement.personality == "alpha,blank-status,zeta"
    assert advertisement.instance == "mac-box"
    assert "rocky" not in advertisement.personality


def test_pytest_and_injected_apps_do_not_publish():
    assert should_advertise(injected_app=True, environ={}) is False
    assert should_advertise(injected_app=False, environ={}) is True
    assert advertise_enabled({"PYTEST_CURRENT_TEST": "tests/test_mdns_service.py"}) is False
    assert advertise_enabled({"MAC_MDNS_ADVERTISE": "0"}) is False
    assert advertise_enabled({"PYTEST_CURRENT_TEST": "x", "MAC_MDNS_ADVERTISE": "1"}) is True


def test_hub_app_wires_the_advertiser():
    source = (ROOT / "src" / "mac" / "api.py").read_text(encoding="utf-8")
    assert "should_advertise" in source
    assert "MacServiceAdvertiser" in source


def _try_libdbus():
    try:
        load_libdbus()
    except AdvertiseUnavailable:
        return None
    return Libdbus()
