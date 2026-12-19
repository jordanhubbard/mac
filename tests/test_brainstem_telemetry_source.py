"""A seven-day window must not imply fleet coverage on process fallback."""

import os
import uuid
from contextlib import nullcontext
from types import SimpleNamespace

import psycopg
import pytest

from mac.soul_brainstem import BrainstemTelemetry


class ReadCursor:
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=None):
        if self.rows is None:
            raise OSError("database unavailable")

    def fetchall(self):
        return self.rows


def telemetry_with_rows(rows):
    cursor = ReadCursor(rows)
    conn = SimpleNamespace(transaction=nullcontext, cursor=lambda: cursor)
    graph = SimpleNamespace(_agent="rocky", _connect=lambda: conn)
    return BrainstemTelemetry(graph=graph, clock=lambda: 1000.0)


def test_empty_postgres_window_is_authoritative_not_process_replay():
    telemetry = telemetry_with_rows([])
    try:
        # Retained memory may outlive database retention/operator maintenance.
        telemetry.record("hint_emitted", hint_chars=12)
        telemetry._pending.clear()
        summary = telemetry.summary()
        assert summary["totals"]["hint_emitted"] == 0
        assert summary["agents"] == {}
        assert summary["source"] == "postgres"
    finally:
        telemetry.close()


@pytest.mark.parametrize("rows", [None, [("natasha", "hint_emitted", 4, 16, 4)]])
def test_summary_source_distinguishes_read_failure_from_fleet_rows(rows):
    telemetry = telemetry_with_rows(rows)
    try:
        telemetry.record("hint_emitted", hint_chars=12)
        telemetry._pending.clear()
        summary = telemetry.summary()
        assert summary["source"] == ("process_buffer" if rows is None else "postgres")
        assert summary["totals"]["hint_emitted"] == (1 if rows is None else 4)
        assert set(summary["agents"]) == ({"rocky"} if rows is None else {"natasha"})
    finally:
        telemetry.close()


def test_postgres_restart_replay_reports_database_not_evicted_buffer():
    """Use an isolated schema; never touch fleet production telemetry."""
    schema = "brainstem_source_" + uuid.uuid4().hex
    conn = psycopg.connect(os.environ["MAC_TEST_PG_URL"], autocommit=True)
    writer = reader = None
    try:
        conn.execute(f'CREATE SCHEMA "{schema}"')
        conn.execute(f'SET search_path TO "{schema}"')
        graph = SimpleNamespace(_agent="replay", _connect=lambda: conn)
        writer = BrainstemTelemetry(graph=graph, max_events=1, flush_batch=1)
        writer.record("hint_emitted", hint_chars=12)
        writer.record("soul_link_succeeded")
        assert len(writer.events()) == 1
        writer.close()
        reader = BrainstemTelemetry(graph=graph)
        summary = reader.summary()
        assert summary["source"] == "postgres"
        assert summary["totals"]["hint_emitted"] == 1
        assert summary["totals"]["soul_link_succeeded"] == 1
        # Successful empty reads must not replay retained process events.
        conn.execute("TRUNCATE mac_brainstem_events")
        empty = writer.summary()
        assert empty["source"] == "postgres"
        assert empty["totals"]["soul_link_succeeded"] == 0
    finally:
        for telemetry in (writer, reader):
            if telemetry is not None:
                telemetry.close()
        conn.execute("SET search_path TO public")
        conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        conn.close()
