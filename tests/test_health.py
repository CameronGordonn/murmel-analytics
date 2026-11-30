import json
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pytest

from murmel_analytics import transform
from murmel_analytics.extract import extract
from murmel_analytics.health import Drop, Health, check, detect_drops, note_text, notify, write
from test_extract import make_snapshot


def days(n: int) -> np.ndarray:
    return np.arange(np.datetime64("2026-11-01"), np.datetime64("2026-11-01") + np.timedelta64(n, "D"), np.timedelta64(1, "D"))


def test_a_stall_is_flagged_once_with_its_longest_window():
    posts = np.array([4, 5, 3, 4, 6, 4, 3, 5, 4, 4, 0, 0, 0], dtype=float)
    drops = detect_drops(days(posts.size), {"posts_sent": posts})
    assert len(drops) == 1
    d = drops[0]
    assert d.label == "posts" and d.days == 3 and d.observed == 0 and d.p < 0.01 and d.end == "2026-11-13"


def test_ordinary_noise_is_not_flagged():
    rng = np.random.default_rng(1)
    flagged = 0
    for _ in range(40):
        x = rng.negative_binomial(5, 5 / (5 + 15), size=20).astype(float)  # mean 15, overdispersed
        flagged += bool(detect_drops(days(x.size), {"actions": x}, n=5000))
    assert flagged <= 2


def test_a_quiet_day_on_a_noisy_signal_is_not_a_drop():
    works = np.array([8, 0, 2, 3, 1, 7, 1, 0], dtype=float)
    assert detect_drops(days(works.size), {"works_made": works}) == []


def test_too_little_history_says_nothing():
    assert detect_drops(days(4), {"actions": np.array([20, 20, 20, 0.0])}) == []


def test_note_alerts_and_notes():
    h = Health(
        last_day="2026-11-28",
        snapshot_at=datetime(2026, 11, 29, 4, 17),
        snapshot_age_h=60,
        drops=[Drop("posts_sent", "posts", 3, "2026-11-28", 2, 10, 0.005)],
        waiting=[(11, 50.0)],
        balance=1.0,
        spend_per_day=0.1,
        runway_days=10,
        drift=2,
    )
    assert h.status == "ALERT"
    text = note_text(h)
    assert "posts: 2 over the last 3 days" in text and "60 hours old" in text and "about 10 days" in text
    assert "#11 (50h)" in text and "2 difference(s)" in text
    assert Health(last_day="x", snapshot_at=datetime(2026, 1, 1), snapshot_age_h=1).status == "ok"


def test_write_and_notify_without_a_topic(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("MURMEL_NTFY_TOPIC", raising=False)
    h = Health(last_day="2026-11-28", snapshot_at=datetime(2026, 11, 29, 4, 17), snapshot_age_h=70)
    write(h, tmp_path)
    write(h, tmp_path)
    assert (tmp_path / "health.md").read_text().startswith("health: ALERT")
    lines = (tmp_path / "health.log").read_text().splitlines()
    assert len(lines) == 2 and json.loads(lines[0])["status"] == "ALERT"
    assert notify(h) is False  # nothing is sent unless a topic is configured


@pytest.mark.slow
def test_check_runs_on_a_built_warehouse(tmp_path: Path):
    backups = tmp_path / "backups"
    backups.mkdir()
    make_snapshot(backups, "world-2026-11-18_12-17-00.db", extra=True)
    wh = tmp_path / "wh.duckdb"
    extract(backups, wh)
    assert transform(wh)
    h = check(duckdb.connect(str(wh), read_only=True), now=datetime(2026, 11, 18, 4, 17) + timedelta(hours=72))
    assert h.last_day == "2026-11-17" and round(h.snapshot_age_h) == 72
    assert any("72 hours old" in a for a in h.alerts)
