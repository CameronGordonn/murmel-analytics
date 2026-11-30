"""Notice when auto_ai's data changes shape.

auto_ai grows: new tables, new columns, new event types, new keys in an event's data. The extractor
only loads what it knows about, so a new field is silently dropped until someone notices. (Reflection
`trigger` and `done`, auto_ai #95, were found by hand days later.)

Each snapshot's shape is recorded in `raw._schema_seen` as names only:
- tables and columns (the newest snapshot is the current shape);
- event types and event data keys (from the events new in that snapshot);
- ledger kinds, metric families (`work_open:12` -> `work_open`) and kv keys.

The dbt model `monitoring.schema_drift` compares that with the seed `expected_schema.csv`: anything new, and any
table or column that has gone missing. A warn-level test reports it on every refresh. Once the extractor
handles a change (or it's decided not to load it), `murmel-analytics schema --accept` rewrites the seed.

Names only, and only names shaped like identifiers: values never leave the snapshot.
"""

from __future__ import annotations

import csv
import json
import re
import sqlite3
from pathlib import Path

import duckdb

from .sql import one

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,48}$")
UNREADABLE = "<unreadable>"

# Categories where "missing" means something: the newest snapshot is the whole truth.
SHAPE = ("table", "column")
# Categories where absence in one snapshot is normal (sparse keys, quiet days): only additions count.
VOCABULARY = ("event_type", "event_key", "ledger_kind", "metric", "kv")

DDL = "CREATE TABLE IF NOT EXISTS raw._schema_seen (file VARCHAR, snapshot_at TIMESTAMP, category VARCHAR, name VARCHAR);"


def safe(name: object) -> str:
    return name if isinstance(name, str) and NAME_RE.match(name) else UNREADABLE


def metric_family(key: str) -> str:
    return safe(key.split(":", 1)[0])


def observe(src: sqlite3.Connection, events_after: int) -> set[tuple[str, str]]:
    """(category, name) pairs describing this snapshot's shape."""
    seen: set[tuple[str, str]] = set()
    tables = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    for t in tables:
        seen.add(("table", safe(t)))
        if safe(t) == UNREADABLE:
            continue
        for col in src.execute(f'PRAGMA table_info("{t}")'):
            seen.add(("column", f"{t}.{safe(col[1])}"))
    has = set(tables)
    if "events" in has:
        for etype, data in src.execute("SELECT type, data FROM events WHERE id > ?", (events_after,)):
            seen.add(("event_type", safe(etype)))
            try:
                d = json.loads(data) if data else {}
            except ValueError:
                d = {}
            if isinstance(d, dict):
                seen.update(("event_key", safe(k)) for k in d)
    if "ledger" in has:
        seen.update(("ledger_kind", safe(k)) for (k,) in src.execute("SELECT DISTINCT kind FROM ledger"))
    if "metrics" in has:
        seen.update(("metric", metric_family(k)) for (k,) in src.execute("SELECT DISTINCT key FROM metrics"))
    if "kv" in has:
        seen.update(("kv", safe(k)) for (k,) in src.execute("SELECT key FROM kv"))
    return seen


def record(wh: duckdb.DuckDBPyConnection, file: str, taken, seen: set[tuple[str, str]]) -> None:
    if seen:
        wh.executemany("INSERT INTO raw._schema_seen VALUES (?, ?, ?, ?)", [(file, taken, c, n) for c, n in sorted(seen)])


def drift(wh: duckdb.DuckDBPyConnection) -> list[tuple]:
    """(change, category, name, first_file) from the dbt model `monitoring.schema_drift`; [] before it exists."""
    exists = one(wh, "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'monitoring' AND table_name = 'schema_drift'")[0]
    return (
        wh.execute("SELECT change, category, name, first_file FROM monitoring.schema_drift ORDER BY 1, 2, 3").fetchall() if exists else []
    )


def accept(wh: duckdb.DuckDBPyConnection, path: Path) -> int:
    """Write the current shape as the new expected one. Returns the number of entries."""
    rows = wh.execute(
        """
        with newest as (select max(snapshot_at) as at from raw._schema_seen)
        select distinct category, name from raw._schema_seen, newest
        where category not in ('table', 'column') or snapshot_at = newest.at
        order by 1, 2
        """
    ).fetchall()
    with path.open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["category", "name"])
        w.writerows(rows)
    return len(rows)


def drift_text(rows: list[tuple]) -> str:
    if not rows:
        return "schema: matches expected_schema.csv"
    lines = [
        f"schema: {len(rows)} change(s) from expected_schema.csv. Load them in extract.py or accept with `murmel-analytics schema --accept`:"
    ]
    for change, category, name, first in rows:
        lines.append(f"  {'+' if change == 'new' else '-'} {category} {name}" + (f"  (first in {first})" if first else ""))
    return "\n".join(lines)
