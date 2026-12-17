"""Analyses over the warehouse: a runway forecast with uncertainty, break-even, and behaviour measures.

Kept as plain functions over numpy so they are testable without the warehouse; the notebooks
load data with the `load_*` helpers and call these.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import duckdb
import numpy as np

from .sql import one

DAYS_PER_MONTH = 365.25 / 12


# ---------- loading ----------


def connect(warehouse: Path) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(warehouse), read_only=True)


def load_hourly_spend(
    con: duckdb.DuckDBPyConnection, since: datetime | None = None, until: datetime | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Model spend per whole Pacific hour, zero-filled, from the first call (or `since`) up to the
    newest snapshot (or `until`, to see the data as it was then: the whole hours before it). Returns (hour_of_day[int], spend_usd[float]), one entry per observed hour.
    The birth call (a one-off, within a minute of the `born` event) is left out: it won't recur."""
    rows = con.execute(
        """
        with bounds as (
            select date_trunc('hour', greatest(min(c.at_local), coalesce(?::timestamp, '1970-01-01'))) as h0,
                   date_trunc('hour', coalesce(?::timestamp, (select max(snapshot_at) from raw._loads))) as h1
            from marts.fct_model_calls as c
        ),
        hours as (select unnest(generate_series(h0, h1 - interval 1 hour, interval 1 hour)) as h from bounds),
        born as (select min(at_local) as at from staging.stg_events where event_type = 'born'),
        spend as (
            select date_trunc('hour', at_local) as h, sum(cost_usd) as usd
            from marts.fct_model_calls, born
            where born.at is null or at_local not between born.at - interval 1 minute and born.at + interval 1 minute
            group by 1
        )
        select hour(hours.h), coalesce(spend.usd, 0) from hours left join spend using (h) order by hours.h
        """,
        [since, until],
    ).fetchall()
    if not rows:
        return np.array([], dtype=int), np.array([], dtype=float)
    hod, usd = zip(*rows, strict=True)
    return np.array(hod, dtype=int), np.array(usd, dtype=float)


def load_wallet(con: duckdb.DuckDBPyConnection, until: datetime | None = None) -> float:
    """The wallet balance in the newest snapshot, or (with `until`) as it stood at that Pacific time."""
    return float(
        one(
            con,
            "select coalesce(sum(amount_usd), 0) from staging.stg_ledger where ?::timestamp is null or at_local <= ?::timestamp",
            [until, until],
        )[0]
    )


# ---------- runway ----------


def by_hour_of_day(hod: np.ndarray, spend: np.ndarray) -> list[np.ndarray]:
    """Observed hourly spends grouped by hour of day. Every hour of day must have been seen at least once."""
    groups = [spend[hod == h] for h in range(24)]
    missing = [h for h, g in enumerate(groups) if g.size == 0]
    if missing:
        raise ValueError(f"no observations for hours {missing}; need at least one full day of data")
    return groups


@dataclass
class RunwaySim:
    days_to_floor: np.ndarray  # per simulation; inf when the floor isn't reached within the horizon
    balance_paths: np.ndarray  # (n_sims, horizon_days) balance at each day's end
    daily_spend: np.ndarray  # (n_sims, horizon_days)

    def quantiles(self, qs=(0.05, 0.25, 0.5, 0.75, 0.95)) -> dict[float, float]:
        """Quantiles of days to the floor; inf where that share of futures never reaches it within the horizon.

        Linear interpolation between two infinite samples is inf - inf = nan (with a RuntimeWarning). The
        samples are never nan themselves, so a nan quantile can only mean "beyond the horizon": inf."""
        with np.errstate(invalid="ignore"):
            values = np.quantile(self.days_to_floor, qs)
        return {q: (math.inf if np.isnan(v) else float(v)) for q, v in zip(qs, values, strict=True)}

    def p_floor_within(self, days: float) -> float:
        return float(np.mean(self.days_to_floor <= days))


def simulate_runway(
    groups: list[np.ndarray],
    balance: float,
    floor: float = 0.25,
    horizon_days: int = 365,
    n_sims: int = 5000,
    income_per_day: float = 0.0,
    pace_sd: float = 0.0,
    seed: int = 0,
) -> RunwaySim:
    """Monte Carlo runway: each simulated day is built hour by hour, drawing each hour's spend from what
    Murmel actually spent at that hour of day (an hour-of-day bootstrap, so nights stay cheap and busy
    hours stay busy). Assumes the future looks like the observed days: it is a forecast of the current
    pace, not of how Murmel will change.

    Hour-level noise averages out over weeks, so on its own it gives falsely narrow bands. `pace_sd`
    adds the bigger uncertainty: each simulated future runs at its own overall pace, a log-normal
    multiplier with mean 1 and this log standard deviation (see `log_pace_sd`)."""
    rng = np.random.default_rng(seed)
    daily = np.zeros((n_sims, horizon_days))
    for g in groups:
        daily += rng.choice(g, size=(n_sims, horizon_days))
    if pace_sd > 0:
        daily *= np.exp(rng.normal(-(pace_sd**2) / 2, pace_sd, size=(n_sims, 1)))
    spent = np.cumsum(daily - income_per_day, axis=1)
    paths = balance - spent
    hit = paths < floor
    days = np.where(hit.any(axis=1), hit.argmax(axis=1) + 1, np.inf)
    return RunwaySim(days_to_floor=days.astype(float), balance_paths=paths, daily_spend=daily)


def log_pace_sd(daily_totals: np.ndarray) -> float:
    """Spread of whole-day spend totals on a log scale (sample sd). Few days give a rough estimate."""
    d = np.asarray(daily_totals, dtype=float)
    d = d[d > 0]
    return float(np.std(np.log(d), ddof=1)) if d.size >= 2 else 0.0


@dataclass
class Backtest:
    """A past forecast against what happened. Days count from the forecast (day 1 = the first 24 hours after it)."""

    days: np.ndarray
    actual_spend: np.ndarray  # per day
    spend_lo: np.ndarray  # the forecast's central band for each day's spend
    spend_median: np.ndarray
    spend_hi: np.ndarray
    actual_balance: np.ndarray  # at each day's end
    balance_lo: np.ndarray
    balance_median: np.ndarray
    balance_hi: np.ndarray

    @property
    def spend_inside(self) -> np.ndarray:
        return (self.actual_spend >= self.spend_lo) & (self.actual_spend <= self.spend_hi)

    @property
    def balance_inside(self) -> np.ndarray:
        return (self.actual_balance >= self.balance_lo) & (self.actual_balance <= self.balance_hi)


def backtest_forecast(sim: RunwaySim, start_balance: float, actual_spend: np.ndarray, level: float = 0.90) -> Backtest:
    """Compare a simulated forecast with the spending that followed it. `actual_spend` is the money spent in each
    successive 24 hours after the forecast; the band is the middle `level` of the simulated futures, per day."""
    n = len(actual_spend)
    if n > sim.daily_spend.shape[1]:
        raise ValueError("more days to compare than the forecast covers")
    lo, hi = (1 - level) / 2, 1 - (1 - level) / 2
    spend = sim.daily_spend[:, :n]
    paths = sim.balance_paths[:, :n]
    actual = np.asarray(actual_spend, dtype=float)
    return Backtest(
        days=np.arange(1, n + 1),
        actual_spend=actual,
        spend_lo=np.quantile(spend, lo, axis=0),
        spend_median=np.quantile(spend, 0.5, axis=0),
        spend_hi=np.quantile(spend, hi, axis=0),
        actual_balance=start_balance - np.cumsum(actual),
        balance_lo=np.quantile(paths, lo, axis=0),
        balance_median=np.quantile(paths, 0.5, axis=0),
        balance_hi=np.quantile(paths, hi, axis=0),
    )


def bootstrap_mean_diff(
    before: np.ndarray, after: np.ndarray, level: float = 0.90, n: int = 10_000, seed: int = 0
) -> tuple[float, float, float]:
    """Mean(after) - mean(before), with a `level` percentile-bootstrap range: (difference, low, high).
    Each group is resampled on its own, so a small group widens the range."""
    before, after = np.asarray(before, dtype=float), np.asarray(after, dtype=float)
    if before.size == 0 or after.size == 0:
        raise ValueError("both groups need at least one value")
    rng = np.random.default_rng(seed)
    b = rng.choice(before, size=(n, before.size)).mean(axis=1)
    a = rng.choice(after, size=(n, after.size)).mean(axis=1)
    lo, hi = np.quantile(a - b, [(1 - level) / 2, 1 - (1 - level) / 2])
    return float(after.mean() - before.mean()), float(lo), float(hi)


def coverage_range(inside: int, n: int, level: float = 0.90) -> tuple[float, float]:
    """A `level` range for the share of days that fall inside a band, from `inside` of `n` (Jeffreys interval)."""
    from scipy.stats import beta

    a, b = inside + 0.5, n - inside + 0.5
    return float(beta.ppf((1 - level) / 2, a, b)), float(beta.ppf(1 - (1 - level) / 2, a, b))


def sales_to_break_even(net_burn_per_day: float, net_per_sale: float, hosting_per_month: float = 0.0) -> float:
    """Sales a month Murmel would need to cover its thinking (and, optionally, its hosting)."""
    if net_per_sale <= 0:
        raise ValueError("net_per_sale must be positive")
    return max(0.0, net_burn_per_day * DAYS_PER_MONTH + hosting_per_month) / net_per_sale


def net_of_fees(price: float, fee_rate: float, fee_fixed: float) -> float:
    return max(0.0, price * (1 - fee_rate) - fee_fixed)


# ---------- behaviour ----------


def shannon_entropy(counts: Counter | dict[str, int]) -> float:
    """Entropy in bits of a distribution of doings: 0 = always the same thing, log2(k) = even across k kinds."""
    n = np.array([c for c in counts.values() if c > 0], dtype=float)
    if n.size == 0:
        return 0.0
    p = n / n.sum()
    return float(-(p * np.log2(p)).sum())


@dataclass(frozen=True)
class Alternation:
    a: str
    b: str
    start: int  # index of the first element of the run
    length: int  # number of elements in the run


def alternation_runs(seq: list[str], min_length: int = 4) -> list[Alternation]:
    """Maximal stretches that bounce between exactly two values: A B A B … (at least `min_length` long)."""
    runs: list[Alternation] = []
    i = 0
    while i < len(seq) - 1:
        if seq[i] == seq[i + 1]:
            i += 1
            continue
        j = i + 1
        while j + 1 < len(seq) and seq[j + 1] == seq[j - 1]:
            j += 1
        length = j - i + 1
        if length >= min_length:
            runs.append(Alternation(seq[i], seq[i + 1], i, length))
        i = j if length > 2 else i + 1
    return runs


# ---------- prompt cache and reflection cadence (notebook 03) ----------

# Anthropic prompt-cache multipliers on base input price: a write is 1.25x (5-minute TTL) or 2x (1-hour);
# a read is 0.1x on Haiku 5.5. A read refreshes the entry's TTL.
CACHE_WRITE = {5: 1.25, 60: 2.0}


def cache_prefix_cost(times_min: np.ndarray, policy, read_mult: float = 0.1) -> float:
    """Cost of the cached prefix over a call sequence, in units of (prefix tokens x base price).

    `policy(i, prev_gap, next_gap) -> (ttl_minutes, mark)` decides, per call, whether the prompt is marked
    for caching and with which TTL. Unmarked calls on a cold cache pay 1x; any call on a warm cache reads.
    """
    t = np.asarray(times_min, dtype=float)
    cost, expires = 0.0, -np.inf
    for i, now in enumerate(t):
        prev_gap = now - t[i - 1] if i else np.inf
        next_gap = t[i + 1] - now if i + 1 < len(t) else np.inf
        ttl, mark = policy(i, prev_gap, next_gap)
        if now < expires:
            cost += read_mult
            if mark:
                expires = max(expires, now + ttl)
        elif mark:
            cost += CACHE_WRITE[ttl]
            expires = now + ttl
        else:
            cost += 1.0
    return cost


def reflections_with_floor(stretch_actions: list[int], min_actions: int) -> int:
    """How many of these trigger points would reflect if a reflection needed `min_actions` since the last one.

    Each entry is the number of actions in a stretch that ended in a reflection; a stretch below the floor
    rolls its actions into the next one instead of reflecting.
    """
    n, carried = 0, 0
    for a in stretch_actions:
        carried += a
        if carried >= min_actions:
            n += 1
            carried = 0
    return n
