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
