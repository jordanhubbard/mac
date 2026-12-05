import plistlib
from pathlib import Path

import pytest

from mac import credential_renewal_service as svc


def test_systemd_schedules_bounded_job_and_runs_first_check(tmp_path):
    calls = []
    units = {}

    def runner(argv):
        calls.append(argv)
        if argv[:3] == ["sudo", "-n", "install"]:
            units[Path(argv[-1]).name] = Path(argv[-2]).read_text()
        return 0, ""

    result = svc.install(
        source=tmp_path / "source",
        mac_home=tmp_path / ".mac",
        system="Linux",
        unit_dir=tmp_path,
        runner=runner,
    )
    assert result["first_run"] == "ok"
    assert "OnUnitActiveSec=1h" in units[svc.UNIT + ".timer"]
    assert "TimeoutStartSec=300" in units[svc.UNIT + ".service"]
    assert calls[-1][-2:] == ["start", svc.UNIT + ".service"]
    launcher = (tmp_path / ".mac/bin" / svc.UNIT).read_text()
    assert "renew-if-due" in launcher
    assert "mac.env" not in launcher  # avoid overriding profiles with stale env tokens


def test_launchd_is_scheduled_and_first_run_failure_is_fatal(tmp_path):
    calls = []

    def runner(argv):
        calls.append(argv)
        return (1, "not loaded") if argv[:2] == ["launchctl", "print"] else (0, "")

    result = svc.install(
        source=tmp_path,
        mac_home=tmp_path / ".mac",
        system="Darwin",
        agents_dir=tmp_path / "agents",
        runner=runner,
    )
    assert result["status"] == "ok"
    plist = plistlib.loads((tmp_path / "agents" / (svc.LABEL + ".plist")).read_bytes())
    assert plist["StartInterval"] == 3600
    assert plist["RunAtLoad"] is True
    assert calls[-1] == [str(tmp_path / ".mac/bin" / svc.UNIT)]
    with pytest.raises(RuntimeError, match="renewal service failed"):
        svc.install(
            source=tmp_path,
            mac_home=tmp_path / ".mac",
            system="Darwin",
            agents_dir=tmp_path / "agents",
            runner=lambda _: (1, "failed"),
        )


def test_fleet_update_installs_renewal_on_both_roles():
    script = (Path(__file__).resolve().parents[1] / "scripts/fleet-update").read_text()
    assert '"$VENV/bin/python" -m mac.credential_renewal_service' in script
    assert '"$venv/bin/python" -m mac.credential_renewal_service' in script


def test_fresh_unloaded_systemd_units_do_not_prevent_first_install(tmp_path):
    calls = []

    def runner(argv):
        calls.append(argv)
        if argv[:4] == ["sudo", "-n", "systemctl", "reset-failed"]:
            return 1, "Unit not loaded"
        return 0, ""

    result = svc.install(
        source=tmp_path,
        mac_home=tmp_path / ".mac",
        system="Linux",
        unit_dir=tmp_path,
        runner=runner,
    )
    assert result["first_run"] == "ok"
    assert ["sudo", "-n", "systemctl", "enable", "--now", svc.UNIT + ".timer"] in calls
    assert calls[-1] == ["sudo", "-n", "systemctl", "start", svc.UNIT + ".service"]


@pytest.mark.parametrize("failure", ["install", "daemon-reload", "enable", "start"])
def test_required_systemd_setup_and_execution_failures_remain_fatal(tmp_path, failure):
    def runner(argv):
        operation = argv[2] if argv[2] == "install" else argv[3]
        return (1, "failed") if operation in {failure, "reset-failed"} else (0, "")

    with pytest.raises(RuntimeError):
        svc.install(
            source=tmp_path,
            mac_home=tmp_path / ".mac",
            system="Linux",
            unit_dir=tmp_path,
            runner=runner,
        )
