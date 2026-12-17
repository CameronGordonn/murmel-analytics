import json
import sqlite3
from pathlib import Path

import duckdb
import pytest

from murmel_analytics import transform
from murmel_analytics.extract import being_label, classify_action, extract, post_label, snapshot_time

# Things that must never reach the warehouse.
SECRETS = [
    "why Sam Private",
    "Sam Private",
    "my pin is 4321",
    "a note only for Sam",
    "@stranger.bsky.social",
    "mention secret",
    "poem body text",
    "memory about Sam",
]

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
            (
                T0 + H,
                "compute",
                -0.02,
                json.dumps({"model": "claude-haiku-5-5", "in": 100, "out": 50, "cr": 900, "cw": 0, "mode": "quick"}),
            ),
            (T0 + 2 * H, "income", 3, "sale to Sam Private"),
            (
                T0 + 26 * H,
                "compute",
                -0.5,
                json.dumps({"model": "claude-opus-5-5", "in": 10, "out": 500, "cr": 0, "cw": 2000, "mode": "deep"}),
            ),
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
            (
                T0 + 2 * H,
                "offering",
                "visitor",
                "Sam Private leaves a shell",
                json.dumps({"visitor": "Sam Private", "locationId": "garden"}),
            ),
            (
                T0 + 3 * H,
                "action",
                "agent",
                'Murmel wrote a poem: "sets off for nowhere"',
                json.dumps({"artifactId": 1, "kind": "writing"}),
            ),
            (T0 + 4 * H, "slept", "agent", "Murmel sleeps.", json.dumps({"minutes": 60, "tool": "sleep_for"})),
            (T0 + 4 * H, "action", "agent", "Murmel says hi.", json.dumps({"tool": "Sam Private"})),
            (
                T0 + 5 * H,
                "thought",
                "agent",
                "(reflecting) I liked Sam Private",
                json.dumps(
                    {
                        "reflection": True,
                        "mode": "normal",
                        "why": "varied: 6 moments, 1 idle, 10 actions of 5 kinds, making 1, people 2",
                        "trigger": "nap",
                        "done": 14,
                    }
                ),
            ),
            (
                T0 + 6 * H,
                "thought",
                "agent",
                "(reflecting) hm",
                json.dumps({"reflection": True, "mode": "normal", "why": "weekly look-back"}),
            ),
            (
                T0 + 7 * H,
                "thought",
                "agent",
                "(reflecting) hm",
                json.dumps({"reflection": True, "mode": "quick", "why": "why Sam Private", "trigger": "Sam Private", "done": "4321"}),
            ),
        ],
    )
    con.execute(
        "INSERT INTO artifacts (at, kind, title, statement, content, source) VALUES (?, 'writing', 'Tide', 'x', 'poem body text', '')",
        (T0 + 3 * H,),
    )
    con.execute(
        "INSERT INTO memories (at, kind, text, importance, last_accessed) VALUES (?, 'visitor', 'memory about Sam', 7, ?)", (T0, T0 + H)
    )
    con.executemany("INSERT INTO metrics VALUES (?, ?, ?)", [("2026-11-18", "visits", 4), ("2026-11-18", "work_open:1", 2)])
    con.execute(
        "INSERT INTO social_posts (at, platform, kind, text, artifact_id) VALUES (?, 'bluesky', 'work', 'Sam Private loved it', 1)",
        (T0 + 5 * H,),
    )
    con.execute(
        "INSERT INTO social_mentions (platform, external_id, author, text, at, kind, ref) VALUES ('bluesky', 'x', '@stranger.bsky.social', 'mention secret', ?, 'reply', '')",
        (T0,),
    )
    con.execute("INSERT INTO kv VALUES ('visitors', ?)", (json.dumps([{"name": "Sam Private"}]),))
    con.execute("INSERT INTO kv VALUES ('social_followers_bluesky', ?)", (json.dumps({"at": T0, "n": 4}),))
    if extra:
        con.execute("INSERT INTO ledger (at, kind, amount, detail) VALUES (?, 'compute', -0.03, '{}')", (T0 + 30 * H,))
        con.execute(
            "INSERT INTO events (at, type, actor, text, data) VALUES (?, 'action', 'agent', 'Murmel composed \"Sea\" (12s).', NULL)",
            (T0 + 30 * H,),
        )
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
    assert con.execute("SELECT action FROM raw.events WHERE action IS NOT NULL ORDER BY id").fetchall() == [
        ("move",),
        ("leave_note",),
        ("write",),
        ("other",),
    ]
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
        ("nap", 14),
        (None, None),
        (None, None),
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


PROPOSALS = """CREATE TABLE proposals (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, artifact_id INTEGER NOT NULL, channel TEXT NOT NULL,
  title TEXT NOT NULL, description TEXT NOT NULL, price_usd REAL, status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', url TEXT, decided_at INTEGER,
  external_id TEXT, kind TEXT NOT NULL DEFAULT 'work', artifact_ids TEXT, pwyw INTEGER NOT NULL DEFAULT 0, repriced_at INTEGER);
CREATE TABLE store_sales (id TEXT PRIMARY KEY, at INTEGER NOT NULL, product_id TEXT NOT NULL, net_usd REAL NOT NULL, reversed INTEGER NOT NULL DEFAULT 0);"""


@pytest.mark.slow
def test_history_keeps_every_version(tmp_path: Path):
    backups = tmp_path / "backups"
    backups.mkdir()
    # Day 1: proposed, waiting. Day 2: published at $3. Day 3: repriced to $2, and a second listing sells.
    states = [
        ("world-2026-11-18_12-17-00.db", [(1, "pending", 3.0, None, None, None)], []),
        (
            "world-2026-11-19_12-17-00.db",
            [(1, "published", 3.0, T0 + 10 * H, "prodA", None), (2, "published", 5.0, T0 + 10 * H, "prodB", None)],
            [],
        ),
        (
            "world-2026-11-20_12-17-00.db",
            [(1, "published", 2.0, T0 + 10 * H, "prodA", T0 + 40 * H), (2, "published", 5.0, T0 + 10 * H, "prodB", None)],
            [("s1", T0 + 34 * H, "prodB", 4.0, 0)],
        ),
    ]
    for name, proposals, sales in states:
        path = make_snapshot(backups, name)
        con = sqlite3.connect(path)
        con.executescript("DROP TABLE IF EXISTS store_sales;" + PROPOSALS)
        con.executemany(
            "INSERT INTO proposals (id, at, artifact_id, channel, title, description, price_usd, status, decided_at, external_id, repriced_at)"
            " VALUES (?, ?, 1, 'shop', 'Tide for Sam Private', 'secret blurb', ?, ?, ?, ?, ?)",
            [(i, T0, price, status, decided, ext, repriced) for i, status, price, decided, ext, repriced in proposals],
        )
        con.executemany("INSERT INTO store_sales VALUES (?, ?, ?, ?, ?)", sales)
        con.commit()
        con.close()
    wh = tmp_path / "wh.duckdb"
    extract(backups, wh)
    assert transform(wh)
    con = duckdb.connect(str(wh), read_only=True)
    assert con.execute(
        "SELECT status, price_usd, is_current FROM history.scd_proposals WHERE proposal_id = 1 ORDER BY version"
    ).fetchall() == [
        ("pending", 3.0, False),
        ("published", 3.0, False),
        ("published", 2.0, True),
    ]
    # The price change happened between the 2nd and 3rd snapshots (Pacific times).
    assert [
        str(x)
        for x in con.execute("SELECT changed_after, valid_from FROM history.scd_proposals WHERE proposal_id = 1 AND version = 3").fetchone()
    ] == ["2026-11-19 04:17:00", "2026-11-20 04:17:00"]
    rows = con.execute(
        "SELECT proposal_id, wait_hours, first_price_usd, price_usd, price_changes, listed_days, sold FROM marts.fct_listings ORDER BY 1"
    ).fetchall()
    assert rows[0][:5] == (1, 10.0, 3.0, 2.0, 1) and rows[0][6] is False
    assert rows[1][2] == 5.0 and rows[1][5] == 1.0 and rows[1][6] is True  # listed at T0+10h, sold a day later
    assert "Sam Private" not in all_text(wh) and "secret blurb" not in all_text(wh)


def test_being_label():
    assert being_label("murmel") == "murmel" and being_label("neighbour") == "neighbour"
    for bad in ["Neighbour", "x; DROP TABLE", "", None, 3, "a" * 40]:
        assert being_label(bad) == "other"


def test_rows_are_kept_per_being_and_the_marts_read_murmels(tmp_path: Path):
    """auto_ai #186/#187: the ledger, events, artifacts and memories carry a `being`. A snapshot from before reads as
    Murmel's; the staging models (and so every mart) read Murmel's rows unless the `being` var asks for another."""
    backups = tmp_path / "backups"
    backups.mkdir()
    make_snapshot(backups, "world-2026-11-18_04-17-00.db", extra=True)  # before beings had ids
    later = make_snapshot(backups, "world-2026-11-19_04-17-00.db", extra=True)
    con = sqlite3.connect(later)
    for t in ("ledger", "events", "artifacts", "memories"):
        con.execute(f"ALTER TABLE {t} ADD COLUMN being TEXT NOT NULL DEFAULT 'murmel'")
    con.executemany(
        "INSERT INTO ledger (at, kind, amount, detail, being) VALUES (?, ?, ?, ?, ?)",
        [
            (T0 + 30 * H, "start", 5, "a wallet of its own", "neighbour"),
            (T0 + 31 * H, "compute", -0.01, json.dumps({"model": "claude-haiku-5-5", "in": 1, "out": 1, "cr": 0, "cw": 0}), "neighbour"),
        ],
    )
    con.execute(
        "INSERT INTO events (at, type, actor, text, data, being) VALUES (?, 'born', 'agent', 'Ilo is born.', NULL, 'neighbour')",
        (T0 + 30 * H,),
    )
    con.execute("INSERT INTO events (at, type, actor, text, data, being) VALUES (?, 'said', 'agent', 'x', NULL, 'Bad Id')", (T0 + 31 * H,))
    con.commit()
    con.close()

    wh = tmp_path / "wh.duckdb"
    extract(backups, wh)
    assert transform(wh)
    db = duckdb.connect(str(wh), read_only=True)
    per_being = dict(db.execute("SELECT being, count(*) FROM raw.ledger GROUP BY 1").fetchall())
    assert set(per_being) == {"murmel", "neighbour"} and per_being["neighbour"] == 2
    assert db.execute("SELECT DISTINCT being FROM raw.events ORDER BY 1").fetchall() == [("murmel",), ("neighbour",), ("other",)]
    # Murmel's marts are exactly what they were before Ilo arrived.
    assert db.execute("SELECT round(sum(cost_usd), 2), count(*) FROM marts.fct_model_calls").fetchone() == (0.55, 3)
    assert db.execute("SELECT round(balance_end_usd, 2) FROM marts.fct_daily ORDER BY day DESC LIMIT 1").fetchone()[0] == 12.45
    assert db.execute("SELECT DISTINCT being FROM staging.stg_events").fetchall() == [("murmel",)]
    db.close()
    # And Ilo's, when asked for.
    assert transform(wh, being="neighbour")
    db = duckdb.connect(str(wh), read_only=True)
    assert db.execute("SELECT round(sum(amount_usd), 2) FROM staging.stg_ledger").fetchone()[0] == 4.99
    db.close()


def test_recall_overlap_counters_become_a_daily_mean_per_being(tmp_path: Path):
    """auto_ai #353: `recall_overlap_milli:<being>` / `recall_overlap_n:<being>` -> mean overlap = milli / n / 1000."""
    backups = tmp_path / "backups"
    backups.mkdir()
    path = make_snapshot(backups, "world-2026-12-17_04-17-00.db", extra=True)
    con = sqlite3.connect(path)
    con.executemany(
        "INSERT INTO metrics VALUES (?, ?, ?)",
        [
            ("2026-12-16", "recall_overlap_milli:murmel", 7170),
            ("2026-12-16", "recall_overlap_n:murmel", 10),
            ("2026-12-16", "recall_overlap_milli:neighbour", 500),
            ("2026-12-16", "recall_overlap_n:neighbour", 0),  # nothing compared: no mean, not a division by zero
        ],
    )
    con.commit()
    con.close()
    wh = tmp_path / "wh.duckdb"
    extract(backups, wh)
    assert transform(wh)
    db = duckdb.connect(str(wh), read_only=True)
    rows = db.execute(
        "SELECT day::varchar, being, overlap_milli, recalls_compared, mean_overlap FROM marts.fct_recall_overlap_daily"
    ).fetchall()
    assert rows == [("2026-12-16", "murmel", 7170, 10, pytest.approx(0.717)), ("2026-12-16", "neighbour", 500, 0, None)]
    db.close()
