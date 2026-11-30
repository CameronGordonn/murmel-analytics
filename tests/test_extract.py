import json
import sqlite3
from pathlib import Path

import duckdb
import pytest

from murmel_analytics import transform
from murmel_analytics.extract import classify_action, extract, post_label, snapshot_time

# Things that must never reach the warehouse.
SECRETS = ["why Sam Private", "Sam Private", "my pin is 4321", "a note only for Sam", "@stranger.bsky.social", "mention secret", "poem body text", "memory about Sam"]

SCHEMA = """
CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, type TEXT NOT NULL, actor TEXT NOT NULL, text TEXT NOT NULL, data TEXT);
CREATE TABLE memories (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, importance REAL NOT NULL, last_accessed INTEGER NOT NULL);
CREATE TABLE ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, kind TEXT NOT NULL, amount REAL NOT NULL, detail TEXT NOT NULL);
CREATE TABLE artifacts (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, statement TEXT NOT NULL,
  content TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft', exhibit_slot INTEGER);
CREATE TABLE metrics (day TEXT NOT NULL, key TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (day, key));
CREATE TABLE social_posts (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, platform TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
  artifact_id INTEGER, mention_id INTEGER, link TEXT NOT NULL DEFAULT '');
CREATE TABLE social_mentions (id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT NOT NULL, external_id TEXT NOT NULL, author TEXT NOT NULL,
  text TEXT NOT NULL, at INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL);
"""

T0 = 1_795_000_000_000  # ms
H = 3_600_000


def make_snapshot(folder: Path, name: str, extra: bool = False) -> Path:
    path = folder / name
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany(
        "INSERT INTO ledger (at, kind, amount, detail) VALUES (?, ?, ?, ?)",
        [
            (T0, "start", 10, "initial allocation"),
            (T0 + H, "compute", -0.02, json.dumps({"model": "claude-haiku-5-5", "in": 100, "out": 50, "cr": 900, "cw": 0, "mode": "quick"})),
            (T0 + 2 * H, "income", 3, "sale to Sam Private"),
            (T0 + 26 * H, "compute", -0.5, json.dumps({"model": "claude-opus-5-5", "in": 10, "out": 500, "cr": 0, "cw": 2000, "mode": "deep"})),
        ],
    )
    con.executemany(
        "INSERT INTO events (at, type, actor, text, data) VALUES (?, ?, ?, ?, ?)",
        [
            (T0 + H, "thought", "agent", "I wonder about Sam Private", json.dumps({"mode": "quick", "model": "claude-haiku-5-5"})),
            (T0 + H, "action", "agent", "Murmel sets off for Glass Garden.", json.dumps({"path": ["a", "b"]})),
            (T0 + H, "arrived", "agent", "Murmel arrives.", json.dumps({"locationId": "garden"})),
            (T0 + 2 * H, "action", "agent", 'Murmel leaves a note for Sam Private: "a note only for Sam"', json.dumps({"itemId": 3})),
            (T0 + 2 * H, "chat", "visitor", "my pin is 4321", json.dumps({"visitor": "Sam Private"})),
            (T0 + 2 * H, "offering", "visitor", "Sam Private leaves a shell", json.dumps({"visitor": "Sam Private", "locationId": "garden"})),
            (T0 + 3 * H, "action", "agent", 'Murmel wrote a poem: "sets off for nowhere"', json.dumps({"artifactId": 1, "kind": "writing"})),
            (T0 + 4 * H, "slept", "agent", "Murmel sleeps.", json.dumps({"minutes": 60, "tool": "sleep_for"})),
            (T0 + 4 * H, "action", "agent", "Murmel says hi.", json.dumps({"tool": "Sam Private"})),
            (T0 + 5 * H, "thought", "agent", "(reflecting) I liked Sam Private", json.dumps(
                {"reflection": True, "mode": "normal", "why": "varied: 6 moments, 1 idle, 10 actions of 5 kinds, making 1, people 2", "trigger": "nap", "done": 14})),
            (T0 + 6 * H, "thought", "agent", "(reflecting) hm", json.dumps({"reflection": True, "mode": "normal", "why": "weekly look-back"})),
            (T0 + 7 * H, "thought", "agent", "(reflecting) hm", json.dumps({"reflection": True, "mode": "quick", "why": "why Sam Private", "trigger": "Sam Private", "done": "4321"})),
        ],
    )
    con.execute("INSERT INTO artifacts (at, kind, title, statement, content, source) VALUES (?, 'writing', 'Tide', 'x', 'poem body text', '')", (T0 + 3 * H,))
    con.execute("INSERT INTO memories (at, kind, text, importance, last_accessed) VALUES (?, 'visitor', 'memory about Sam', 7, ?)", (T0, T0 + H))
    con.executemany("INSERT INTO metrics VALUES (?, ?, ?)", [("2026-11-18", "visits", 4), ("2026-11-18", "work_open:1", 2)])
    con.execute("INSERT INTO social_posts (at, platform, kind, text, artifact_id) VALUES (?, 'bluesky', 'work', 'Sam Private loved it', 1)", (T0 + 5 * H,))
    con.execute("INSERT INTO social_mentions (platform, external_id, author, text, at, kind, ref) VALUES ('bluesky', 'x', '@stranger.bsky.social', 'mention secret', ?, 'reply', '')", (T0,))
    con.execute("INSERT INTO kv VALUES ('visitors', ?)", (json.dumps([{"name": "Sam Private"}]),))
    con.execute("INSERT INTO kv VALUES ('social_followers_bluesky', ?)", (json.dumps({"at": T0, "n": 4}),))
    if extra:
        con.execute("INSERT INTO ledger (at, kind, amount, detail) VALUES (?, 'compute', -0.03, '{}')", (T0 + 30 * H,))
        con.execute("INSERT INTO events (at, type, actor, text, data) VALUES (?, 'action', 'agent', 'Murmel composed \"Sea\" (12s).', NULL)", (T0 + 30 * H,))
        con.execute("UPDATE metrics SET n = 9 WHERE key = 'visits'")
    con.commit()
    con.close()
    return path


def all_text(warehouse: Path) -> str:
    wh = duckdb.connect(str(warehouse), read_only=True)
    out = []
    for schema, table in wh.execute("SELECT table_schema, table_name FROM information_schema.tables").fetchall():
        out.append(json.dumps(wh.execute(f'SELECT * FROM "{schema}"."{table}"').fetchall(), default=str))
    wh.close()
    return "\n".join(out)


def test_classifies_only_the_template_not_the_quoted_part():
    assert classify_action("Murmel sets off for Glass Garden.") == "move"
    assert classify_action('Murmel wrote a poem: "sets off for nowhere"') == "write"
    assert classify_action('Murmel wrote a code project: "x"') == "write_code"
    assert classify_action('Murmel composed "Sea" (12s).') == "compose"
    assert classify_action('Murmel leaves a note for Sam: "hi"') == "leave_note"
    assert classify_action("New goal: rest") == "set_goal"
    assert classify_action('Murmel posts: "hello"') == "post_social"
    assert classify_action('Murmel posts on social media: "hello"') == "post_social"
    assert classify_action('Murmel proposes releasing "A" via shop.') == "propose_release"
    assert classify_action("something new") == "other"


def test_no_private_text_reaches_the_warehouse(tmp_path: Path):
    backups = tmp_path / "backups"
    backups.mkdir()
    make_snapshot(backups, "world-2026-11-18_04-17-00.db")
    wh = tmp_path / "wh.duckdb"
    assert len(extract(backups, wh)) == 1
    text = all_text(wh)
    for s in SECRETS:
        assert s not in text
    con = duckdb.connect(str(wh), read_only=True)
    assert con.execute("SELECT action FROM raw.events WHERE action IS NOT NULL ORDER BY id").fetchall() == [("move",), ("leave_note",), ("write",), ("other",)]
    assert con.execute("SELECT model, mode, tokens_cache_read FROM raw.ledger WHERE kind = 'compute' ORDER BY id").fetchall() == [
        ("claude-haiku-5-5", "quick", 900),
        ("claude-opus-5-5", "deep", 0),
    ]
    assert con.execute("SELECT platform, followers FROM raw.follower_snapshots").fetchall() == [("bluesky", 4)]
    assert con.execute("SELECT tool FROM raw.events WHERE tool IS NOT NULL").fetchall() == [("sleep_for",)]
    assert con.execute(
        "SELECT reflect_tier, reflect_moments, reflect_idle, reflect_actions, reflect_kinds, reflect_making, reflect_people"
        " FROM raw.events WHERE is_reflection ORDER BY id"
    ).fetchall() == [("varied", 6, 1, 10, 5, 1, 2), ("weekly look-back", None, None, None, None, None, None), (None,) * 7]
    assert con.execute("SELECT reflect_trigger, reflect_done FROM raw.events WHERE is_reflection ORDER BY id").fetchall() == [
        ("nap", 14), (None, None), (None, None),
    ]


def test_loads_incrementally_and_only_forward(tmp_path: Path):
    backups = tmp_path / "backups"
    backups.mkdir()
    make_snapshot(backups, "world-2026-11-18_04-17-00.db")
    wh = tmp_path / "wh.duckdb"
    extract(backups, wh)
    make_snapshot(backups, "world-2026-11-19_04-17-00.db", extra=True)
    make_snapshot(backups, "world-2026-11-17_04-17-00.db")  # older than what is loaded: skipped
    loaded = extract(backups, wh)
    assert [r.file for r in loaded] == ["world-2026-11-19_04-17-00.db"]
    assert loaded[0].rows["ledger"] == 1 and loaded[0].rows["events"] == 1
    assert extract(backups, wh) == []
    con = duckdb.connect(str(wh), read_only=True)
    assert con.execute("SELECT COUNT(*) FROM raw.ledger").fetchone()[0] == 5
    assert con.execute("SELECT n FROM raw.metrics WHERE key = 'visits'").fetchone()[0] == 9  # newest state
    assert con.execute("SELECT COUNT(*) FROM raw.memory_snapshots").fetchone()[0] == 2  # one per snapshot


@pytest.mark.slow
def test_dbt_builds_and_reconciles(tmp_path: Path):
    backups = tmp_path / "backups"
    backups.mkdir()
    make_snapshot(backups, "world-2026-11-18_04-17-00.db", extra=True)
    wh = tmp_path / "wh.duckdb"
    extract(backups, wh)
    assert transform(wh)
    con = duckdb.connect(str(wh), read_only=True)
    assert con.execute("SELECT round(sum(cost_usd), 2), count(*) FROM marts.fct_model_calls").fetchone() == (0.55, 3)
    assert con.execute("SELECT round(balance_end_usd, 2) FROM marts.fct_daily ORDER BY day DESC LIMIT 1").fetchone()[0] == 12.45
    assert ("move", "leave_note", 1, 1.0) in con.execute("SELECT * FROM marts.fct_action_transitions").fetchall()
    for s in SECRETS:
        assert s not in all_text(wh)


def test_post_link_and_status_are_labels_only(tmp_path: Path):
    backups = tmp_path / "backups"
    backups.mkdir()
    path = make_snapshot(backups, "world-2026-11-18_04-17-00.db")
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE social_posts ADD COLUMN asks INTEGER NOT NULL DEFAULT 0")
    con.execute("ALTER TABLE social_posts ADD COLUMN status TEXT")
    con.executemany(
        "INSERT INTO social_posts (at, platform, kind, text, link, asks, status) VALUES (?, 'mastodon', 'post', 'x', ?, ?, ?)",
        [(T0, "world", 0, "posted"), (T0, "a link for Sam Private", 1, "Sam Private"), (T0, "tip_jar", 1, "deleted")],
    )
    con.commit()
    con.close()
    wh = tmp_path / "wh.duckdb"
    extract(backups, wh)
    rows = duckdb.connect(str(wh), read_only=True).execute("SELECT link, status, asks FROM raw.social_posts ORDER BY id").fetchall()
    # The first post predates the status column and has a blank link.
    assert rows == [("none", None, False), ("world", "posted", False), ("other", "other", True), ("tip_jar", "deleted", True)]
    assert "Sam Private" not in all_text(wh)


def test_post_label():
    assert post_label("shop", ("shop",)) == "shop"
    assert post_label("", ("shop",), empty="none") == "none"
    assert post_label(None, ("shop",)) is None
    assert post_label(3, ("shop",)) == "other"


def test_snapshot_names_are_utc_and_become_pacific():
    # The daily 04:17 PT backup (winter, UTC-8) and an evening one that is already "tomorrow" in UTC.
    assert snapshot_time(Path("world-2026-11-29_12-17-02.db")).isoformat() == "2026-11-29T04:17:02"
    assert snapshot_time(Path("world-2026-11-26_02-55-59.db")).isoformat() == "2026-11-25T18:55:59"
    assert snapshot_time(Path("world-2026-07-01_11-17-00.db")).isoformat() == "2026-07-01T04:17:00"  # summer, UTC-7
    assert snapshot_time(Path("notes.db")) is None
