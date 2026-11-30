import csv
import json
import sqlite3
from pathlib import Path

import duckdb
import pytest

from murmel_analytics import transform
from murmel_analytics.extract import extract
from murmel_analytics.schema import accept, drift, drift_text, metric_family, observe, safe
from test_extract import T0, make_snapshot


def test_safe_keeps_identifiers_only():
    assert safe("trigger") == "trigger"
    assert safe("Sam Private") == "<unreadable>"
    assert safe("a" * 60) == "<unreadable>"
    assert safe(3) == "<unreadable>"
    assert metric_family("work_open:12") == "work_open"
    assert metric_family("via:bluesky") == "via"


def test_observe_records_names_not_values(tmp_path: Path):
    path = make_snapshot(tmp_path, "world-2026-11-18_04-17-00.db")
    con = sqlite3.connect(path)
    con.execute(
        "INSERT INTO events (at, type, actor, text, data) VALUES (?, 'thought', 'agent', 'x', ?)",
        (T0, json.dumps({"trigger": "Sam Private", "Sam Private": 1})),
    )
    con.commit()
    seen = observe(con, events_after=0)
    assert ("table", "events") in seen and ("column", "events.data") in seen
    assert ("event_key", "trigger") in seen and ("event_key", "<unreadable>") in seen
    assert ("event_type", "slept") in seen and ("metric", "work_open") in seen and ("kv", "visitors") in seen
    assert not any("Sam" in name for _, name in seen)
    # Only events newer than what is loaded are scanned.
    last = con.execute("SELECT max(id) FROM events").fetchone()[0]
    assert not any(c in ("event_key", "event_type") for c, _ in observe(con, events_after=last))


def test_accept_writes_the_current_shape(tmp_path: Path):
    backups = tmp_path / "backups"
    backups.mkdir()
    make_snapshot(backups, "world-2026-11-18_04-17-00.db")
    wh = tmp_path / "wh.duckdb"
    extract(backups, wh)
    out = tmp_path / "expected.csv"
    con = duckdb.connect(str(wh), read_only=True)
    n = accept(con, out)
    rows = list(csv.DictReader(out.open()))
    assert len(rows) == n and {"category": "column", "name": "ledger.detail"} in rows
    assert drift(con) == []  # dbt hasn't built the drift model yet
    assert drift_text([]) == "schema: matches expected_schema.csv"


@pytest.mark.slow
def test_drift_flags_new_keys_and_missing_tables(tmp_path: Path):
    backups = tmp_path / "backups"
    backups.mkdir()
    path = make_snapshot(backups, "world-2026-11-18_04-17-00.db")
    con = sqlite3.connect(path)
    con.execute(
        "INSERT INTO events (at, type, actor, text, data) VALUES (?, 'thought', 'agent', 'x', ?)", (T0, json.dumps({"brand_new_key": 1}))
    )
    con.commit()
    con.close()
    wh = tmp_path / "wh.duckdb"
    extract(backups, wh)
    assert transform(wh)  # drift is a warning, so the build still passes
    rows = drift(duckdb.connect(str(wh), read_only=True))
    assert ("new", "event_key", "brand_new_key", "world-2026-11-18_04-17-00.db") in rows
    assert ("missing", "table", "abilities", None) in rows  # in the real snapshots, not in this one
    assert "+ event_key brand_new_key" in drift_text(rows)
