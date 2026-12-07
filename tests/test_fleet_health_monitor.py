import importlib.util
from pathlib import Path


def load_monitor():
    path = Path(__file__).parents[1] / "scripts" / "fleet-health-monitor.py"
    spec = importlib.util.spec_from_file_location("fleet_health_monitor", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_successful_probe_is_healthy_without_write_evidence():
    monitor = load_monitor()
    assert monitor.classify_soul_health(True, "probe succeeded", None) == (
        "OK",
        "probe succeeded",
    )


def test_failed_probe_with_recent_write_is_degraded_not_critical():
    monitor = load_monitor()
    level, detail = monitor.classify_soul_health(False, "probe timed out", 12.5, stale_after_min=90)
    assert level == "WARN"
    assert "recent fleet-PG write 12.5min ago" in detail


def test_failed_probe_with_stale_write_is_critical():
    monitor = load_monitor()
    level, detail = monitor.classify_soul_health(False, "failed to start", 120, stale_after_min=90)
    assert level == "CRIT"
    assert "last fleet-PG write 120.0min ago" in detail


def test_failed_probe_without_write_is_critical():
    monitor = load_monitor()
    assert monitor.classify_soul_health(False, "failed to start", None) == (
        "CRIT",
        "failed to start; no fleet-PG write found",
    )


def test_configured_soul_pg_url_reads_pg_url_argument(tmp_path):
    monitor = load_monitor()
    config = tmp_path / "config.yaml"
    config.write_text(
        "mcp_servers:"
        + chr(10)
        + "  soul:"
        + chr(10)
        + "    command: python"
        + chr(10)
        + "    args: [--pg-url, postgresql://fleet/db]"
        + chr(10)
    )
    assert monitor.configured_soul_pg_url(config) == "postgresql://fleet/db"


def _job(**overrides):
    job = {
        "id": "job-1",
        "name": "weekly-thinking",
        "enabled": True,
        "state": "scheduled",
        "schedule": {"kind": "cron", "expr": "0 9 * * 4"},
        "last_run_at": "2026-12-03T09:00:00+00:00",
        "next_run_at": "2026-12-10T09:00:00+00:00",
    }
    job.update(overrides)
    return job


def test_weekly_job_is_not_stale_between_expected_runs():
    import datetime

    monitor = load_monitor()
    now = datetime.datetime(2026, 12, 6, 12, tzinfo=datetime.timezone.utc)
    assert monitor.cron_job_is_stale(_job(), now=now) is None


def test_hourly_job_warns_only_after_expected_run_plus_grace():
    import datetime

    monitor = load_monitor()
    job = _job(
        name="hourly",
        schedule={"kind": "cron", "expr": "55 * * * *"},
        next_run_at="2026-12-06T10:55:00+00:00",
    )
    now = datetime.datetime(2026, 12, 6, 12, 30, tzinfo=datetime.timezone.utc)
    assert "missed expected run by 95min" == monitor.cron_job_is_stale(job, now=now)


def test_interval_job_uses_interval_when_next_run_is_missing():
    import datetime

    monitor = load_monitor()
    job = _job(
        schedule={"kind": "interval", "minutes": 60},
        last_run_at="2026-12-06T09:00:00+00:00",
        next_run_at=None,
    )
    now = datetime.datetime(2026, 12, 6, 11, 31, tzinfo=datetime.timezone.utc)
    assert "interval run overdue by 91min" == monitor.cron_job_is_stale(job, now=now)


def test_disabled_jobs_are_ignored():
    import datetime

    monitor = load_monitor()
    now = datetime.datetime(2026, 12, 20, tzinfo=datetime.timezone.utc)
    assert monitor.cron_job_is_stale(_job(enabled=False), now=now) is None


def test_orphaned_outputs_do_not_create_alerts(tmp_path):
    import datetime
    import json

    monitor = load_monitor()
    jobs_path = tmp_path / "jobs.json"
    jobs_path.write_text(json.dumps({"jobs": [_job()]}))
    (tmp_path / "orphaned-output.md").write_text("old output")
    now = datetime.datetime(2026, 12, 6, 12, tzinfo=datetime.timezone.utc)
    assert monitor.check_cron_staleness(jobs_path=jobs_path, now=now) == []


def test_peer_soul_probe_failure_uses_recent_write_as_warning():
    monitor = load_monitor()
    status = {"soul_running": False, "soul_detail": "bounded probe unavailable"}
    issue = monitor.classify_peer_soul_issue("peer", status, write_age_min=12)
    assert issue.startswith("WARN:soul_mcp:")
    assert "recent fleet-PG write 12.0min ago" in issue


def test_peer_soul_probe_failure_with_stale_write_is_critical():
    monitor = load_monitor()
    status = {"soul_running": False, "soul_detail": "sidecar exited"}
    issue = monitor.classify_peer_soul_issue("peer", status, write_age_min=180)
    assert issue.startswith("CRIT:soul_mcp:")
    assert "last fleet-PG write 180.0min ago" in issue


def test_peer_soul_success_has_no_issue():
    monitor = load_monitor()
    assert monitor.classify_peer_soul_issue("peer", {"soul_running": True}) is None


def test_latest_soul_write_falls_back_to_mac_python(monkeypatch, tmp_path):
    monitor = load_monitor()
    python = tmp_path / ".mac/venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text("")
    monkeypatch.setattr(monitor.pathlib.Path, "home", lambda: tmp_path)
    monkeypatch.setitem(__import__("sys").modules, "psycopg", None)

    class Result:
        returncode = 0
        stdout = "2026-12-07T08:00:00+00:00\n"

    monkeypatch.setattr(monitor.subprocess, "run", lambda *args, **kwargs: Result())
    import datetime

    now = datetime.datetime(2026, 12, 7, 8, 12, tzinfo=datetime.timezone.utc)
    assert monitor.latest_soul_write_age_minutes("peer", "postgresql://fleet/db", now) == 12
