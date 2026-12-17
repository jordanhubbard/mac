import json
import os
import subprocess
import sys
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import psycopg
from psycopg import sql
import pytest

from mac.soul_brainstem import BrainstemTelemetry


@pytest.mark.parametrize("kind", sorted(BrainstemTelemetry._KINDS))
def test_summary_counts_every_kind_in_memory_and_database(kind):
    telemetry = BrainstemTelemetry(agent="fixture", clock=lambda: 1000.0)
    try:
        telemetry.record(kind)
        assert telemetry.summary()["totals"][kind] == 1
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value.fetchall.return_value = [
            ("fixture", kind, 3, 0, 0)
        ]
        telemetry._connection = lambda: conn
        assert telemetry.summary()["totals"][kind] == 3
    finally:
        telemetry.close()


def test_cold_legacy_summary_needs_no_payload_column_or_write():
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = [("legacy", "hint_emitted", 2, 8, 2)]
    telemetry = BrainstemTelemetry(graph=SimpleNamespace(_connect=lambda: conn))
    try:
        assert telemetry.summary()["totals"]["hint_emitted"] == 2
        cursor.executemany.assert_not_called()
        assert all(call.args[0].startswith("SELECT") for call in cursor.execute.call_args_list)
    finally:
        telemetry.close()


def test_unknown_persisted_kind_preserves_known_counts():
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value = [
        ("fixture", "future_event", 2, 0, 0),
        ("fixture", "outcome_observed", 1, 0, 0),
    ]
    telemetry = BrainstemTelemetry(graph=SimpleNamespace(_connect=lambda: conn))
    try:
        summary = telemetry.summary()
        assert summary["agents"]["fixture"]["future_event"] == 2
        assert summary["totals"]["outcome_observed"] == 1
    finally:
        telemetry.close()


@pytest.mark.postgres
def test_legacy_payload_and_cold_summary_survive_new_process(pg_dsn):
    dsn = pg_dsn
    schema = "test_telemetry_" + uuid.uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            with psycopg.connect(dsn, options="-c search_path=" + schema) as conn:
                conn.execute(
                    "CREATE TABLE mac_brainstem_events ("
                    "observed_at timestamptz NOT NULL, agent text NOT NULL, "
                    "kind text NOT NULL, hint_chars integer NOT NULL DEFAULT 0, "
                    "hint_tokens_approx integer NOT NULL DEFAULT 0)"
                )
                conn.execute(
                    "INSERT INTO mac_brainstem_events (observed_at, agent, kind) "
                    "VALUES (now(), %s, %s)",
                    ("legacy", "hint_emitted"),
                )
            with psycopg.connect(dsn, options="-c search_path=" + schema) as conn:
                telemetry = BrainstemTelemetry(
                    agent="fixture", graph=SimpleNamespace(_connect=lambda: conn)
                )
                detail = dict(
                    schema="mac.contact-surface-experiment.v1",
                    assignment_id="synthetic-assignment",
                    episode_id="synthetic-episode",
                    task_id="synthetic-task",
                    arm="control",
                    assigned=True,
                    metric="accepted_task_evidence",
                    value=True,
                    evidence_id="synthetic-evidence",
                    intervention_id=None,
                )
                for kind in sorted(telemetry._KINDS):
                    telemetry.record(kind, **detail)
                expected = telemetry.events()
                telemetry.close()
                assert not telemetry._pending
            env = {**os.environ, "TELEMETRY_TEST_SCHEMA": schema}
            result = subprocess.run(
                [sys.executable, __file__, "read-persisted"],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            )
            observed = json.loads(result.stdout)
            assert observed["events"] == expected
            assert observed["legacy"] == {}
            for kind in telemetry._KINDS:
                assert observed["summary"]["agents"]["fixture"][kind] == 1
            assert observed["summary"]["agents"]["legacy"]["hint_emitted"] == 1
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
            assert (
                admin.execute(
                    "SELECT count(*) FROM information_schema.schemata WHERE schema_name=%s",
                    (schema,),
                ).fetchone()[0]
                == 0
            )


def _read_persisted():
    with psycopg.connect(
        os.environ["MAC_TEST_PG_URL"],
        options="-c search_path=" + os.environ["TELEMETRY_TEST_SCHEMA"],
    ) as conn:
        telemetry = BrainstemTelemetry(graph=SimpleNamespace(_connect=lambda: conn))
        summary = telemetry.summary()
        with conn.transaction():
            rows = conn.execute(
                "SELECT payload FROM mac_brainstem_events WHERE agent=%s ORDER BY kind",
                ("fixture",),
            ).fetchall()
            legacy = conn.execute(
                "SELECT payload FROM mac_brainstem_events WHERE agent=%s", ("legacy",)
            ).fetchone()[0]
        telemetry.close()
    print(json.dumps(dict(summary=summary, events=[row[0] for row in rows], legacy=legacy)))


if __name__ == "__main__":
    _read_persisted()
