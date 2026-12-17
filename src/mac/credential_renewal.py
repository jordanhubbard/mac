"""Renew a client credential before it lapses, over the SSH trust root.

A client credential used to be a cliff. Both the hub and the client know
``expires_at`` a month in advance, and neither did anything with it: at the
instant it passed, the client simply stopped authenticating. On 2026-09-23 the
hub-admin credential lapsed mid-session and the hub answered every subsequent
call with "unknown bearer token", which names the wrong cause (see
``client_principals._expiry_reason_from_registry``).

The corrosive part is not the outage, it is what the outage teaches. If a
credential that expires is a credential that silently severs the fleet, then
every finite lifetime is an outage waiting for a date, and the rational
operator response is to set the lifetime enormous. The security property that
expiry exists to provide is then lost -- not because anyone decided short
credentials were wrong, but because the mechanism punished using them. Short
lifetimes are only adoptable when renewal is automatic and invisible, so that
is what this module provides.

**Why SSH and not an API route.** Renewal is authenticated by the *existing
SSH trust root*, the same channel that minted the credential in the first
place (``mac admin client enroll`` is documented "hub-local: invoke through
SSH"). The obvious alternative -- a hub endpoint that lets a caller renew
using its current bearer token -- was rejected deliberately: it would make a
leaked token self-perpetuating. Today a stolen credential is bounded by its
expiry; with token-authenticated self-renewal it could extend itself forever,
which converts a time-boxed compromise into an unbounded one. Requiring SSH
keeps the blast radius of a leaked API token exactly where it is now.

Renewal runs ``mac admin client renew`` on the hub over SSH and installs the
resulting manifest locally. The manifest carries a secret, so it travels
process-to-process over the SSH pipe and is never written to a temporary file,
echoed, or logged.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import shlex
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional

_LOG = logging.getLogger("mac.credential_renewal")

#: Fraction of a credential's lifetime after which renewal becomes due.
#: Half gives an equal span of retries between the first attempt and the hard
#: expiry, so a renewal that starts failing is reported while the current
#: credential still authenticates -- which is the entire point of not waiting
#: for the cliff.
DEFAULT_RENEW_AT_FRACTION = 0.5

#: Bounds for the configured fraction. The floor stops a typo from renewing on
#: every invocation; the ceiling keeps a meaningful retry window before expiry.
MIN_RENEW_AT_FRACTION = 0.05
MAX_RENEW_AT_FRACTION = 0.95


class CredentialRenewalError(RuntimeError):
    """Raised when a renewal cannot be planned or applied."""


def configured_renew_fraction(environ: Optional[Mapping[str, str]] = None) -> float:
    """Read ``MAC_CREDENTIAL_RENEW_AT_FRACTION``, falling back to the default.

    An unusable value falls back rather than refusing to renew: declining to
    renew because a setting is malformed would reproduce the exact failure
    this module exists to remove.
    """
    env = os.environ if environ is None else environ
    raw = str(env.get("MAC_CREDENTIAL_RENEW_AT_FRACTION") or "").strip()
    if not raw:
        return DEFAULT_RENEW_AT_FRACTION
    try:
        value = float(raw)
    except ValueError:
        _LOG.warning(
            "MAC_CREDENTIAL_RENEW_AT_FRACTION=%r is not a number; using %.2f",
            raw,
            DEFAULT_RENEW_AT_FRACTION,
        )
        return DEFAULT_RENEW_AT_FRACTION
    if not MIN_RENEW_AT_FRACTION <= value <= MAX_RENEW_AT_FRACTION:
        _LOG.warning(
            "MAC_CREDENTIAL_RENEW_AT_FRACTION=%s outside [%.2f, %.2f]; using %.2f",
            value,
            MIN_RENEW_AT_FRACTION,
            MAX_RENEW_AT_FRACTION,
            DEFAULT_RENEW_AT_FRACTION,
        )
        return DEFAULT_RENEW_AT_FRACTION
    return value


def _parse(value: Any) -> Optional[datetime]:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def renewal_status(
    credential: Mapping[str, Any],
    *,
    now: Optional[datetime] = None,
    fraction: Optional[float] = None,
) -> Dict[str, Any]:
    """Describe where a credential sits in its lifetime.

    Returns ``due`` (past the renewal point), ``expired``, the renewal
    instant, and seconds remaining. A credential with unparseable or missing
    timestamps is reported ``due`` so an unknown state is repaired rather than
    trusted -- an unrenewable credential fails loudly here instead of silently
    at some later request.
    """
    instant = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    ratio = configured_renew_fraction() if fraction is None else fraction
    issued_at = _parse(credential.get("issued_at"))
    expires_at = _parse(credential.get("expires_at"))
    if expires_at is None:
        return {
            "due": True,
            "expired": False,
            "reason": "credential has no usable expires_at",
            "renew_at": None,
            "expires_at": None,
            "remaining_seconds": None,
        }
    if issued_at is None or expires_at <= issued_at:
        # Without a usable issue time there is no lifetime to take a fraction
        # of; fall back to the fraction applied backwards from expiry over the
        # configured default lifetime rather than guessing a window.
        renew_at = expires_at
        reason = "credential has no usable issued_at; renewing on expiry"
    else:
        span = (expires_at - issued_at).total_seconds()
        renew_at = issued_at + (expires_at - issued_at) * ratio
        reason = "renewal point is %.0f%% through a %.0f day lifetime" % (
            ratio * 100,
            span / 86400.0,
        )
    return {
        "due": instant >= renew_at,
        "expired": instant >= expires_at,
        "reason": reason,
        "renew_at": renew_at.isoformat(),
        "expires_at": expires_at.isoformat(),
        "remaining_seconds": int((expires_at - instant).total_seconds()),
    }


@contextlib.contextmanager
def _principal_lock(
    *, fleet: str, client_id: str, scopes: Optional[Iterable[str]] = None
) -> Iterator[None]:
    from mac.client_profiles import ClientProfileError, _ensure_dir, _read_yaml, clients_root

    identity = (fleet, client_id)
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    root = clients_root()
    _ensure_dir(root)
    descriptor = os.open(root / (".principal-%s.renew.lock" % key), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name != "nt":
            os.fchmod(descriptor, 0o600)
        try:
            import fcntl
        except ImportError:  # pragma: no cover - fleet runtime hosts are POSIX
            pass
        else:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
        if scopes is not None:
            for path in root.glob("*.yaml"):
                try:
                    alias = _read_yaml(path)
                except ClientProfileError:
                    continue
                if (alias.get("fleet"), alias.get("client_id")) == identity and set(
                    (alias.get("credential") or {}).get("scopes") or []
                ) != set(scopes):
                    raise CredentialRenewalError(
                        "client aliases have inconsistent scopes; use a distinct client ID for different scopes"
                    )
        yield
    finally:
        os.close(descriptor)


@contextlib.contextmanager
def _profile_lock(profile_name: str) -> Iterator[None]:
    from mac.client_profiles import load_profile

    current = load_profile(profile_name)
    identity = (current.get("fleet"), current.get("client_id"))
    with _principal_lock(
        fleet=identity[0],
        client_id=identity[1],
        scopes=(current.get("credential") or {}).get("scopes") or [],
    ):
        latest = load_profile(profile_name)
        if (latest.get("fleet"), latest.get("client_id")) != identity:
            raise CredentialRenewalError("profile identity changed while waiting; retry renewal")
        yield


def _default_runner(argv: List[str]) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60
    )


def _renew_over_ssh(
    *,
    fleet: str,
    client_id: str,
    fleets_config: Optional[str],
    runner: Callable[[List[str]], Any],
) -> Dict[str, Any]:
    """Run the hub-local renew over SSH and return the enrollment manifest.

    The manifest contains the new token. It is returned in-process and must not
    be logged or written to disk by the caller.
    """
    from mac.fleet_ssh import FleetSshError, load_fleet_config, resolve_fleet_ssh, ssh_argv

    try:
        config = load_fleet_config(fleets_config)
        # Older direct enrollments stored the default-profile label as fleet.
        requested = None if fleet == "default" and fleet not in config.get("fleets", {}) else fleet
        hub = resolve_fleet_ssh(config, requested)
        # Share login's discovery contract, including managed venv installs.
        from mac.client_login import _REMOTE_MAC_PROBE

        command = (
            'mac_bin="$(' + _REMOTE_MAC_PROBE + ')" || exit 127; '
            'mac_bin=${mac_bin#MAC_BIN=}; exec "$mac_bin" '
            + shlex.join(["--json", "admin", "client", "renew", client_id])
        )
        argv = ssh_argv(hub, command, connect_timeout=10)
    except FleetSshError as exc:
        raise CredentialRenewalError(str(exc)) from exc
    result = runner(argv)
    if getattr(result, "returncode", 1) != 0:
        raise CredentialRenewalError(
            "hub renew for %s failed: %s"
            % (
                client_id,
                "SSH command exited %s; check hub executable and SSH access"
                % getattr(result, "returncode", "unknown"),
            )
        )
    stdout = getattr(result, "stdout", "") or ""
    for chunk in (stdout[stdout.find("{") :], stdout):
        if not chunk.strip():
            continue
        try:
            manifest = json.loads(chunk)
        except ValueError:
            continue
        if isinstance(manifest, Mapping) and manifest.get("credential"):
            return dict(manifest)
    raise CredentialRenewalError("hub renew for %s produced no enrollment manifest" % client_id)


def renew_profile(
    profile_name: Optional[str] = None,
    *,
    force: bool = False,
    dry_run: bool = False,
    fleets_config: Optional[str] = None,
    now: Optional[datetime] = None,
    fraction: Optional[float] = None,
    runner: Optional[Callable[[List[str]], Any]] = None,
) -> Dict[str, Any]:
    """Renew one client profile if it is past its renewal point.

    Idempotent and safe to run on a timer: a profile that is not yet due is a
    no-op. Never returns or logs the token -- only the resulting expiry.
    """
    from mac.client_profiles import install_enrollment_manifest, load_profile

    profile = load_profile(profile_name)
    name = str(profile.get("profile") or profile_name or "")
    credential = dict(profile.get("credential") or {})
    fleet = str(profile.get("fleet") or "")
    client_id = str(profile.get("client_id") or "")
    status = renewal_status(credential, now=now, fraction=fraction)
    base: Dict[str, Any] = {
        "profile": name,
        "client_id": client_id,
        "fleet": fleet,
        "expires_at": status["expires_at"],
        "renew_at": status["renew_at"],
        "expired": status["expired"],
        "due": status["due"],
    }
    if not status["due"] and not force:
        return {**base, "status": "not_due", "reason": status["reason"]}
    if not client_id:
        return {**base, "status": "error", "reason": "profile records no client_id"}
    if not fleet:
        # The hub's SSH coordinates are resolved from fleets.yaml by fleet
        # name; without one there is no route to renew over.
        return {**base, "status": "error", "reason": "profile records no fleet"}
    if dry_run:
        return {**base, "status": "would_renew", "reason": status["reason"]}

    with _profile_lock(name):
        # Re-read under the lock: a concurrent renewal may have already moved
        # this profile forward while we waited.
        current = load_profile(name)
        if current.get("client_id") != client_id or current.get("fleet") != fleet:
            raise CredentialRenewalError("profile identity changed while waiting; retry renewal")
        recheck = renewal_status(dict(current.get("credential") or {}), now=now, fraction=fraction)
        if not recheck["due"] and not force:
            return {
                **base,
                "status": "not_due",
                "reason": "renewed concurrently; profile is current",
                **{key: recheck[key] for key in ("expires_at", "renew_at", "expired", "due")},
            }
        if (current.get("connection") or {}).get("mode") == "ssh-tunnel":
            from mac.client_login import renew_login

            result = renew_login(name, _credential_locked=True)
            return {**base, **result, "previous_expires_at": status["expires_at"]}
        manifest = _renew_over_ssh(
            fleet=fleet,
            client_id=client_id,
            fleets_config=fleets_config,
            runner=runner or _default_runner,
        )
        if manifest.get("fleet") != fleet:
            raise CredentialRenewalError("renewal changed fleet identity")
        if manifest.get("client_id") != client_id or set(
            (manifest.get("credential") or {}).get("scopes") or []
        ) != set((current.get("credential") or {}).get("scopes") or []):
            raise CredentialRenewalError("renewal changed client identity or scopes")
        # Hub manifests describe hub-local transport. Retain this client's route.
        manifest.update(
            {key: current[key] for key in ("fleet", "connection", "ssh") if key in current}
        )
        from mac.client_login import _validate_token

        valid, reason = _validate_token(
            str((current.get("connection") or {}).get("api_url") or ""),
            str((manifest.get("credential") or {}).get("token") or ""),
            timeout=10,
        )
        if not valid:
            raise CredentialRenewalError("renewed credential failed validation (%s)" % reason)
        installed = install_enrollment_manifest(
            manifest,
            profile_override=name,
            activate=False,
            synchronize_aliases=True,
            _expected_profile=current,
        )
    new_expiry = str((manifest.get("credential") or {}).get("expires_at") or "")
    return {
        **base,
        "status": "renewed",
        "expires_at": new_expiry,
        "previous_expires_at": status["expires_at"],
        "credential_id": (manifest.get("credential") or {}).get("id"),
        "profile_path": installed.get("profile_path"),
        "backup": installed.get("backup"),
    }


def renew_due_profiles(
    *,
    profile_names: Optional[List[str]] = None,
    force: bool = False,
    dry_run: bool = False,
    fleets_config: Optional[str] = None,
    now: Optional[datetime] = None,
    fraction: Optional[float] = None,
    runner: Optional[Callable[[List[str]], Any]] = None,
) -> Dict[str, Any]:
    """Renew every due profile, reporting per-profile outcomes.

    One profile's failure never suppresses another's renewal: a fleet with a
    single unreachable hub route must not lose the renewals it could have
    completed.
    """
    from mac.client_profiles import list_profiles

    names = profile_names or [
        str(entry.get("profile") or "") for entry in list_profiles() if entry.get("profile")
    ]
    results: List[Dict[str, Any]] = []
    for name in names:
        try:
            results.append(
                renew_profile(
                    name,
                    force=force,
                    dry_run=dry_run,
                    fleets_config=fleets_config,
                    now=now,
                    fraction=fraction,
                    runner=runner,
                )
            )
        except Exception as exc:  # noqa: BLE001 - report per profile, keep going
            results.append({"profile": name, "status": "error", "reason": str(exc)})
    counts: Dict[str, int] = {}
    for entry in results:
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
    return {
        "schema": "mac.credential_renewal.report.v1",
        "renew_at_fraction": configured_renew_fraction() if fraction is None else fraction,
        "counts": counts,
        "profiles": results,
    }
