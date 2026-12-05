"""Install bounded periodic client renewal on Linux and macOS."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import plistlib
import shlex
from pathlib import Path

from mac.fleet_context_service import Runner, _write_if_changed, run

UNIT = "mac-credential-renewal"
LABEL = "com.mac.credential-renewal"
INTERVAL_SECONDS = 3600


def install(
    *,
    source: Path,
    mac_home: Path | None = None,
    system: str | None = None,
    unit_dir: Path = Path("/etc/systemd/system"),
    agents_dir: Path | None = None,
    runner: Runner = run,
) -> dict:
    from mac.mac_paths import mac_home as default_home

    home = mac_home or default_home()
    home.joinpath("logs").mkdir(parents=True, exist_ok=True)
    launcher = home / "bin" / UNIT
    # Explicit interpreter/source avoids PATH and editable-install ambiguity.
    script = (
        "#!/bin/sh\nset -eu\nexport MAC_HOME=%s\nexport PYTHONPATH=%s\nexec %s -m mac.cli admin client renew-if-due\n"
        % (
            shlex.quote(str(home)),
            shlex.quote(str(source / "src")),
            shlex.quote(str(home / "venv/bin/python")),
        )
    )
    _write_if_changed(launcher, script, 0o700)
    system = system or platform.system()
    if system == "Linux":
        import tempfile

        units = {
            UNIT + ".service": (
                "[Unit]\nDescription=Renew MAC client credentials\nWants=network-online.target\nAfter=network-online.target\n"
                "[Service]\nType=oneshot\nUser=%s\nEnvironment=HOME=%s\nExecStart=%s\nTimeoutStartSec=300\nKillMode=process\nUMask=0077\n"
                % (getpass.getuser(), str(home.parent), shlex.quote(str(launcher)))
            ),
            UNIT + ".timer": (
                "[Unit]\nDescription=Renew MAC client credentials hourly\n"
                "[Timer]\nOnBootSec=2min\nOnUnitActiveSec=1h\nRandomizedDelaySec=60\n"
                "[Install]\nWantedBy=timers.target\n"
            ),
        }
        for name, content in units.items():
            with tempfile.NamedTemporaryFile("w", delete=False) as tmp:
                tmp.write(content)
            try:
                rc, _ = runner(
                    ["sudo", "-n", "install", "-m", "0644", tmp.name, str(unit_dir / name)]
                )
            finally:
                os.unlink(tmp.name)
            if rc:
                raise RuntimeError("installing renewal unit failed")
        commands = [
            ["sudo", "-n", "systemctl", "daemon-reload"],
            ["sudo", "-n", "systemctl", "reset-failed", UNIT + ".service", UNIT + ".timer"],
            ["sudo", "-n", "systemctl", "enable", "--now", UNIT + ".timer"],
            ["sudo", "-n", "systemctl", "start", UNIT + ".service"],
        ]
    elif system == "Darwin":
        plist = (agents_dir or Path.home() / "Library/LaunchAgents") / (LABEL + ".plist")
        content = plistlib.dumps(
            {
                "Label": LABEL,
                "ProgramArguments": [str(launcher)],
                "StartInterval": INTERVAL_SECONDS,
                "RunAtLoad": True,
                "ProcessType": "Background",
                "ExitTimeOut": 300,
                "StandardOutPath": str(home / "logs/credential-renewal.log"),
                "StandardErrorPath": str(home / "logs/credential-renewal.log"),
            }
        ).decode()
        changed = _write_if_changed(plist, content, 0o600)
        domain = "gui/%d" % os.getuid()
        loaded = runner(["launchctl", "print", domain + "/" + LABEL])[0] == 0
        if loaded and changed:
            rc, _ = runner(["launchctl", "bootout", domain + "/" + LABEL])
            if rc:
                raise RuntimeError("unloading old renewal agent failed")
            loaded = False
        commands = [] if loaded else [["launchctl", "bootstrap", domain, str(plist)]]
        # Validate an actual run now, not merely successful plist registration.
        commands.append([str(launcher)])
    else:
        raise RuntimeError("unsupported renewal service platform: " + system)
    for command in commands:
        rc, _ = runner(command)
        if rc and command[:4] != ["sudo", "-n", "systemctl", "reset-failed"]:
            raise RuntimeError("renewal service failed: " + " ".join(command[:5]))
        # Fresh systemd units cannot be reset before their first load; the
        # required enable/start operations above establish actual readiness.
    return {
        "status": "ok",
        "service": UNIT,
        "interval_seconds": INTERVAL_SECONDS,
        "source": str(source),
        "first_run": "ok",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = install(source=args.source.resolve())
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
