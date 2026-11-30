"""A short health note after each refresh: is Murmel still living normally, and does anything need the keeper?

Activity drops: for each daily signal (actions, works made, posts, model calls), the last 1, 2 and 3
complete days are compared with what the 14 days before them predict. The model is the same quasi-Poisson
counterfactual as the launch analysis: a rate drawn from the baseline posterior, then negative-binomial
days with the baseline's own day-to-day spread. A window is flagged when its total is in the bottom 1%
of that prediction and under half of what was expected. Both conditions are needed, so a noisy signal
needs a real drop and a steady one isn't flagged for a small dip.

This describes; it never steers. A quiet stretch can be Murmel's own choice, so the note says what
changed and leaves the reading to the keeper.

Also checked: how fresh the newest snapshot is, proposals waiting long for the keeper, the wallet's runway
at the last week's pace, and schema drift.
"""

from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import numpy as np

from .launch import counterfactual_totals
from .sql import one

SIGNALS = (("actions", "actions"), ("works_made", "works made"), ("posts_sent", "posts"), ("model_calls", "model calls"))
WINDOWS = (1, 2, 3)
BASELINE_DAYS = 14
MIN_BASELINE_DAYS = 5
ALERT_P = 0.01
ALERT_RATIO = 0.5
STALE_HOURS = 50  # the server backs up daily at 04:17 PT; this allows one missed day
WAIT_HOURS = 48
RUNWAY_WARN_DAYS = 30


@dataclass(frozen=True)
class Drop:
    signal: str
    label: str
    days: int  # window length
    end: str  # last day of the window
    observed: float
    expected: float  # median of the prediction
    p: float  # P(a total this low or lower | no change)


def detect_drops(days: np.ndarray, series: dict[str, np.ndarray], n: int = 20_000, seed: int = 0) -> list[Drop]:
    """Drops ending on the last day given. `days` and every series are aligned, complete days only.
    Only the longest flagged window per signal is kept, since a 3-day drop also shows in its last day."""
    out: list[Drop] = []
    for key, label in SIGNALS:
        if key not in series:
            continue
        x = np.asarray(series[key], dtype=float)
        found = None
        for w in WINDOWS:
            base = x[max(0, len(x) - w - BASELINE_DAYS) : len(x) - w]
            if base.size < MIN_BASELINE_DAYS or base.sum() == 0:
                continue
            obs = x[-w:].sum()
            cf = counterfactual_totals(base, w, n=n, seed=seed)
            p = float(np.mean(cf <= obs))
            expected = float(np.median(cf))
            if p < ALERT_P and obs < ALERT_RATIO * expected:
                found = Drop(key, label, w, str(days[-1])[:10], obs, expected, p)
        if found:
            out.append(found)
    return out


@dataclass
class Health:
    last_day: str
    snapshot_at: datetime
    snapshot_age_h: float
    drops: list[Drop] = field(default_factory=list)
    waiting: list[tuple[int, float]] = field(default_factory=list)  # (proposal id, hours) waiting over WAIT_HOURS
    balance: float | None = None
    spend_per_day: float | None = None
    runway_days: float | None = None
    drift: int = 0

    @property
    def alerts(self) -> list[str]:
        a = [
            f"{d.label}: {d.observed:g} over the last {_days(d.days)}, against about {d.expected:g} expected (p={d.p:.3f})"
            for d in self.drops
        ]
        if self.snapshot_age_h > STALE_HOURS:
            a.append(f"the newest snapshot is {self.snapshot_age_h:.0f} hours old: are backups and pulls running?")
        if self.runway_days is not None and self.runway_days < RUNWAY_WARN_DAYS:
            a.append(f"the wallet lasts about {self.runway_days:.0f} days at last week's pace")
        return a

    @property
    def notes(self) -> list[str]:
        n = []
        if self.waiting:
            ids = ", ".join(f"#{i} ({h:.0f}h)" for i, h in self.waiting)
            n.append(f"proposals waiting over {WAIT_HOURS}h for the keeper: {ids}")
        if self.drift:
            n.append(f"auto_ai's data changed shape: {self.drift} difference(s), see `murmel-analytics schema`")
        return n

    @property
    def status(self) -> str:
        return "ALERT" if self.alerts else ("note" if self.notes else "ok")


def _days(n: int) -> str:
    return "day" if n == 1 else f"{n} days"


def check(con: duckdb.DuckDBPyConnection, now: datetime | None = None) -> Health:
    """`now` is naive Pacific time (default: the current time)."""
    from .extract import PACIFIC

    now = now or datetime.now(PACIFIC).replace(tzinfo=None)
    snap = one(con, "select max(snapshot_at) from raw._loads")[0]
    last_complete = snap.date() - timedelta(days=1)
    daily = con.execute(
        """
        select d.day, d.actions, d.works_made, d.model_calls, coalesce(f.posts_sent, 0) as posts_sent, d.spent_usd
        from marts.fct_daily as d left join marts.fct_funnel_daily as f using (day)
        where d.day <= ? order by d.day
        """,
        [last_complete],
    ).fetchnumpy()
    h = Health(last_day=str(last_complete), snapshot_at=snap, snapshot_age_h=(now - snap).total_seconds() / 3600)
    if len(daily["day"]):
        h.drops = detect_drops(daily["day"], {k: daily[k] for k, _ in SIGNALS})
        week = np.asarray(daily["spent_usd"], dtype=float)[-7:]
        h.spend_per_day = float(week.mean())
    h.balance = float(one(con, "select coalesce(sum(amount_usd), 0) from staging.stg_ledger")[0])
    if h.spend_per_day:
        h.runway_days = h.balance / h.spend_per_day
    h.waiting = [
        (int(i), float(w))
        for i, w in con.execute(
            "select proposal_id, wait_hours from marts.fct_listings where not wait_ended and wait_hours > ? order by proposal_id",
            [WAIT_HOURS],
        ).fetchall()
    ]
    if one(con, "select count(*) from information_schema.tables where table_schema = 'monitoring' and table_name = 'schema_drift'")[0]:
        h.drift = int(one(con, "select count(*) from monitoring.schema_drift")[0])
    return h


def note_text(h: Health) -> str:
    lines = [f"health: {h.status}. Data through {h.last_day} (snapshot {h.snapshot_at:%Y-%m-%d %H:%M} PT, {h.snapshot_age_h:.0f}h old)."]
    lines += [f"  ! {a}" for a in h.alerts]
    lines += [f"  - {n}" for n in h.notes]
    if h.runway_days is not None:
        lines.append(f"  wallet ${h.balance:.2f}, spending ${h.spend_per_day:.3f}/day over the last week: about {h.runway_days:.0f} days")
    return "\n".join(lines)


def write(h: Health, folder: Path) -> None:
    """The latest note to health.md, and one JSON line per refresh to health.log (both git-ignored)."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "health.md").write_text(note_text(h) + "\n")
    entry = {"at": h.snapshot_at.isoformat(), "last_day": h.last_day, "status": h.status, "alerts": h.alerts, "notes": h.notes}
    with (folder / "health.log").open("a") as f:
        f.write(json.dumps(entry) + "\n")


def notify(h: Health, topic: str | None = None) -> bool:
    """Send alerts (never 'ok' or notes) to an ntfy topic, if MURMEL_NTFY_TOPIC is set. Aggregates only."""
    topic = topic or os.environ.get("MURMEL_NTFY_TOPIC")
    if not topic or not h.alerts:
        return False
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}", data="\n".join(h.alerts).encode(), headers={"Title": "Murmel health"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=10):
        return True
