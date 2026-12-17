import math
import warnings
from collections import Counter
from datetime import datetime

import duckdb
import numpy as np
import pytest

from murmel_analytics.analysis import (
    RunwaySim,
    alternation_runs,
    backtest_forecast,
    bootstrap_mean_diff,
    by_hour_of_day,
    cache_prefix_cost,
    coverage_range,
    load_hourly_spend,
    load_wallet,
    log_pace_sd,
    net_of_fees,
    reflections_with_floor,
    sales_to_break_even,
    shannon_entropy,
    simulate_runway,
)


def test_constant_spend_gives_an_exact_runway():
    groups = [np.array([0.01])] * 24  # $0.24 a day, every day
    sim = simulate_runway(groups, balance=2.66, floor=0.25, n_sims=50, horizon_days=30)
    # $2.41 above the floor at $0.24/day: $0.26 left after day 10, under the floor on day 11.
    assert set(sim.days_to_floor) == {11.0}
    assert sim.p_floor_within(10) == 0.0 and sim.p_floor_within(11) == 1.0


def test_income_that_covers_spending_never_hits_the_floor():
    groups = [np.array([0.01])] * 24
    sim = simulate_runway(groups, balance=5, income_per_day=0.3, n_sims=10, horizon_days=100)
    assert np.isinf(sim.days_to_floor).all()


def test_runway_quantiles_beyond_the_horizon_are_infinite_not_nan():
    # Half the futures never reach the floor: interpolating between two of them used to give nan and a warning.
    days = np.array([10.0, 20.0, np.inf, np.inf])
    sim = RunwaySim(days_to_floor=days, balance_paths=np.zeros((4, 1)), daily_spend=np.zeros((4, 1)))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        q = sim.quantiles((0.0, 0.25, 0.95))
    assert q[0.0] == 10.0 and q[0.25] == 17.5 and q[0.95] == math.inf


def test_hour_of_day_bootstrap_keeps_the_daily_cycle():
    # Busy at hour 9 only, either $0 or $1: the daily spend is always 0 or 1, never anything else.
    groups = [np.array([0.0])] * 24
    groups[9] = np.array([0.0, 1.0])
    sim = simulate_runway(groups, balance=1000, n_sims=2000, horizon_days=5, seed=1)
    assert set(np.unique(sim.daily_spend)) == {0.0, 1.0}
    assert 0.45 < sim.daily_spend.mean() < 0.55


def test_needs_every_hour_of_day():
    with pytest.raises(ValueError, match="no observations"):
        by_hour_of_day(np.array([0, 1, 2]), np.array([0.1, 0.2, 0.3]))
    groups = by_hour_of_day(np.arange(48) % 24, np.arange(48, dtype=float))
    assert groups[3].tolist() == [3.0, 27.0]


def test_break_even():
    # $0.13/day ≈ $3.96/month; with $2.15 hosting, $6.11/month; at $3.10 a sale, ≈ 1.97 sales.
    assert sales_to_break_even(0.13, 3.10) == pytest.approx(0.13 * 365.25 / 12 / 3.10)
    assert sales_to_break_even(0.13, 3.10, 2.15) == pytest.approx((0.13 * 365.25 / 12 + 2.15) / 3.10)
    assert sales_to_break_even(-1, 3) == 0.0
    assert net_of_fees(4, 0.10, 0.50) == pytest.approx(3.10)


def test_entropy():
    assert shannon_entropy(Counter(move=10)) == 0.0
    assert shannon_entropy(Counter(a=1, b=1, c=1, d=1)) == pytest.approx(2.0)
    assert shannon_entropy({}) == 0.0


def test_alternation_runs():
    seq = ["home", "garden", "market", "garden", "market", "garden", "market", "pool", "pool", "home"]
    runs = alternation_runs(seq)
    assert [(r.a, r.b, r.start, r.length) for r in runs] == [("garden", "market", 1, 6)]
    assert alternation_runs(["a", "b", "a"]) == []
    assert [r.length for r in alternation_runs(["a", "b"] * 5)] == [10]
    assert alternation_runs(["a", "a", "a", "a"]) == []


def test_pace_uncertainty_widens_the_bands_but_keeps_the_mean():
    groups = [np.array([0.01])] * 24
    flat = simulate_runway(groups, balance=10, n_sims=4000, horizon_days=400)
    wide = simulate_runway(groups, balance=10, n_sims=4000, horizon_days=400, pace_sd=0.4)
    assert flat.quantiles()[0.05] == flat.quantiles()[0.95]
    assert wide.quantiles()[0.05] < flat.quantiles()[0.5] < wide.quantiles()[0.95]
    assert wide.daily_spend.mean() == pytest.approx(0.24, rel=0.03)
    assert log_pace_sd(np.array([0.07, 0.12])) == pytest.approx(abs(np.log(0.12 / 0.07)) / np.sqrt(2))
    assert log_pace_sd(np.array([0.1])) == 0.0


def test_cache_cost_warm_cold_and_unmarked():
    def always5(i, prev, nxt):
        return (5, True)

    # Three calls a minute apart: one write, then two reads.
    assert cache_prefix_cost([0, 1, 2], always5) == pytest.approx(1.25 + 0.1 + 0.1)
    # A gap longer than the TTL pays a second write.
    assert cache_prefix_cost([0, 10], always5) == pytest.approx(2.5)
    # The 1-hour TTL bridges the gap at a dearer write.
    assert cache_prefix_cost([0, 10], lambda i, p, n: (60, True)) == pytest.approx(2.0 + 0.1)
    # Never marking costs 1x per call.
    assert cache_prefix_cost([0, 1, 2], lambda i, p, n: (5, False)) == pytest.approx(3.0)


def test_reflection_floor_rolls_small_stretches_forward():
    assert reflections_with_floor([10, 7, 13, 8], 0) == 4
    assert reflections_with_floor([10, 7, 13, 8], 12) == 2  # 10+7, 13; the last 8 is still waiting
    assert reflections_with_floor([], 5) == 0


def test_backtest_compares_the_forecast_with_what_followed():
    groups = [np.array([0.0625])] * 24  # exactly $1.50 a day: the forecast has no spread at all
    sim = simulate_runway(groups, balance=10, n_sims=20, horizon_days=30)
    bt = backtest_forecast(sim, 10, np.array([1.5, 2.0, 1.0]))
    assert list(bt.days) == [1, 2, 3]
    assert bt.spend_median == pytest.approx([1.5] * 3)
    assert list(bt.spend_inside) == [True, False, False]  # over, then under, the single value the forecast allows
    assert bt.actual_balance == pytest.approx([8.5, 6.5, 5.5])
    assert bt.balance_median == pytest.approx([8.5, 7.0, 5.5])
    assert list(bt.balance_inside) == [True, False, True]  # the balance came back to the forecast by day 3


def test_backtest_band_is_the_middle_of_the_simulated_futures():
    groups = [np.array([0.0, 0.02])] * 24  # each hour is a coin toss: days spread around $0.24
    sim = simulate_runway(groups, balance=10, n_sims=2000, horizon_days=5, seed=1)
    bt = backtest_forecast(sim, 10, np.array([0.24] * 5), level=0.9)
    assert (bt.spend_lo < bt.spend_median).all() and (bt.spend_median < bt.spend_hi).all()
    assert bt.spend_inside.all() and bt.balance_inside.all()
    narrow = backtest_forecast(sim, 10, np.array([0.24] * 5), level=0.5)
    assert (narrow.spend_hi - narrow.spend_lo < bt.spend_hi - bt.spend_lo).all()


def test_backtest_refuses_more_days_than_the_forecast_covers():
    sim = simulate_runway([np.array([0.01])] * 24, balance=10, n_sims=5, horizon_days=3)
    with pytest.raises(ValueError):
        backtest_forecast(sim, 10, np.zeros(4))


def test_coverage_range_brackets_the_observed_share_and_narrows_with_more_days():
    lo, hi = coverage_range(15, 17)
    assert lo < 15 / 17 < hi <= 1
    lo2, hi2 = coverage_range(150, 170)
    assert hi2 - lo2 < hi - lo
    lo0, hi0 = coverage_range(17, 17)  # all inside is still not certainty
    assert hi0 <= 1 and lo0 < 1


def _spend_db() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for schema in ("raw", "marts", "staging"):
        con.execute(f"create schema {schema}")
    con.execute("create table raw._loads (snapshot_at timestamp)")
    con.execute("insert into raw._loads values ('2026-01-01 05:30')")
    con.execute("create table staging.stg_events (at_local timestamp, event_type varchar)")
    con.execute("create table staging.stg_ledger (at_local timestamp, amount_usd double)")
    con.execute("create table marts.fct_model_calls (at_local timestamp, cost_usd double)")
    # $1 in each of hours 0, 1, 2 and 4 of the day, nothing in hour 3
    for hour in (0, 1, 2, 4):
        con.execute(f"insert into marts.fct_model_calls values ('2026-01-01 0{hour}:10', 1)")
        con.execute(f"insert into staging.stg_ledger values ('2026-01-01 0{hour}:10', -1)")
    con.execute("insert into staging.stg_ledger values ('2025-12-31 12:00', 10)")
    return con


def test_hourly_spend_as_of_a_past_time_sees_only_the_whole_hours_before_it():
    con = _spend_db()
    hod, usd = load_hourly_spend(con)  # to the newest snapshot, 05:30: hours 0 to 4
    assert list(hod) == [0, 1, 2, 3, 4] and list(usd) == [1, 1, 1, 0, 1]
    hod, usd = load_hourly_spend(con, until=datetime(2026, 1, 1, 3, 20))  # hours 0 to 2: the 03:00 hour is unfinished
    assert list(hod) == [0, 1, 2] and list(usd) == [1, 1, 1]
    hod, usd = load_hourly_spend(con, since=datetime(2026, 1, 1, 1, 0), until=datetime(2026, 1, 1, 4, 0))
    assert list(hod) == [1, 2, 3] and list(usd) == [1, 1, 0]


def test_wallet_as_of_a_past_time():
    con = _spend_db()
    assert load_wallet(con) == pytest.approx(6.0)
    assert load_wallet(con, until=datetime(2026, 1, 1, 1, 30)) == pytest.approx(8.0)
    assert load_wallet(con, until=datetime(2025, 12, 31, 0, 0)) == 0.0


def test_bootstrap_mean_diff_range_widens_with_a_small_group():
    rng = np.random.default_rng(3)
    before = rng.normal(10, 2, 200)
    big = rng.normal(11, 2, 200)
    diff, lo, hi = bootstrap_mean_diff(before, big)
    assert diff == pytest.approx(big.mean() - before.mean())
    assert 0 < lo < diff < hi  # a clear rise at this size
    _, lo8, hi8 = bootstrap_mean_diff(before, big[:8])
    assert hi8 - lo8 > hi - lo
    assert bootstrap_mean_diff([1.0, 1.0], [1.0, 1.0]) == (0.0, 0.0, 0.0)
    with pytest.raises(ValueError):
        bootstrap_mean_diff([], [1.0])
