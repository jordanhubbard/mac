"""An accepting socket is not proof that the requested test database works."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/start-test-postgres.sh"


@pytest.fixture
def helper(tmp_path):
    shims = tmp_path / "bin"
    shims.mkdir()
    log = tmp_path / "commands"
    shim = """#!/bin/bash
name="${0##*/}"
printf '%s %s\\n' "$name" "$*" >> "$PROBE_LOG"
case "$name" in
  pg_dump) echo 'pg_dump (PostgreSQL) 17.0';;
  pg_isready) exit "$PROBE_READY_RC";;
  createdb) exit 0;;
  psql)
    case "$*" in
      *'SELECT 1'*)
        if [ "$PROBE_SQL_RC" != 0 ]; then
          echo "${PROBE_SQL_ERROR:-FATAL: could not open file global/pg_filenode.map}" >&2
          exit "$PROBE_SQL_RC"
        fi
        echo 1;;
      *max_connections*) echo 400;;
      *) echo 1024;;
    esac;;
  pg_ctl)
    printf 'pg_ctl-locale LC_ALL=%s LANG=%s args=%s\\n' \
      "${LC_ALL:-}" "${LANG:-}" "$*" >> "$PROBE_LOG"
    case "$*" in *status*) exit 1;; *) exit 0;; esac;;
  initdb) echo 'unexpected initdb invocation' >&2; exit 1;;
  docker|podman)
    [ "${PROBE_CONTAINER:-0}" = 1 ] || exit 1
    case "$*" in *psql*) exit "$PROBE_SQL_RC";; esac;;
  sleep) exit 0;;
esac
"""
    for name in (
        "pg_dump",
        "pg_isready",
        "psql",
        "createdb",
        "pg_ctl",
        "initdb",
        "docker",
        "podman",
        "sleep",
    ):
        path = shims / name
        path.write_text(shim)
        path.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{shims}:/usr/bin:/bin",
        "PROBE_LOG": str(log),
        "PROBE_READY_RC": "0",
        "PROBE_SQL_RC": "0",
        "MAC_TEST_PG_DATADIR": str(tmp_path / "data"),
        "MAC_TEST_PG_DB": "mac_readiness_probe",
        "MAC_TEST_PG_PORT": "15432",
    }
    env.pop("MAC_TEST_PG_URL", None)
    # A shell with no locale is the macOS failure mode (Homebrew postgresql@17
    # dies with "postmaster became multithreaded during startup"); clear the
    # caller's locale so only the script can supply a usable one.
    for marker in ("LANG", "LC_ALL", "LC_CTYPE"):
        env.pop(marker, None)

    def run(**overrides):
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env={**env, **overrides},
            capture_output=True,
            text=True,
            timeout=10,
        )

    return run, log, Path(env["MAC_TEST_PG_DATADIR"])


def test_accepting_but_unusable_local_server_does_not_emit_a_dsn(helper):
    run, log, _ = helper
    result = run(PROBE_SQL_RC="2")
    assert result.returncode != 0
    assert "MAC_TEST_PG_URL=" not in result.stdout
    assert "SQL" in result.stderr
    assert "docker" not in log.read_text()
    assert "initdb" not in log.read_text()


def test_dead_port_forward_is_reported_as_a_forward_not_a_broken_database(helper):
    """Docker Desktop can keep the container healthy while its 127.0.0.1
    forward drops every query. Naming that "failed SQL readiness ... check the
    database" sent an operator to inspect Postgres while the forward was the
    problem; the message has to separate the two."""
    run, log, _ = helper
    result = run(
        PROBE_SQL_RC="2",
        PROBE_SQL_ERROR=(
            'psql: error: connection to server at "127.0.0.1", port 15432 '
            "failed: server closed the connection unexpectedly"
        ),
    )
    assert result.returncode != 0
    assert "MAC_TEST_PG_URL=" not in result.stdout
    stderr = result.stderr.lower()
    assert "port forward" in stderr
    assert "broken database" in stderr
    assert "storage" not in stderr


@pytest.mark.parametrize(
    "complaint",
    [
        "fe_sendauth: no password supplied",
        "FATAL: password authentication failed for user probe",
        "FATAL: no pg_hba.conf entry for host 127.0.0.1, user probe",
        "fe_sendauth: error sending password authentication",
    ],
)
def test_authentication_failure_is_not_a_dead_port_forward(helper, complaint):
    run, log, _ = helper
    error = f"psql: error: connection to server at localhost, port 15432 failed: {complaint}"
    result = run(PROBE_SQL_RC="2", PROBE_SQL_ERROR=error)
    assert result.returncode != 0
    assert not result.stdout
    assert error in result.stderr
    assert "authentication" in result.stderr.lower()
    assert "Restart Docker" not in result.stderr
    assert "dead port forward" not in result.stderr
    commands = log.read_text()
    assert "docker" not in commands
    assert "podman" not in commands
    assert "initdb" not in commands


def test_native_pg_ctl_start_gets_a_utf8_locale(helper):
    """Homebrew postgresql@17 refuses pg_ctl start under an unset/invalid
    LC_ALL ("postmaster became multithreaded during startup"). The postmaster
    inherits pg_ctl's locale, not initdb's, so the native start has to set it."""
    run, log, data = helper
    data.mkdir()
    (data / "PG_VERSION").write_text("17\n")
    result = run(PROBE_READY_RC="1")
    assert result.returncode == 0, result.stderr
    starts = [
        line
        for line in log.read_text().splitlines()
        if line.startswith("pg_ctl-locale ") and " start" in line
    ]
    assert starts, log.read_text()
    assert all("UTF-8" in line or "utf8" in line for line in starts), starts


def test_healthy_local_database_requires_successful_sql(helper):
    run, log, _ = helper
    result = run()
    assert result.returncode == 0, result.stderr
    assert "@127.0.0.1:15432/mac_readiness_probe" in result.stdout
    assert "SELECT 1" in log.read_text()


def test_explicit_database_configuration_is_passed_through_without_probe(helper):
    run, log, _ = helper
    url = "postgresql://user:private-probe-password@127.0.0.1:15432/specified_database"
    result = run(MAC_TEST_PG_URL=url)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"export MAC_TEST_PG_URL={url}"
    assert "private-probe-password" not in result.stderr + log.read_text()
    assert "psql" not in log.read_text()


def test_missing_version_does_not_authorize_deleting_existing_storage(helper):
    run, log, data = helper
    data.mkdir()
    sentinel = data / "postmaster.pid"
    sentinel.write_text("424242\noperator-owned evidence\n")
    result = run(PROBE_READY_RC="1")
    assert result.returncode != 0
    assert sentinel.read_text() == "424242\noperator-owned evidence\n"
    assert "initdb" not in log.read_text()
    assert "preserv" in result.stderr.lower()


def test_native_start_success_does_not_replace_sql_readiness(helper):
    run, log, data = helper
    data.mkdir()
    (data / "PG_VERSION").write_text("17\n")
    result = run(PROBE_READY_RC="1", PROBE_SQL_RC="2")
    assert result.returncode != 0
    assert not result.stdout
    assert "SELECT 1" in log.read_text()
    assert (data / "PG_VERSION").read_text() == "17\n"


def test_accepting_existing_container_needs_sql_and_is_not_deleted_on_failure(helper):
    run, log, data = helper
    data.mkdir()
    sentinel = data / "preserve-me"
    sentinel.write_text("unrelated storage")
    result = run(PROBE_READY_RC="1", PROBE_SQL_RC="2", PROBE_CONTAINER="1")
    assert result.returncode != 0
    assert not result.stdout
    commands = log.read_text()
    assert "psql -X -w -U postgres -d mac_readiness_probe" in commands
    assert "docker rm" not in commands
    assert "podman rm" not in commands
    assert sentinel.read_text() == "unrelated storage"


def test_healthy_existing_container_queries_requested_database(helper):
    run, log, _ = helper
    result = run(PROBE_READY_RC="1", PROBE_CONTAINER="1")
    assert result.returncode == 0, result.stderr
    assert "postgresql://postgres:test@127.0.0.1:15432/mac_readiness_probe" in result.stdout
    assert "psql -X -w -U postgres -d mac_readiness_probe" in log.read_text()
