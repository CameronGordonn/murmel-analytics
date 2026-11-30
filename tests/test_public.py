import json
from pathlib import Path

import duckdb
import pytest

from murmel_analytics import transform
from murmel_analytics.extract import extract
from murmel_analytics.public import NotPublic, check_public, export
from test_extract import SECRETS, make_snapshot


def test_check_public_allows_only_numbers_dates_and_labels():
    check_public(
        [{"day": "2026-11-28", "visits": 3, "spent_usd": 0.05, "flagged": True, "p": None, "stage": "sales per visit", "kind": "work"}]
    )
    check_public([{"last_snapshot": "2026-11-29 04:17"}])
    for bad in ({"note": "Sam Private"}, {"x": float("nan")}, {"Bad Key": 1}, {"stage": "sales per visit; Sam"}):
        with pytest.raises(NotPublic):
            check_public([bad])


@pytest.mark.slow
def test_export_writes_only_aggregates(tmp_path: Path):
    backups = tmp_path / "backups"
    backups.mkdir()
    make_snapshot(backups, "world-2026-11-18_12-17-00.db")
    make_snapshot(backups, "world-2026-11-19_12-17-00.db", extra=True)
    wh = tmp_path / "wh.duckdb"
    extract(backups, wh)
    assert transform(wh)
    out = tmp_path / "public"
    written = export(duckdb.connect(str(wh), read_only=True), out)
    assert set(written) == {p.stem for p in out.glob("*.json")}
    for f in out.glob("*.json"):
        doc = json.loads(f.read_text())
        rows_text = json.dumps(doc["rows"])
        for s in SECRETS:
            assert s not in rows_text and s not in json.dumps(doc["meta"][1])
        assert doc["meta"][0]["label"] == "public.py"
    daily = json.loads((out / "daily.json").read_text())["rows"]
    assert daily and set(daily[0]) == {"day", "visits", "posts", "works_made", "actions", "model_calls", "spent_usd", "balance_usd"}
