"""Write a few synthetic backup snapshots (the same fake data the tests use) for CI and for trying the
pipeline without real data: `uv run python scripts/synthetic_backups.py /tmp/backups`."""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_extract import PROPOSALS, T0, H, make_snapshot  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else "synthetic-backups")
out.mkdir(parents=True, exist_ok=True)
for i, name in enumerate(["world-2026-11-18_12-17-00.db", "world-2026-11-19_12-17-00.db", "world-2026-11-20_12-17-00.db"]):
    if (out / name).exists():
        continue
    path = make_snapshot(out, name, extra=i > 0)
    con = sqlite3.connect(path)
    con.executescript(PROPOSALS)
    status, decided = ("pending", None) if i == 0 else ("published", T0 + 10 * H)
    con.execute(
        "INSERT INTO proposals (id, at, artifact_id, channel, title, description, price_usd, status, decided_at, external_id)"
        " VALUES (1, ?, 1, 'shop', 'x', 'x', ?, ?, ?, 'prodA')",
        (T0, 3.0 - (i == 2), status, decided),
    )
    con.commit()
    con.close()
print(f"wrote synthetic snapshots to {out}")
