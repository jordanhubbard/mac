import importlib.util
import sqlite3
from pathlib import Path


def _load_module():
    path = Path(__file__).parents[1] / "scripts" / "natasha-slack-ingest.py"
    spec = importlib.util.spec_from_file_location("natasha_slack_ingest", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_ingest_archives_once_and_writes_canonical_soul_node(monkeypatch, tmp_path):
    ingest = _load_module()
    ingest.SLACK_DIR = tmp_path
    ingest.DB_PATH = tmp_path / "messages.db"
    ingest.CURSOR_FILE = tmp_path / "cursor.txt"
    ingest.COUNTER_FILE = tmp_path / "counter.txt"
    message = {"ts": "1796439600.000001", "user": "U1", "text": "Natasha, please inspect this"}
    monkeypatch.setattr(ingest, "_fetch_history", lambda oldest: [message])
    monkeypatch.setattr(ingest, "_resolve_username", lambda user_id: "Reto")

    writes = []
    monkeypatch.setattr(ingest, "_add_soul_node", lambda *args: writes.append(args) or True)

    first = ingest.ingest()
    second = ingest.ingest()

    assert first["stored_new"] == 1
    assert second["stored_new"] == 0
    assert len(writes) == 1
    assert writes[0][0] == "slk1"
    with sqlite3.connect(ingest.DB_PATH) as con:
        assert con.execute("SELECT soul_id FROM messages").fetchone() == ("slk1",)


def test_soul_write_uses_pg_schema_without_title(monkeypatch):
    ingest = _load_module()
    captured = {}

    class FakePG:
        @staticmethod
        def upsert_node(*args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            return True

    monkeypatch.setitem(__import__("sys").modules, "pg_memory", FakePG)
    assert ingest._add_soul_node("slk9", "hello", "Reto", "1796439600.0", False)
    assert "title" not in captured["kwargs"]
    assert captured["kwargs"]["pinned"] is False
    assert captured["args"][0] == "slk9"


def test_notable_slack_archive_is_never_pinned_or_unread(monkeypatch):
    ingest = _load_module()
    captured = {}

    class FakePG:
        @staticmethod
        def upsert_node(*args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            return True

    monkeypatch.setitem(__import__("sys").modules, "pg_memory", FakePG)
    assert ingest._add_soul_node(
        "slk10", "Natasha, please inspect this", "Reto", "1796439600.0", True
    )
    assert captured["kwargs"]["pinned"] is False
    assert "unread" not in captured["kwargs"]["tags"]
