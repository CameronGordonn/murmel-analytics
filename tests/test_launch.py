from datetime import date, timedelta

import numpy as np
import pytest

from murmel_analytics.launch import PLAN, LaunchPlan, counterfactual_totals, dispersion, lasting_power, launch_report, report_text

D0 = date(2026, 12, 10)
# The mechanics tests below use made-up days from the plan's start; without the real plan's excluded days (Nov 29).
PLAN0 = LaunchPlan(baseline_excluded=())


def frame(baseline: list[int], after: list[int], start: date = PLAN.baseline_from, **extra) -> dict[str, np.ndarray]:
    d = np.datetime64(start, "D")
    days = np.arange(d, d + np.timedelta64(len(baseline) + len(after), "D"), np.timedelta64(1, "D"))
    visits = np.array(baseline + after, dtype=float)
    cols = {"day": days, "visits": visits, "sales": np.zeros(len(days)), "arrivals_from_launch": np.zeros(len(days))}
    cols.update(extra)
    return cols


def test_dispersion():
    assert dispersion(np.array([2, 2, 2, 2])) == 1.0  # never below Poisson
    assert dispersion(np.array([0, 0, 10, 0])) == pytest.approx(np.var([0, 0, 10, 0], ddof=1) / 2.5)
    assert dispersion(np.array([3])) == 1.0


def test_counterfactual_is_centred_on_the_baseline_and_wider_when_noisy():
    calm = counterfactual_totals(np.full(14, 2.0), 7)
    noisy = counterfactual_totals(np.array([0, 0, 0, 12, 0, 0, 2] * 2, dtype=float), 7)
    assert np.mean(calm) == pytest.approx(7 * (28 + 1) / 14, rel=0.02)
    assert np.std(noisy) > 1.5 * np.std(calm)


def test_too_early_before_windows_finish():
    rep = launch_report(frame([1] * 15, [40, 20, 10]), D0)
    assert rep.p_reach is None and rep.p_lasting is None
    assert rep.verdict == "too early"
    assert "not complete" in report_text(rep)


def test_a_launch_that_lasted():
    base = [1, 0, 2, 1, 1, 0, 2, 1, 1, 0, 2, 1, 1, 2, 1]
    after = [80, 40, 20, 15, 10, 8, 6] + [5] * 7 + [4, 6, 5, 4, 5, 6, 4, 5, 4, 6, 5, 4, 5, 6]
    rep = launch_report(frame(base, after), D0, PLAN0)
    assert rep.baseline_days == 15 and not rep.thin_baseline
    assert rep.spike_visits == 179
    assert rep.p_reach > 0.99
    assert rep.p_lasting > 0.9
    assert rep.verdict == "it lasted"


def test_a_spike_that_faded():
    base = [1, 0, 2, 1, 1, 0, 2, 1, 1, 0, 2, 1, 1, 2, 1]
    after = [120, 30, 10, 5, 3, 2, 2] + [1] * 21
    rep = launch_report(frame(base, after), D0)
    assert rep.p_reach > 0.99 and rep.p_lasting < 0.1
    assert rep.verdict == "a spike that faded"


def test_no_launch_effect_is_not_called_a_success():
    rng = np.random.default_rng(3)
    base, after = rng.poisson(1.0, 15).tolist(), rng.poisson(1.0, 28).tolist()
    rep = launch_report(frame(base, after), D0)
    assert rep.p_reach < 0.01 and rep.p_lasting < 0.1
    assert rep.verdict == "didn't land"


def test_a_modest_lasting_lift_on_few_visits_is_unclear_not_a_failure():
    base = [1, 0, 2, 1, 1, 0, 2, 1, 1, 0, 2, 1, 1, 2, 1]
    after = [150, 40, 20, 10, 6, 4, 3] + [2] * 7 + [2, 3, 2, 2, 3, 2, 2, 3, 2, 2, 3, 2, 2, 3]  # ~2.3x baseline
    rep = launch_report(frame(base, after), D0)
    assert 0.1 < rep.p_lasting < 0.9
    assert rep.verdict == "reached people; too few visits to tell whether it lasted"


def test_baseline_is_only_days_before_the_launch_from_the_plan_start():
    rows = frame([50, 50] + [1] * 8, [0] * 28, start=PLAN.baseline_from - timedelta(days=2))
    rep = launch_report(rows, PLAN.baseline_from + timedelta(days=8), PLAN0)
    assert rep.baseline_days == 8 and rep.baseline_mean == 1.0  # the two keeper-inflated days are left out


def test_excluded_days_are_left_out_of_the_baseline():
    # Pre-launch note, 2026-12-11: Nov 29's 50 visits were the keeper's own screenshot runs.
    start = date(2026, 11, 25)
    rows = frame([1, 0, 0, 0, 50, 0, 0, 1, 0, 0], [0] * 28, start=start)
    rep = launch_report(rows, start + timedelta(days=10))
    assert date(2026, 11, 29) in PLAN.baseline_excluded
    assert rep.baseline_days == 9 and rep.baseline_mean == pytest.approx(2 / 9)
    kept = launch_report(rows, start + timedelta(days=10), LaunchPlan(baseline_excluded=()))
    assert kept.baseline_days == 10 and kept.baseline_mean == 5.2


def test_thin_baseline_is_labelled():
    rep = launch_report(frame([1, 2, 1], [1] * 28), PLAN.baseline_from + timedelta(days=3))
    assert rep.thin_baseline and rep.verdict.endswith("thin baseline")


def test_followers_and_spend_guardrail():
    n = 15 + 28
    rows = frame(
        [1] * 15,
        [30] * 7 + [3] * 21,
        followers=np.arange(n, dtype=float),
        spent_usd=np.r_[np.full(15, 0.2), np.full(28, 0.5)],
        posts_sent=np.r_[np.full(15, 3.0), np.zeros(28)],
    )
    rep = launch_report(rows, D0)
    assert rep.posts_per_day_baseline == 3 and rep.posts_per_day_spike == 0
    assert "own posts: 0.0/day" in report_text(rep)
    assert rep.followers_gained == PLAN.followers_lag + 1
    assert rep.spend_per_day_baseline == pytest.approx(0.2) and rep.spend_per_day_spike == pytest.approx(0.5)


def test_power_rises_with_the_true_effect():
    weak = lasting_power(1.0, 10, 1.5, true_ratio=1.0, n_sims=100, n_draws=2000)
    strong = lasting_power(1.0, 10, 1.5, true_ratio=6.0, n_sims=100, n_draws=2000)
    assert weak < 0.1 < 0.8 < strong


def test_plan_is_frozen():
    with pytest.raises(AttributeError):
        PLAN.reach_extra_visits = 1  # type: ignore[misc]
    assert LaunchPlan().spike == (0, 6)
