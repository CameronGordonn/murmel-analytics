"""Aggregates that are safe to show anyone, for the public "Murmel by the numbers" page.

Every file is counts, money, dates and fixed labels: no visitor, post or work text, no names, and nothing
per visitor. The extractor already never loads free text. This is a second boundary: each exported value
must be a number, a boolean, an ISO date or one of a fixed set of labels, and `check_public` refuses
anything else before a file is written.

Each file is `{rows, meta}`. `meta` carries this module's own source and the snapshot range, so a reader
can see how each number was made.
"""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime
from pathlib import Path

import duckdb
import numpy as np

from .analysis import by_hour_of_day, load_hourly_spend, load_wallet, log_pace_sd, simulate_runway
from .health import SIGNALS, detect_drops
from .launch import PLAN, dispersion, lasting_power
from .rates import FUNNEL_STAGES, funnel
from .sql import one
from .survival import kaplan_meier, rate_bound

FUNNEL_SINCE = date(2026, 11, 19)  # ?via= tagging went live
LABELS = {name for name, _, _ in FUNNEL_STAGES} | {label for _, label in SIGNALS} | {"work", "tip_jar"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?$")


class NotPublic(ValueError):
    pass


def check_public(rows: list[dict]) -> None:
    """Refuse any value that isn't a number, a boolean, None, an ISO date or a known label."""
    for row in rows:
        for k, v in row.items():
            if not re.match(r"^[a-z][a-z0-9_]*$", k):
                raise NotPublic(f"column name {k!r}")
            if v is None or isinstance(v, bool) or (isinstance(v, (int, float)) and math.isfinite(v)):
                continue
            if isinstance(v, str) and (v in LABELS or DATE_RE.match(v)):
                continue
            raise NotPublic(f"{k}={v!r}")


def _d(x) -> str:
    return str(x)[:10]


def daily(con: duckdb.DuckDBPyConnection) -> list[dict]:
    rows = con.execute(
        """
        select d.day, f.visits, f.posts_sent, d.works_made, d.actions, d.model_calls,
               round(d.spent_usd, 4) as spent_usd, round(d.balance_end_usd, 4) as balance_usd
        from marts.fct_daily as d join marts.fct_funnel_daily as f using (day)
        where f.is_complete order by d.day
        """
    ).fetchall()
    cols = ["day", "visits", "posts", "works_made", "actions", "model_calls", "spent_usd", "balance_usd"]
    return [dict(zip(cols, (_d(r[0]), *(int(x) for x in r[1:6]), float(r[6]), float(r[7])), strict=True)) for r in rows]


def funnel_rows(con: duckdb.DuckDBPyConnection) -> list[dict]:
    cols = con.execute(
        "select * exclude (day, keeper_excluded, is_complete) from marts.fct_funnel_daily where is_complete and day >= ?", [FUNNEL_SINCE]
    ).fetchnumpy()
    totals = {k: float(np.nansum(np.asarray(v, dtype=float))) for k, v in cols.items()}
    return [
        {
            "stage": s.name,
            "events": int(s.rate.events),
            "base": int(s.rate.exposure),
            "naive": None if s.rate.naive is None else round(s.rate.naive, 4),
            "mean": round(s.rate.mean, 4),
            "lo": round(s.rate.lo, 4),
            "hi": round(s.rate.hi, 4),
        }
        for s in funnel(totals)
        if s.rate.exposure >= 5
    ]


def runway(con: duckdb.DuckDBPyConnection, floor: float = 0.25) -> tuple[list[dict], list[dict]]:
    """(summary row, balance bands per future day), as notebook 01 computes them; empty with under a day of data."""
    hod, usd = load_hourly_spend(con)
    try:
        groups = by_hour_of_day(hod, usd)
    except ValueError:
        return [], []
    balance = load_wallet(con)
    newest = one(con, "select max(snapshot_at) from raw._loads")[0]
    days = con.execute("select day, spent_usd from marts.fct_daily order by day").fetchall()
    full = [s for d, s in days[1:] if datetime.combine(d, datetime.min.time()).timestamp() + 86400 <= newest.timestamp() + 3600]
    sim = simulate_runway(groups, balance=balance, floor=floor, horizon_days=365, n_sims=5000, pace_sd=log_pace_sd(np.array(full)), seed=42)
    q = sim.quantiles()
    summary = [
        {
            "balance_usd": round(balance, 2),
            "spend_per_day_usd": round(float(sim.daily_spend.mean()), 4),
            # A future that never reaches the floor within a year is infinite; such a quantile is left empty.
            **{
                f"{k}_days": (round(q[v]) if math.isfinite(q[v]) else None)
                for k, v in (("median", 0.5), ("p05", 0.05), ("p25", 0.25), ("p75", 0.75), ("p95", 0.95))
            },
            "p_within_60": round(sim.p_floor_within(60), 3),
            "p_within_90": round(sim.p_floor_within(90), 3),
            "floor_usd": floor,
        }
    ]
    horizon = int(min(365, math.ceil(q[0.95] * 1.15))) if math.isfinite(q[0.95]) else 365
    paths = np.clip(sim.balance_paths[:, :horizon], 0, None)
    qs = {k: np.quantile(paths, v, axis=0) for k, v in (("p05", 0.05), ("p25", 0.25), ("p50", 0.5), ("p75", 0.75), ("p95", 0.95))}
    bands = [{"day": i + 1, **{k: round(float(a[i]), 3) for k, a in qs.items()}} for i in range(0, horizon, 2)]
    return summary, bands


def power(con: duckdb.DuckDBPyConnection) -> list[dict]:
    base = np.array(
        [
            r[0]
            for r in con.execute(
                "select visits from marts.fct_funnel_daily where is_complete and day >= ? order by day", [PLAN.baseline_from]
            ).fetchall()
        ],
        dtype=float,
    )
    mu, phi = max(base.mean(), 0.5) if base.size else 1.0, dispersion(base)
    return [
        {
            "lift": r,
            "baseline_7": round(lasting_power(mu, 7, phi, r, n_sims=300), 3),
            "baseline_14": round(lasting_power(mu, 14, phi, r, n_sims=300), 3),
        }
        for r in (1, 1.5, 2, 3, 4, 5, 6, 8)
    ]


def waits(con: duckdb.DuckDBPyConnection) -> tuple[list[dict], list[dict]]:
    """(each work proposal's wait, Kaplan-Meier steps). Pending ones are censored."""
    rows = con.execute(
        "select proposal_id, wait_hours, wait_ended from marts.fct_listings where kind = 'work' order by proposal_id"
    ).fetchall()
    props = [{"proposal": int(i), "hours": round(float(h), 1), "decided": bool(e)} for i, h, e in rows]
    km = kaplan_meier([p["hours"] for p in props], [p["decided"] for p in props])
    steps = [{"hours": 0.0, "still_waiting": 1.0}] + [
        {"hours": float(t), "still_waiting": round(float(s), 4)} for t, s in zip(km.times, km.survival, strict=True)
    ]
    return props, steps


def listings(con: duckdb.DuckDBPyConnection) -> list[dict]:
    rows = con.execute("select listed_days, sold from marts.fct_listings where listed").fetchall()
    if not rows:
        return []
    b = rate_bound([r[0] for r in rows], [r[1] for r in rows], horizon=30)
    return [
        {
            "listings": len(rows),
            "listing_days": round(b.exposure, 1),
            "sales": b.events,
            "sales_per_day_hi": round(b.hi, 4),
            "p_sell_30d_hi": round(b.p_by_horizon_hi, 3),
        }
    ]


def health_backtest(con: duckdb.DuckDBPyConnection) -> list[dict]:
    """For each complete day, whether the health check (as it is now) would have flagged a drop ending that day."""
    d = con.execute(
        """select d.day, d.actions, d.works_made, d.model_calls, f.posts_sent from marts.fct_daily as d
           join marts.fct_funnel_daily as f using (day) where f.is_complete order by d.day"""
    ).fetchnumpy()
    out = []
    for i in range(len(d["day"])):
        cut = {k: v[: i + 1] for k, v in d.items()}
        drops = detect_drops(cut["day"], {k: cut[k] for k, _ in SIGNALS})
        posts = next((x for x in drops if x.signal == "posts_sent"), None)
        out.append(
            {
                "day": _d(d["day"][i]),
                "flagged": bool(drops),
                "signals": len(drops),
                "posts_window_days": posts.days if posts else None,
                "posts_observed": posts.observed if posts else None,
                "posts_expected": round(posts.expected, 1) if posts else None,
                "p": round(posts.p, 4) if posts else None,
            }
        )
    return out


def pipeline(con: duckdb.DuckDBPyConnection) -> list[dict]:
    snaps, first, last = one(con, "select count(*), min(snapshot_at), max(snapshot_at) from raw._loads")
    models = one(con, "select count(*) from information_schema.tables where table_schema in ('staging', 'marts', 'history', 'monitoring')")[
        0
    ]
    events, ledger = one(con, "select (select count(*) from raw.events), (select count(*) from raw.ledger)")
    return [
        {
            "snapshots": snaps,
            "first_snapshot": f"{first:%Y-%m-%d %H:%M}",
            "last_snapshot": f"{last:%Y-%m-%d %H:%M}",
            "events": events,
            "ledger_entries": ledger,
            "warehouse_tables": models,
        }
    ]


def export(con: duckdb.DuckDBPyConnection, out: Path) -> dict[str, int]:
    """Write every public dataset to `out` as JSON. Returns rows per file."""
    out.mkdir(parents=True, exist_ok=True)
    snap = one(con, "select max(snapshot_at) from raw._loads")[0]
    code = Path(__file__).read_text()
    run_summary, run_bands = runway(con)
    props, steps = waits(con)
    sets = {
        "daily": daily(con),
        "funnel": funnel_rows(con),
        "runway": run_summary,
        "runway_bands": run_bands,
        "power": power(con),
        "waits": props,
        "wait_steps": steps,
        "listings": listings(con),
        "health_backtest": health_backtest(con),
        "pipeline": pipeline(con),
    }
    written = {}
    for name, rows in sets.items():
        check_public(rows)
        meta = [
            {"label": "public.py", "value": code, "type": "code", "lang": "python"},
            {"label": "Input", "value": f"Murmel's backup snapshots through {snap:%Y-%m-%d %H:%M} PT, via the murmel-analytics warehouse"},
        ]
        (out / f"{name}.json").write_text(json.dumps({"rows": rows, "meta": meta}, separators=(",", ":")))
        written[name] = len(rows)
    return written
