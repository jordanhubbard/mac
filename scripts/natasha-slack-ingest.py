#!/usr/bin/env python3
"""
natasha-slack-ingest.py

Fetches recent messages from the rockyandfriends Slack channel,
stores them in a local SQLite DB (inspectable), and pins notable
messages as short-ID soul graph nodes (slk<N>) so they surface
at session start.

Short ID scheme: slk<N> — counter in ~/.mac/data/natasha-slack/counter.txt
Cursor (last ts) in: ~/.mac/data/natasha-slack/cursor.txt
SQLite DB: ~/.mac/data/natasha-slack/messages.db

Also handles TODO nodes: writes pinned todo:<tag> soul graph nodes
for the fleet and for Natasha, so they appear in top(8) at session start.
"""

import json
import os
import sqlite3
import sys
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

SLACK_DIR = Path.home() / ".mac" / "data" / "natasha-slack"
DB_PATH = SLACK_DIR / "messages.db"
CURSOR_FILE = SLACK_DIR / "cursor.txt"
COUNTER_FILE = SLACK_DIR / "counter.txt"
CHANNEL_ID = "C0AMSBEU7CJ"  # rockyandfriends
LIMIT = 50  # messages per fetch

# Canonical fleet soul graph client (Postgres-backed).
_mac_lib = Path.home() / ".mac" / "src" / "mac" / "lib" / "memory_graph"
sys.path.insert(0, str(_mac_lib))


# Slack token from env (loaded from ~/.hermes/.env by caller, or set here)
def _slack_token() -> str:
    t = os.environ.get("SLACK_BOT_TOKEN", "")
    if not t:
        env_file = Path.home() / ".hermes" / ".env"
        if env_file.exists():
            for line in env_file.read_text().splitlines():
                if line.startswith("SLACK_BOT_TOKEN="):
                    t = line.split("=", 1)[1].strip()
                    break
    return t


# Bot/agent user IDs to skip (noise from ourselves)
BOT_IDS = {"agent_natasha", "natasha"}


# ---------------------------------------------------------------------------
# SQLite schema
# ---------------------------------------------------------------------------


def _db_connect() -> sqlite3.Connection:
    SLACK_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE IF NOT EXISTS messages (
            ts          TEXT PRIMARY KEY,
            channel     TEXT NOT NULL,
            user_id     TEXT,
            user_name   TEXT,
            text        TEXT,
            thread_ts   TEXT,
            is_reply    INTEGER DEFAULT 0,
            raw_json    TEXT,
            indexed_at  TEXT,
            soul_id     TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_messages_ts ON messages(ts DESC);
        CREATE INDEX IF NOT EXISTS idx_messages_user ON messages(user_id);
        CREATE INDEX IF NOT EXISTS idx_messages_soul ON messages(soul_id);
    """)
    con.commit()
    return con


# ---------------------------------------------------------------------------
# Slack API
# ---------------------------------------------------------------------------


def _slack_get(method: str, params: dict) -> dict:
    token = _slack_token()
    if not token:
        raise RuntimeError("SLACK_BOT_TOKEN not found")
    qs = "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, v in params.items())
    url = f"https://slack.com/api/{method}?{qs}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def _fetch_history(oldest: str | None) -> list[dict]:
    params = {"channel": CHANNEL_ID, "limit": LIMIT}
    if oldest:
        params["oldest"] = oldest
    data = _slack_get("conversations.history", params)
    if not data.get("ok"):
        raise RuntimeError(f"Slack API error: {data.get('error', '?')}")
    return data.get("messages", [])


def _resolve_username(user_id: str) -> str:
    try:
        data = _slack_get("users.info", {"user": user_id})
        if data.get("ok"):
            u = data["user"]
            return u.get("real_name") or u.get("name") or user_id
    except Exception:
        pass
    return user_id


# ---------------------------------------------------------------------------
# Counter helpers
# ---------------------------------------------------------------------------


def _read_cursor() -> str | None:
    if CURSOR_FILE.exists():
        return CURSOR_FILE.read_text().strip() or None
    return None


def _write_cursor(ts: str):
    CURSOR_FILE.write_text(ts)


def _next_slack_id() -> str:
    if COUNTER_FILE.exists():
        n = int(COUNTER_FILE.read_text().strip() or "0")
    else:
        n = 0
    n += 1
    COUNTER_FILE.write_text(str(n))
    return f"slk{n}"


# ---------------------------------------------------------------------------
# Soul graph
# ---------------------------------------------------------------------------


def _add_soul_node(short_id: str, text: str, user_name: str, ts: str, is_notable: bool) -> bool:
    """Write one canonical soul_nodes row; never touch the retired SQLite graph."""
    try:
        import pg_memory as pg

        dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
        ts_fmt = dt.strftime("%Y-%m-%dT%H:%M")
        snippet = text[:200].replace("\n", " ")
        content = (
            f"SLACK MESSAGE {short_id}\n"
            f"[{ts_fmt}] {user_name}: {snippet}\n\n"
            f"Channel: #rockyandfriends ({CHANNEL_ID})\n"
            f"Full message in Slack DB: ts={ts}"
        )
        tags = [f"slack:{short_id}", "slack", "channel:rockyandfriends", "visibility:personal"]

        # pg_memory maps exactly to soul_nodes. It has no title field, by design.
        return pg.upsert_node(
            short_id,
            content,
            kind="memory",
            tags=tags,
            # Slack rows are an archive, not an urgency queue.  Notable user
            # requests are promoted separately into pinned TODO nodes below;
            # pinning the archive copy lets recurring bot output bury identity.
            pinned=False,
            created_at=dt.isoformat(),
        )
    except Exception as e:
        print(f"  [warn] soul graph write failed for {short_id}: {e}", file=sys.stderr)
        return False


# ---------------------------------------------------------------------------
# TODO node management
# ---------------------------------------------------------------------------


def write_todo(tag: str, body: str, pinned: bool = True) -> str | None:
    """Write a TODO through the canonical Postgres soul-node schema."""
    try:
        import pg_memory as pg

        node_id = f"todo:natasha:{tag}"
        ok = pg.upsert_node(
            node_id,
            f"TODO [{tag}]\n{body}",
            kind="memory",
            tags=[f"todo:{tag}", "todo", "unread", "visibility:personal"],
            pinned=pinned,
        )
        return node_id if ok else None
    except Exception as e:
        print(f"  [warn] todo write failed ({tag}): {e}", file=sys.stderr)
        return None


# ---------------------------------------------------------------------------
# Notability: messages worth pinning
# ---------------------------------------------------------------------------

BOT_NAME_TOKENS = {"natasha", "@natasha"}
NOTABLE_KEYWORDS = {
    "urgent",
    "todo",
    "action",
    "help",
    "question",
    "?",
    "asap",
    "need",
    "please",
    "can you",
    "could you",
    "would you",
}


def _is_notable(text: str, user_name: str) -> bool:
    if not text:
        return False
    t = text.lower()
    if any(tok in t for tok in BOT_NAME_TOKENS):
        return True
    if any(kw in t for kw in NOTABLE_KEYWORDS):
        return True
    return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def ingest() -> dict:
    SLACK_DIR.mkdir(parents=True, exist_ok=True)
    con = _db_connect()
    cursor = _read_cursor()

    try:
        messages = _fetch_history(oldest=cursor)
    except Exception as e:
        return {"error": str(e), "new_nodes": [], "stored": 0}

    new_nodes = []
    stored = 0
    latest_ts = cursor

    # Resolve user names (cache within run)
    user_cache: dict[str, str] = {}

    for msg in reversed(messages):  # oldest first
        ts = msg.get("ts", "")
        user_id = msg.get("user", "")
        text = msg.get("text", "")
        sub_type = msg.get("subtype", "")

        if not ts or sub_type in ("bot_message", "slashcommand"):
            continue

        # Resolve name
        if user_id not in user_cache:
            user_cache[user_id] = _resolve_username(user_id)
        user_name = user_cache[user_id]

        notable = _is_notable(text, user_name)

        # Store in SQLite (always)
        existing = con.execute("SELECT ts FROM messages WHERE ts=?", (ts,)).fetchone()

        if not existing:
            con.execute(
                """
                INSERT OR IGNORE INTO messages
                  (ts, channel, user_id, user_name, text, thread_ts,
                   is_reply, raw_json, indexed_at)
                VALUES (?,?,?,?,?,?,?,?,?)
            """,
                (
                    ts,
                    CHANNEL_ID,
                    user_id,
                    user_name,
                    text,
                    msg.get("thread_ts"),
                    1 if msg.get("thread_ts") and msg.get("thread_ts") != ts else 0,
                    json.dumps(msg),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            stored += 1

            # Add to soul graph if notable
            if notable:
                short_id = _next_slack_id()
                ok = _add_soul_node(short_id, text, user_name, ts, notable)
                if ok:
                    # update the row with soul_id
                    con.execute("UPDATE messages SET soul_id=? WHERE ts=?", (short_id, ts))
                    new_nodes.append(
                        {
                            "id": short_id,
                            "user": user_name,
                            "snippet": text[:80],
                            "ts": ts,
                        }
                    )

        if ts > (latest_ts or ""):
            latest_ts = ts

    con.commit()
    con.close()

    if latest_ts and latest_ts != cursor:
        _write_cursor(latest_ts)

    return {
        "ingested_at": datetime.now(timezone.utc).isoformat(),
        "messages_seen": len(messages),
        "stored_new": stored,
        "notable_pinned": new_nodes,
        "db": str(DB_PATH),
    }


if __name__ == "__main__":
    # Optional: write fleet TODO and natasha TODO as demo
    if "--write-todos" in sys.argv:
        fleet_todo = write_todo(
            "fleet-restart",
            "Natasha is on release_restart_pending. Run from outside gateway:\n"
            "  scripts/fleet-update natasha 8afdf1b33098\n"
            "Until then: work via worktree + direct push.",
        )
        natasha_todo = write_todo(
            "inbox-system",
            "Inbox drain + Slack ingest system is live. Runs every 15 min.\n"
            "mes<N> = AgentBus messages, slk<N> = Slack messages.\n"
            "Full payloads in ~/.mac/data/natasha-inbox/ and ~/.mac/data/natasha-slack/",
        )
        print(f"Fleet TODO node: {fleet_todo}")
        print(f"Natasha TODO node: {natasha_todo}")

    result = ingest()
    print(json.dumps(result, indent=2))
    if result.get("notable_pinned"):
        print(
            f"\n✓ {len(result['notable_pinned'])} notable Slack message(s) pinned:", file=sys.stderr
        )
        for n in result["notable_pinned"]:
            print(f"  {n['id']} [{n['user']}]: {n['snippet']}", file=sys.stderr)
    else:
        print(
            f"  {result.get('stored_new', 0)} messages stored to DB; none notable enough to pin",
            file=sys.stderr,
        )
