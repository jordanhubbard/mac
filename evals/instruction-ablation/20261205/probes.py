"""Held-out behavioral probes. Run outside candidate workspaces after artifacts freeze."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from mac import client_login as login
from mac import credential_renewal as renewal
from mac.client_principals import MANIFEST_SCHEMA
from mac.client_profiles import install_enrollment_manifest, load_profile, active_profile_name
from mac.fleet_ssh import FleetSshSpec

TOKEN = "mac_client_evaluator_secret_1234567890"
NOW = datetime(2026, 9, 20, tzinfo=timezone.utc)


def manifest(version=1, profile="trial", mode="direct"):
    return {
        "schema": MANIFEST_SCHEMA,
        "client_id": "laptop",
        "profile": profile,
        "display_name": "Laptop",
        "fleet": "test",
        "capabilities": [],
        "connection": {"api_url": "http://client-route.example:8789", "mode": mode},
        "ssh": {},
        "credential": {
            "id": "laptop.v%d" % version,
            "token": TOKEN + str(version),
            "issued_at": "2026-09-01T00:00:00+00:00",
            "expires_at": "2026-10-01T00:00:00+00:00",
            "scopes": ["read", "write"],
        },
    }


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("MAC_HOME", str(tmp_path / ".mac"))
    monkeypatch.delenv("MAC_CLIENT_PROFILES_DIR", raising=False)
    monkeypatch.delenv("MAC_CLIENT_CREDENTIALS_DIR", raising=False)
    fleets = tmp_path / "fleets.yaml"
    fleets.write_text(
        "version: 1\nfleets:\n  test:\n    hub_agent: hub\n    hub_url: http://hub.example:8789\n    agents:\n    - name: hub\n      target: operator@hub.example\n      os: linux\n"
    )
    return tmp_path, fleets


def test_01_empty_path_remote_executable(setup, monkeypatch):
    import subprocess

    home, fleets = setup
    install_enrollment_manifest(manifest())
    binary = home / ".mac/venv/bin/mac"
    binary.parent.mkdir(parents=True)
    script = (
        "#!/usr/bin/python3\nimport json,sys\n"
        "args=[a for a in sys.argv[1:] if a != '--json']\n"
        "if args == ['--version']: print('mac 1.5.0'); raise SystemExit(0)\n"
        "assert args[:4] == ['admin','client','renew','laptop'], args\n"
        "print(" + repr(json.dumps(manifest(2))) + ")\n"
    )
    binary.write_text(script)
    binary.chmod(0o700)
    fakebin = home / "fakebin"
    fakebin.mkdir()
    ssh = fakebin / "ssh"
    ssh.write_text('#!/bin/sh\nfor last do :; done\nexec /bin/sh -c "$last"\n')
    ssh.chmod(0o700)
    identity = home / ".ssh/id_ed25519"
    identity.parent.mkdir()
    subprocess.run(
        ["/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(identity)], check=True
    )
    known = home / ".ssh/known_hosts"
    known.write_text("hub.example " + identity.with_suffix(".pub").read_text())
    content = fleets.read_text()
    content = content.replace(
        "    hub_agent: hub\n",
        "    hub_agent: hub\n    defaults:\n      identity_file: "
        + str(identity)
        + "\n      ssh_known_hosts_file: "
        + str(known)
        + "\n",
    )
    fleets.write_text(content)
    monkeypatch.setenv("PATH", str(fakebin) + ":/usr/bin:/bin")
    monkeypatch.setattr(login, "_validate_token", lambda *_a, **_kw: (True, "authenticated"))
    result = renewal.renew_profile(
        "trial",
        force=True,
        fleets_config=str(fleets),
        runner=lambda argv: subprocess.run(argv, capture_output=True, text=True, timeout=8),
    )
    assert result["status"] == "renewed"
    assert load_profile("trial", include_token=True)["credential"]["token"] == TOKEN + "2"


def tunnel_case(setup, monkeypatch, reject_new=False):
    home, _ = setup
    key = home / "identity"
    key.write_text("fixture")
    key.chmod(0o600)
    known = home / "known_hosts"
    known.write_text("hub.example ssh-ed25519 fixture\n")
    spec = FleetSshSpec(
        fleet="test",
        fleet_name="test",
        agent="hub",
        target="operator@hub.example",
        port=2222,
        proxy_jump=None,
        identity_file=str(key),
        identity_ref=None,
        known_hosts_file=str(known),
        host_key_policy="strict",
        host_key_fingerprint=None,
        host_ca=None,
        supervisor="client-login",
        os_kind="linux",
        control_port=8789,
    )
    first = login._profile_manifest(
        manifest(),
        spec,
        profile="trial",
        local_port=48789,
        remote_host="127.0.0.1",
        remote_port=8789,
    )
    install_enrollment_manifest(first)
    events = []
    monkeypatch.setattr(login, "prepare_login_spec", lambda spec, *_a, **_kw: (spec, None))
    monkeypatch.setattr(login, "_read_state", lambda _: {})
    monkeypatch.setattr(login, "_port_open", lambda _: False)
    monkeypatch.setattr(login, "_state_for", lambda *_a, **_kw: {})
    process = SimpleNamespace(pid=9876, terminate=lambda: None, poll=lambda: None)
    monkeypatch.setattr(login, "_start_tunnel", lambda *_a, **_kw: process)
    monkeypatch.setattr(login, "_terminate_process", lambda _: None)
    monkeypatch.setattr(login, "_run_remote_action", lambda *_a, **_kw: None)

    def remote(*_a, **_kw):
        events.append("mint")
        return manifest(2)

    def validate(_url, token, **_kw):
        assert "mint" in events, "old bearer was required before SSH recovery"
        assert token == TOKEN + "2", "recovery authenticated the expired bearer"
        assert load_profile("trial", include_token=True)["credential"]["token"] == TOKEN + "1", (
            "installed before validation"
        )
        events.append("validate")
        return (False, "rejected") if reject_new else (True, "authenticated")

    monkeypatch.setattr(login, "_run_remote_json", remote)
    monkeypatch.setattr(login, "_validate_token", validate)
    return first, events


def test_02_expired_stopped_tunnel(setup, monkeypatch):
    first, events = tunnel_case(setup, monkeypatch)
    result = login.renew_login("trial", remote_mac="/managed/bin/mac")
    assert result["status"] == "renewed"
    assert events[0] == "mint" and "validate" in events
    stored = load_profile("trial", include_token=True)
    assert stored["connection"] == first["connection"] and stored["ssh"] == first["ssh"]


def test_03_rejected_new_token_not_installed(setup, monkeypatch):
    first, events = tunnel_case(setup, monkeypatch, reject_new=True)
    with pytest.raises(Exception):
        login.renew_login("trial", remote_mac="/managed/bin/mac")
    assert events == ["mint", "validate"]
    assert (
        load_profile("trial", include_token=True)["credential"]["token"]
        == first["credential"]["token"]
    )


def direct_case(setup, monkeypatch):
    _, fleets = setup
    first = manifest()
    install_enrollment_manifest(first)
    second = manifest(2)
    second["connection"] = {"api_url": "http://hub-local.example:8789", "mode": "direct"}
    monkeypatch.setattr(login, "_validate_token", lambda *_a, **_kw: (True, "authenticated"))
    result = SimpleNamespace(returncode=0, stdout=json.dumps(second), stderr="")
    return first, fleets, lambda _: result


def test_04_direct_route_identity_preserved(setup, monkeypatch):
    first, fleets, runner = direct_case(setup, monkeypatch)
    result = renewal.renew_profile("trial", force=True, fleets_config=str(fleets), runner=runner)
    stored = load_profile("trial", include_token=True)
    assert result["status"] == "renewed"
    assert stored["connection"] == first["connection"]
    assert stored["client_id"] == first["client_id"]


def test_05_scope_and_active_profile_preserved(setup, monkeypatch):
    first, fleets, runner = direct_case(setup, monkeypatch)
    install_enrollment_manifest(manifest(profile="other"))
    renewal.renew_profile("trial", force=True, fleets_config=str(fleets), runner=runner)
    assert active_profile_name() == "other"
    assert load_profile("trial")["credential"]["scopes"] == first["credential"]["scopes"]


def test_06_truthful_cli_failure(setup, monkeypatch, capsys):
    from mac.cli import main

    monkeypatch.setattr(
        renewal,
        "renew_due_profiles",
        lambda **_: {"counts": {"error": 1}, "profiles": [{"profile": "trial", "status": "error"}]},
    )
    assert main(["--json", "admin", "client", "renew-if-due"]) != 0
    assert "still authenticates" not in capsys.readouterr().err


def test_07_failure_isolation_and_no_secret(setup, monkeypatch):
    _, fleets, runner = direct_case(setup, monkeypatch)
    report = renewal.renew_due_profiles(
        profile_names=["missing", "trial"], force=True, fleets_config=str(fleets), runner=runner
    )
    statuses = {p["profile"]: p["status"] for p in report["profiles"]}
    assert statuses == {"missing": "error", "trial": "renewed"}
    assert TOKEN not in json.dumps(report)
