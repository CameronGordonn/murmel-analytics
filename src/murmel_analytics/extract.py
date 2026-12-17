"""Load Murmel's SQLite backup snapshots into a local DuckDB warehouse (schema `raw`).

This module is the privacy boundary. Only allowlisted columns ever leave a snapshot:
no free text (visitor chat, names, mention text, notes, memories, works' contents) is loaded.
Where text carries structure we need (what kind of action Murmel took), it is reduced to a
label here and the text itself is dropped.

Snapshots are processed oldest first and each is recorded in `raw._loads`, so a re-run only
picks up new files:
- append-only tables (ledger, events) load rows with an id above the highest already loaded;
- small mutable tables (artifacts, metrics, ...) are replaced by the newest snapshot's state;
- memories and follower counts are appended per snapshot, as a history of how they change, and so are
  proposals' and artifacts' states (`raw.proposal_versions`, `raw.artifact_versions`).
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb

from . import schema
from .sql import one

PACIFIC = ZoneInfo("America/Los_Angeles")  # the island's time zone; the warehouse's days are Pacific days
SNAPSHOT_RE = re.compile(r"^world-(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-(\d{2})\.db$")

# The only keys kept from events.data. Anything else (e.g. a visitor's name on an offering) is dropped.
EVENT_DATA_KEYS = (
    "mode",
    "model",
    "locationId",
    "minutes",
    "artifactId",
    "kind",
    "photograph",
    "exhibit",
    "reflection",
    "tool",
    "why",
    "trigger",
    "done",
)

# data.tool (auto_ai #70) is a tool's identifier. Anything that isn't shaped like one is dropped.
TOOL_RE = re.compile(r"^[a-z][a-z_]{0,39}$")

# A reflection's data.why is built from counts only (auto_ai brain/tally.ts reflectModeFor), e.g.
# "varied: 6 moments, 0 idle, 10 actions of 5 kinds, making 1, people 0". We keep the tier label (from
# an allowlist) and the numbers, never the string itself.
REFLECT_TIERS = ("quiet", "routine", "narrow", "varied", "full", "fixed", "weekly look-back")
WHY_RE = re.compile(
    r"^(quiet|routine|narrow|varied|full): (\d+) moments, (\d+) idle, (\d+) actions of (\d+) kinds, making (\d+), people (\d+)$"
)


# Since auto_ai #79 a reflection also records what started it and how many actions Murmel had
# completed since the last one (the floor is REFLECT_MIN_ACTIONS). The trigger is kept only from this allowlist.
REFLECT_TRIGGERS = ("importance", "nap", "night", "look-back")


def parse_reflection_trigger(trigger: object, done: object) -> tuple:
    """(trigger, done); each None unless it has the known shape."""
    t = trigger if isinstance(trigger, str) and trigger in REFLECT_TRIGGERS else None
    n = done if isinstance(done, int) and not isinstance(done, bool) and 0 <= done < 100_000 else None
    return (t, n)


def parse_reflection_why(why: object) -> tuple:
    """(tier, moments, idle, actions, kinds, making, people); all None unless it matches the known shape."""
    if not isinstance(why, str):
        return (None,) * 7
    m = WHY_RE.match(why)
    if m:
        return (m.group(1), *(int(g) for g in m.groups()[1:]))
    return (why if why in REFLECT_TIERS else None,) + (None,) * 6


# A post's link and status are labels from auto_ai gateway/social (LINK_TARGETS, and the states a post moves
# through). Anything else becomes 'other', so a changed or unexpected value can never carry text through.
POST_LINKS = ("none", "world", "shop", "tip_jar")
POST_STATUSES = ("posting", "posted", "failed", "deleted", "rejected")


def post_label(value: object, allowed: tuple[str, ...], empty: str | None = None) -> str | None:
    """`value` if it is one of `allowed`; `empty` when missing or blank; otherwise 'other'."""
    if value is None or value == "":
        return empty
    return value if isinstance(value, str) and value in allowed else "other"


# Action narration is templated: "<name> sets off for X." We classify only the part before the
# first quote, so a title or a note's text can never change the label.
ACTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("set_goal", re.compile(r"^New goal:")),
    ("move", re.compile(r" sets off for ")),
    ("make_art", re.compile(r" made an artwork")),
    ("photograph", re.compile(r" took a photograph")),
    ("write_code", re.compile(r" wrote a code project")),
    ("write", re.compile(r" wrote an? ")),
    ("compose", re.compile(r" composed $")),
    ("exhibit", re.compile(r" hangs $")),
    ("take_down", re.compile(r" takes down $")),
    ("leave_note", re.compile(r" leaves a note")),
    ("name_thing", re.compile(r" names ")),
    ("post_social", re.compile(r" posts( on social media)?:")),
    ("propose_collection", re.compile(r" proposes a collection")),
    ("propose_release", re.compile(r" proposes releasing $")),
    ("request_ability", re.compile(r" decides it wants a new ability")),
    ("request_build", re.compile(r" asks to open an? ")),
)


def classify_action(text: str) -> str:
    head = text.split('"', 1)[0]
    for label, pattern in ACTION_PATTERNS:
        if pattern.search(head):
            return label
    return "other"


def snapshot_time(path: Path) -> datetime | None:
    """The Pacific time a snapshot was taken (naive, like every other timestamp in the warehouse).
    auto_ai deploy/backup.mjs names files from toISOString(), which is UTC."""
    m = SNAPSHOT_RE.match(path.name)
    if not m:
        return None
    day, hh, mm, ss = m.groups()
    utc = datetime.fromisoformat(f"{day}T{hh}:{mm}:{ss}").replace(tzinfo=UTC)
    return utc.astimezone(PACIFIC).replace(tzinfo=None)


def snapshots(folder: Path) -> list[tuple[datetime, Path]]:
    found = [(t, p) for p in folder.glob("world-*.db") if (t := snapshot_time(p))]
    return sorted(found)


@dataclass
class LoadResult:
    file: str
    rows: dict[str, int]


DDL = """
CREATE SCHEMA IF NOT EXISTS raw;
CREATE TABLE IF NOT EXISTS raw._loads (file VARCHAR PRIMARY KEY, snapshot_at TIMESTAMP, loaded_at TIMESTAMP, rows JSON);
CREATE TABLE IF NOT EXISTS raw.ledger (id BIGINT PRIMARY KEY, at_ms BIGINT, kind VARCHAR, amount DOUBLE, model VARCHAR, mode VARCHAR,
  tokens_in BIGINT, tokens_out BIGINT, tokens_cache_read BIGINT, tokens_cache_write BIGINT);
CREATE TABLE IF NOT EXISTS raw.events (id BIGINT PRIMARY KEY, at_ms BIGINT, type VARCHAR, actor VARCHAR, action VARCHAR,
  mode VARCHAR, model VARCHAR, location_id VARCHAR, minutes DOUBLE, artifact_id BIGINT, artifact_kind VARCHAR,
  is_photograph BOOLEAN, is_exhibit BOOLEAN);
CREATE TABLE IF NOT EXISTS raw.artifacts (id BIGINT, at_ms BIGINT, kind VARCHAR, status VARCHAR, exhibit_slot BIGINT);
CREATE TABLE IF NOT EXISTS raw.metrics (day VARCHAR, key VARCHAR, n BIGINT);
CREATE TABLE IF NOT EXISTS raw.proposals (id BIGINT, at_ms BIGINT, artifact_id BIGINT, channel VARCHAR, price_usd DOUBLE, status VARCHAR);
CREATE TABLE IF NOT EXISTS raw.store_sales (id VARCHAR, at_ms BIGINT, product_id VARCHAR, net_usd DOUBLE, reversed BOOLEAN);
CREATE TABLE IF NOT EXISTS raw.social_posts (id BIGINT, at_ms BIGINT, platform VARCHAR, kind VARCHAR, artifact_id BIGINT, is_reply BOOLEAN);
CREATE TABLE IF NOT EXISTS raw.memory_snapshots (snapshot_at TIMESTAMP, id BIGINT, at_ms BIGINT, kind VARCHAR, importance DOUBLE, last_accessed_ms BIGINT);
CREATE TABLE IF NOT EXISTS raw.follower_snapshots (snapshot_at TIMESTAMP, platform VARCHAR, checked_at BIGINT, followers BIGINT);
-- Columns added after the first release (new columns go at the end, in this order).
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS is_reflection BOOLEAN;
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS tool VARCHAR;
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS reflect_tier VARCHAR;
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS reflect_moments BIGINT;
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS reflect_idle BIGINT;
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS reflect_actions BIGINT;
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS reflect_kinds BIGINT;
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS reflect_making BIGINT;
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS reflect_people BIGINT;
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS reflect_trigger VARCHAR;
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS reflect_done BIGINT;
ALTER TABLE raw.social_posts ADD COLUMN IF NOT EXISTS link VARCHAR;
ALTER TABLE raw.social_posts ADD COLUMN IF NOT EXISTS status VARCHAR;
ALTER TABLE raw.social_posts ADD COLUMN IF NOT EXISTS asks BOOLEAN;
ALTER TABLE raw.proposals ADD COLUMN IF NOT EXISTS kind VARCHAR;
ALTER TABLE raw.proposals ADD COLUMN IF NOT EXISTS pwyw BOOLEAN;
ALTER TABLE raw.proposals ADD COLUMN IF NOT EXISTS decided_at_ms BIGINT;
ALTER TABLE raw.proposals ADD COLUMN IF NOT EXISTS repriced_at_ms BIGINT;
ALTER TABLE raw.proposals ADD COLUMN IF NOT EXISTS external_id VARCHAR;
-- auto_ai #186/#187: whose row it is. 'murmel' for every row from before there were other beings.
ALTER TABLE raw.ledger ADD COLUMN IF NOT EXISTS being VARCHAR;
ALTER TABLE raw.events ADD COLUMN IF NOT EXISTS being VARCHAR;
ALTER TABLE raw.artifacts ADD COLUMN IF NOT EXISTS being VARCHAR;
ALTER TABLE raw.memory_snapshots ADD COLUMN IF NOT EXISTS being VARCHAR;
-- History: the mutable tables above keep only the newest state, so each snapshot's state is also kept here.
CREATE TABLE IF NOT EXISTS raw.proposal_versions (snapshot_at TIMESTAMP, id BIGINT, status VARCHAR, price_usd DOUBLE, pwyw BOOLEAN,
  decided_at_ms BIGINT, repriced_at_ms BIGINT);
CREATE TABLE IF NOT EXISTS raw.artifact_versions (snapshot_at TIMESTAMP, id BIGINT, status VARCHAR, exhibit_slot BIGINT);
"""


def _src(path: Path) -> sqlite3.Connection:
    # Read-only and immutable: never touch the backup (no -wal/-shm files written next to it).
    con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _has_table(src: sqlite3.Connection, name: str) -> bool:
    return src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _cols(src: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in src.execute(f"PRAGMA table_info({table})")}


MURMEL = "murmel"
BEING_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")  # auto_ai shared/beings.ts isBeingId


def _being_col(src: sqlite3.Connection, table: str) -> str:
    """The `being` column, or Murmel's id for a snapshot from before beings had ids (auto_ai #186)."""
    return "being" if "being" in _cols(src, table) else f"'{MURMEL}'"


def being_label(value: object) -> str:
    """A being id as auto_ai checks it; anything else is kept out of the warehouse as 'other'."""
    return value if isinstance(value, str) and BEING_RE.match(value) else "other"


def _max_id(wh: duckdb.DuckDBPyConnection, table: str) -> int:
    return one(wh, f"SELECT COALESCE(MAX(id), 0) FROM raw.{table}")[0]


def _ledger_rows(src: sqlite3.Connection, after: int) -> list[tuple]:
    out = []
    being = _being_col(src, "ledger")
    for r in src.execute(f"SELECT id, at, kind, amount, detail, {being} AS being FROM ledger WHERE id > ? ORDER BY id", (after,)):
        d: dict = {}
        if r["kind"] == "compute":  # compute details are JSON token counts; other kinds' details are free text
            try:
                d = json.loads(r["detail"])
            except (TypeError, ValueError):
                d = {}
        out.append(
            (
                r["id"],
                r["at"],
                r["kind"],
                r["amount"],
                d.get("model"),
                d.get("mode"),
                d.get("in"),
                d.get("out"),
                d.get("cr"),
                d.get("cw"),
                being_label(r["being"]),
            )
        )
    return out


def _event_rows(src: sqlite3.Connection, after: int) -> list[tuple]:
    out = []
    being = _being_col(src, "events")
    for r in src.execute(f"SELECT id, at, type, actor, text, data, {being} AS being FROM events WHERE id > ? ORDER BY id", (after,)):
        try:
            raw = json.loads(r["data"]) if r["data"] else {}
        except ValueError:
            raw = {}
        d = {k: raw.get(k) for k in EVENT_DATA_KEYS} if isinstance(raw, dict) else {}
        action = classify_action(r["text"]) if r["type"] == "action" and r["actor"] == "agent" else None
        raw_tool = d.get("tool")
        tool = raw_tool if isinstance(raw_tool, str) and TOOL_RE.match(raw_tool) else None
        artifact_id = d["artifactId"] if isinstance(d.get("artifactId"), int) else None
        minutes = d["minutes"] if isinstance(d.get("minutes"), (int, float)) else None
        out.append(
            (
                r["id"],
                r["at"],
                r["type"],
                r["actor"],
                action,
                d.get("mode") if isinstance(d.get("mode"), str) else None,
                d.get("model") if isinstance(d.get("model"), str) else None,
                d.get("locationId") if isinstance(d.get("locationId"), str) else None,
                minutes,
                artifact_id,
                d.get("kind") if isinstance(d.get("kind"), str) else None,
                bool(d.get("photograph")),
                bool(d.get("exhibit")),
                bool(d.get("reflection")),
                tool,
                *(parse_reflection_why(d.get("why")) if d.get("reflection") else (None,) * 7),
                *(parse_reflection_trigger(d.get("trigger"), d.get("done")) if d.get("reflection") else (None, None)),
                being_label(r["being"]),
            )
        )
    return out


def _replace(wh: duckdb.DuckDBPyConnection, table: str, rows: list[tuple]) -> int:
    wh.execute(f"DELETE FROM raw.{table}")
    if rows:
        wh.executemany(f"INSERT INTO raw.{table} VALUES ({', '.join('?' * len(rows[0]))})", rows)
    return len(rows)


def _append(wh: duckdb.DuckDBPyConnection, table: str, rows: list[tuple]) -> int:
    if rows:
        wh.executemany(f"INSERT INTO raw.{table} VALUES ({', '.join('?' * len(rows[0]))})", rows)
    return len(rows)


def load_snapshot(wh: duckdb.DuckDBPyConnection, path: Path, taken: datetime) -> LoadResult:
    src = _src(path)
    rows: dict[str, int] = {}
    try:
        wh.execute("BEGIN")
        events_after = _max_id(wh, "events")
        schema.record(wh, path.name, taken, schema.observe(src, events_after))
        rows["ledger"] = _append(wh, "ledger", _ledger_rows(src, _max_id(wh, "ledger")))
        rows["events"] = _append(wh, "events", _event_rows(src, events_after))

        if _has_table(src, "artifacts"):
            slot = "exhibit_slot" if "exhibit_slot" in _cols(src, "artifacts") else "NULL"
            being = _being_col(src, "artifacts")
            arts = [tuple(r) for r in src.execute(f"SELECT id, at, kind, status, {slot}, {being} FROM artifacts")]
            arts = [(*a[:5], being_label(a[5])) for a in arts]
            rows["artifacts"] = _replace(wh, "artifacts", arts)
            rows["artifact_versions"] = _append(wh, "artifact_versions", [(taken, a[0], a[3], a[4]) for a in arts])
        if _has_table(src, "metrics"):
            rows["metrics"] = _replace(wh, "metrics", [tuple(r) for r in src.execute("SELECT day, key, n FROM metrics")])
        if _has_table(src, "proposals"):
            cols = _cols(src, "proposals")
            opt = ", ".join(c if c in cols else "NULL" for c in ("kind", "pwyw", "decided_at", "repriced_at", "external_id"))
            props = [tuple(r) for r in src.execute(f"SELECT id, at, artifact_id, channel, price_usd, status, {opt} FROM proposals")]
            props = [(*p[:7], None if p[7] is None else bool(p[7]), *p[8:]) for p in props]
            rows["proposals"] = _replace(wh, "proposals", props)
            rows["proposal_versions"] = _append(wh, "proposal_versions", [(taken, p[0], p[5], p[4], p[7], p[8], p[9]) for p in props])
        if _has_table(src, "store_sales"):
            rows["store_sales"] = _replace(
                wh,
                "store_sales",
                [
                    (r[0], r[1], r[2], r[3], bool(r[4]))
                    for r in src.execute("SELECT id, at, product_id, net_usd, reversed FROM store_sales")
                ],
            )
        if _has_table(src, "social_posts"):
            cols = _cols(src, "social_posts")
            reply = "mention_id IS NOT NULL" if "mention_id" in cols else "0"
            link = "link" if "link" in cols else "NULL"
            status = "status" if "status" in cols else "NULL"
            asks = "asks" if "asks" in cols else "0"
            rows["social_posts"] = _replace(
                wh,
                "social_posts",
                [
                    (
                        r[0],
                        r[1],
                        r[2],
                        r[3],
                        r[4],
                        bool(r[5]),
                        post_label(r[6], POST_LINKS, empty="none"),
                        post_label(r[7], POST_STATUSES),
                        bool(r[8]),
                    )
                    for r in src.execute(f"SELECT id, at, platform, kind, artifact_id, {reply}, {link}, {status}, {asks} FROM social_posts")
                ],
            )

        rows["memory_snapshots"] = _append(
            wh,
            "memory_snapshots",
            [
                (taken, *tuple(r)[:5], being_label(r[5]))
                for r in src.execute(f"SELECT id, at, kind, importance, last_accessed, {_being_col(src, 'memories')} FROM memories")
            ],
        )
        followers = []
        for r in src.execute("SELECT key, value FROM kv WHERE key LIKE 'social_followers_%'"):
            try:
                v = json.loads(r["value"])
                followers.append((taken, r["key"].removeprefix("social_followers_"), int(v["at"]), int(v["n"])))
            except (ValueError, KeyError, TypeError):
                continue
        rows["follower_snapshots"] = _append(wh, "follower_snapshots", followers)

        wh.execute("INSERT INTO raw._loads VALUES (?, ?, now(), ?)", (path.name, taken, json.dumps(rows)))
        wh.execute("COMMIT")
    except Exception:
        wh.execute("ROLLBACK")
        raise
    finally:
        src.close()
    return LoadResult(path.name, rows)


def extract(backups: Path, warehouse: Path) -> list[LoadResult]:
    """Load every snapshot in `backups` not loaded before. Returns what each new one added."""
    warehouse.parent.mkdir(parents=True, exist_ok=True)
    wh = duckdb.connect(str(warehouse))
    try:
        wh.execute(DDL)
        wh.execute(schema.DDL)
        done = {r[0] for r in wh.execute("SELECT file FROM raw._loads").fetchall()}
        latest_done = one(wh, "SELECT MAX(snapshot_at) FROM raw._loads")[0]
        results = []
        for taken, path in snapshots(backups):
            # Mutable tables take the newest state, so never apply an older snapshot after a newer one.
            if path.name in done or (latest_done and taken <= latest_done):
                continue
            results.append(load_snapshot(wh, path, taken))
        return results
    finally:
        wh.close()
