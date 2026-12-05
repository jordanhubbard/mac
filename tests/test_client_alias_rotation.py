"""Exercise credential rotation against real isolated principal registries and profile stores."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from mac import client_login, client_profiles, credential_renewal, local_console
from mac.client_principals import (
    ClientPrincipalProvider,
    ClientPrincipalStore,
    _token_hash,
    enrollment_manifest,
)


try:
    import fcntl
except ImportError:
    fcntl = None

pytestmark = pytest.mark.skipif(fcntl is None, reason="native file locks require POSIX")


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("MAC_HOME", str(tmp_path / ".mac"))
    for key in ("MAC_CLIENT_PROFILES_DIR", "MAC_CLIENT_CREDENTIALS_DIR"):
        monkeypatch.delenv(key, raising=False)
    store = ClientPrincipalStore(tmp_path / "first-registry.json")
    issued = store.enroll("laptop", fleet="first", scopes=["read"])
    for alias in ("selected", "sibling"):
        client_profiles.install_enrollment_manifest(
            enrollment_manifest(issued), profile_override=alias, activate=alias == "sibling"
        )
    return store


def authenticated(store, name):
    profile = client_profiles.load_profile(name, include_token=True)
    return (
        _token_hash(profile["credential"]["token"]) in ClientPrincipalProvider(store.path).tokens()
    )


def invoke_console(action):
    if action == "renew":
        return client_login.renew_local_console_login("selected")
    return client_login.local_console_login(
        profile="selected",
        client_id="laptop",
        fleet="first",
        scopes=["read"],
        rotate=True,
        api_url=client_profiles.load_profile("selected")["connection"]["api_url"],
    )


@pytest.mark.parametrize(
    ("action", "missing_original"), [("renew", False), ("renew", True), ("enroll", False)]
)
def test_console_rotates_compatible_aliases(hub, monkeypatch, action, missing_original):
    if missing_original:
        credential = client_profiles.load_profile("selected")["credential"]
        (client_profiles.clients_root() / credential["path"]).unlink()
    actions = []

    def socket(request, **_):
        actions.append(request["action"])
        if request["action"] == "renew":
            return enrollment_manifest(hub.renew(request["client_id"]))
        assert request["rotate"]
        return enrollment_manifest(
            hub.enroll(
                request["client_id"], fleet=request["fleet"], scopes=request["scopes"], rotate=True
            )
        )

    def validate(_url, token, **_):
        return _token_hash(token) in ClientPrincipalProvider(hub.path).tokens(), "registry"

    monkeypatch.setattr(local_console, "request_local_console", socket)
    monkeypatch.setattr(client_login, "_validate_token", validate)
    result = invoke_console(action)
    assert result["status"] == ("renewed" if action == "renew" else "logged_in")
    assert actions == [action]
    assert authenticated(hub, "selected")
    assert authenticated(hub, "sibling")
    if action == "renew":
        assert client_profiles.active_profile_name() == "sibling"


@pytest.mark.parametrize(
    ("action", "failure"),
    [
        ("renew", "before_issue"),
        ("renew", "after_issue"),
        ("renew", "scope"),
        ("renew", "client"),
        ("renew", "fleet"),
        ("enroll", "after_issue"),
    ],
)
def test_console_rotation_failure_preserves_recovery_authority(hub, monkeypatch, action, failure):
    previous = {n: client_profiles.load_profile(n) for n in ("selected", "sibling")}
    actions = []
    validations = []
    issued_hashes = []
    provider = ClientPrincipalProvider(hub.path)

    def socket(request, **_):
        actions.append(request["action"])
        if request["action"] == "revoke":
            return hub.revoke("laptop")
        if failure == "before_issue":
            raise local_console.LocalConsoleError("injected socket denial")
        # The isolated issuer really rotates or creates the returned identity.
        # Each mismatch has a well-formed manifest and a valid registry bearer.
        issued = hub.enroll(
            "other" if failure == "client" else "laptop",
            fleet="second" if failure == "fleet" else "first",
            scopes=["read", "dispatch"] if failure == "scope" else ["read"],
            rotate=True,
        )
        issued_hashes.append(_token_hash(issued.token))
        return enrollment_manifest(issued)

    def validate(_url, token, **_):
        validations.append(True)
        return _token_hash(token) in provider.tokens() and failure != "after_issue", "fixture"

    monkeypatch.setattr(local_console, "request_local_console", socket)
    monkeypatch.setattr(client_login, "_validate_token", validate)
    with pytest.raises(client_login.ClientLoginError):
        invoke_console(action)
    assert actions == [action]
    assert bool(validations) == (failure == "after_issue")
    assert client_profiles.active_profile_name() == "sibling"
    for name, value in previous.items():
        assert client_profiles.load_profile(name) == value
    if failure == "before_issue":
        assert authenticated(hub, "selected") and authenticated(hub, "sibling")
    else:
        assert issued_hashes[0] in provider.tokens()


@pytest.mark.parametrize("change", ["rebind", "remove", "supersede"])
def test_selected_profile_changed_during_validation_wins(hub, tmp_path, monkeypatch, change):
    second = ClientPrincipalStore(tmp_path / "second-registry.json")
    other = enrollment_manifest(second.enroll("other", fleet="second", scopes=["read"]))
    checking = threading.Event()
    release = threading.Event()

    # Early forced rotation can leave a long interval before an ordinary timer retry.
    assert credential_renewal.renew_profile("sibling", dry_run=True)["status"] == "not_due"

    def validate(_url, token, **_):
        accepted = _token_hash(token) in ClientPrincipalProvider(hub.path).tokens()
        checking.set()
        # The hub checked the bearer before a concurrent change, but its response
        # reaches the client after the local change commits.
        assert release.wait(timeout=5), "timed out waiting for explicit local profile change"
        return accepted, "registry"

    monkeypatch.setattr(
        credential_renewal, "_renew_over_ssh", lambda **_: enrollment_manifest(hub.renew("laptop"))
    )
    monkeypatch.setattr(client_login, "_validate_token", validate)
    with ThreadPoolExecutor(max_workers=1) as pool:
        rotation = pool.submit(credential_renewal.renew_profile, "selected", force=True)
        try:
            assert checking.wait(timeout=5)
            if change == "rebind":
                client_profiles.install_enrollment_manifest(
                    other, profile_override="selected", activate=False
                )
            elif change == "remove":
                client_profiles.remove_profile("selected")
            else:
                # A separate trusted client can issue and install a newer version.
                newest = enrollment_manifest(hub.renew("laptop"))
                client_profiles.install_enrollment_manifest(
                    newest, profile_override="selected", activate=False, synchronize_aliases=True
                )
        finally:
            release.set()
        with pytest.raises(client_profiles.ClientProfileError):
            rotation.result(timeout=5)
    if change == "rebind":
        assert authenticated(second, "selected")
        assert client_profiles.load_profile("selected")["fleet"] == "second"
    elif change == "remove":
        assert "selected" not in {p["profile"] for p in client_profiles.list_profiles()}
    else:
        assert authenticated(hub, "selected")
    assert credential_renewal.renew_profile("sibling", dry_run=True)["status"] == "not_due"
    assert authenticated(hub, "sibling"), "a compatible sibling was left with an invalid bearer"


def test_sibling_rebind_cannot_be_overwritten_during_alias_publication(hub, tmp_path, monkeypatch):
    second = ClientPrincipalStore(tmp_path / "second-registry.json")
    replacement = enrollment_manifest(second.enroll("other", fleet="second", scopes=["read"]))
    rotated = enrollment_manifest(hub.renew("laptop"))
    sampled = threading.Event()
    contended_or_committed = threading.Event()
    role = threading.local()
    atomic_write = client_profiles._atomic_text
    flock = fcntl.flock

    def write(path, value, **kwargs):
        if getattr(role, "renewing", False) and path.name == "sibling.yaml":
            sampled.set()
            assert contended_or_committed.wait(timeout=5)
        return atomic_write(path, value, **kwargs)

    def observe_lock(descriptor, flags):
        if getattr(role, "rebinding", False) and flags == fcntl.LOCK_EX:
            try:
                return flock(descriptor, flags | fcntl.LOCK_NB)
            except BlockingIOError:
                # Confirm real lock contention so correctness does not depend on a sleep.
                contended_or_committed.set()
        return flock(descriptor, flags)

    def publish():
        role.renewing = True
        client_profiles.install_enrollment_manifest(
            rotated, profile_override="selected", activate=False, synchronize_aliases=True
        )

    def rebind():
        assert sampled.wait(timeout=5)
        role.rebinding = True
        client_profiles.install_enrollment_manifest(
            replacement, profile_override="sibling", activate=False
        )
        contended_or_committed.set()

    monkeypatch.setattr(client_profiles, "_atomic_text", write)
    monkeypatch.setattr(fcntl, "flock", observe_lock)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(publish), pool.submit(rebind)]
        for future in futures:
            future.result(timeout=10)
    assert authenticated(hub, "selected")
    assert authenticated(second, "sibling")
    assert client_profiles.load_profile("sibling")["client_id"] == "other"
