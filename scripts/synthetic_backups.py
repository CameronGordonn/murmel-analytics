"""Write a few synthetic backup snapshots (the same fake data the tests use) for CI and for trying the
pipeline without real data: `uv run python scripts/synthetic_backups.py /tmp/backups`.

The last snapshot also carries SIMULATED recall-trial counters (docs/recall-trial-plan.md): a run-in on 17-23 Dec and
the 14 trial days on the real calendar, with a known effect on Murmel's penalty days (overlap lower by TRUE_DROP,
goal changes TRUE_GOAL_FACTOR times as many) and none on Ilo. One penalty day has both modes (a restart across
midnight) and one today day has too few recalls, so the exclusion rules are exercised. Not real data, and not
evidence about the penalty."""

import sqlite3
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from murmel_analytics.trial import REAL_CALENDAR, trial_days  # noqa: E402
from test_extract import PROPOSALS, T0, H, make_snapshot  # noqa: E402

TRIAL_SNAPSHOT = "world-2027-01-07_12-17-00.db"
RUN_IN = [date(2026, 12, 17) + timedelta(days=i) for i in range(7)]
TRUE_DROP = 0.20  # Murmel's overlap on penalty days
TRUE_GOAL_FACTOR = 2.0  # Murmel's goal changes per recall on penalty days
BASE_OVERLAP = {"murmel": 0.55, "neighbour": 0.50}
BASE_GOALS_PER_100 = {"murmel": 4.0, "neighbour": 3.0}
OVERLAP_SD = 0.04
BOTH_MODES_DAY = date(2026, 12, 29)  # a penalty day with a restart across midnight
FEW_RECALLS_DAY = date(2027, 1, 1)  # a today day when the being slept


def _noon_ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, 20, tzinfo=UTC).timestamp() * 1000)  # noon Pacific in winter


def add_trial(path: Path, seed: int = 20261224) -> None:
    """Add simulated recall-trial counters, model spend and works to a snapshot."""
    rng = np.random.default_rng(seed)
    con = sqlite3.connect(path)
    modes = dict(zip(trial_days(), REAL_CALENDAR, strict=True))
    metrics: list[tuple[str, str, int]] = []
    for d in RUN_IN + trial_days():
        mode = modes.get(d)
        for being in ("murmel", "neighbour"):
            n = 4 if d == FEW_RECALLS_DAY else int(rng.integers(35, 70))
            pen = being == "murmel" and mode == "penalty"
            overlap = np.clip(BASE_OVERLAP[being] - (TRUE_DROP if pen else 0) + rng.normal(0, OVERLAP_SD), 0, 1)
            goals = rng.poisson(BASE_GOALS_PER_100[being] * (TRUE_GOAL_FACTOR if pen else 1) * n / 100)
            day = d.isoformat()
            metrics += [
                (day, f"recall_overlap_milli:{being}", int(round(overlap * 1000 * n))),
                (day, f"recall_overlap_n:{being}", n),
                (day, f"goal_changes:{being}", int(goals)),
                (day, f"moves:{being}", int(rng.poisson(0.15 * n))),
            ]
            for place, share in (("garden", 0.5), ("shore", 0.3), ("hill", 0.2)):
                metrics.append((day, f"place_moments:{being}:{place}", int(n * share)))
            if mode:  # recall_mode is written only while a trial is set; Ilo's memory always uses today's recall
                metrics.append((day, f"recall_mode:{being}:{'penalty' if pen else 'today'}", n))
                if being == "murmel" and d == BOTH_MODES_DAY:
                    metrics.append((day, "recall_mode:murmel:today", 5))
    con.executemany("INSERT OR REPLACE INTO metrics VALUES (?, ?, ?)", metrics)
    # Murmel's spend and works, the same on both arms (the guardrails should stay quiet).
    for d in RUN_IN + trial_days():
        con.execute(
            "INSERT INTO ledger (at, kind, amount, detail) VALUES (?, 'compute', ?, '{}')",
            (_noon_ms(d), -round(float(rng.normal(0.12, 0.01)), 4)),
        )
        for k in range(int(rng.poisson(2.0))):
            con.execute(
                "INSERT INTO artifacts (at, kind, title, statement, content, source) VALUES (?, 'art', 'x', 'x', 'x', '')",
                (_noon_ms(d) + k * H,),
            )
    con.commit()
    con.close()


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    names = ["world-2026-11-18_12-17-00.db", "world-2026-11-19_12-17-00.db", "world-2026-11-20_12-17-00.db", TRIAL_SNAPSHOT]
    for i, name in enumerate(names):
        if (out / name).exists():
            continue
        path = make_snapshot(out, name, extra=i > 0)
        con = sqlite3.connect(path)
        con.executescript(PROPOSALS)
        status, decided = ("pending", None) if i == 0 else ("published", T0 + 10 * H)
        con.execute(
            "INSERT INTO proposals (id, at, artifact_id, channel, title, description, price_usd, status, decided_at, external_id)"
            " VALUES (1, ?, 1, 'shop', 'x', 'x', ?, ?, ?, 'prodA')",
            (T0, 3.0 - (i >= 2), status, decided),
        )
        con.commit()
        con.close()
        if name == TRIAL_SNAPSHOT:
            add_trial(path)
    print(f"wrote synthetic snapshots to {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "synthetic-backups"))
