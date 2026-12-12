"""The launch post's analysis, fixed before the post goes out (see docs/launch-plan.md).

The launch post (auto_ai #76) happens once, so the measures, windows and bars are set here in advance and
the same code runs afterwards. Day 0 is the Pacific day of the first launch post.

The model compares daily visits after the launch with a counterfactual built from the baseline: the
days before it, after the keeper's own visits stopped being counted (auto_ai #88). Daily visits are small,
noisy counts, so the model is a quasi-Poisson one. Day-to-day noise beyond Poisson (dispersion phi =
variance / mean, at least 1) widens both the counterfactual and the rate posteriors, rather than being
ignored.
- Reach: extra visits in days 0-6 = observed minus a simulated no-launch total.
- Lasting: the visit rate in days 14-27 divided by the baseline rate, as a posterior.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

import duckdb
import numpy as np

from .rates import Stage, funnel, per_unit


@dataclass(frozen=True)
class LaunchPlan:
    """The pre-registered constants. Change them only before day 0, with a dated commit that says why."""

    baseline_from: date = date(2026, 11, 25)  # first full day with the keeper's visits excluded
    # Days left out of the baseline, each with a dated reason (docs/launch-plan.md, "Pre-launch note, 2026-12-11").
    # 2026-11-29: 50 visits, the keeper's headless screenshot runs, which didn't carry the keeper flag.
    baseline_excluded: tuple[date, ...] = (date(2026, 11, 29),)
    min_baseline_days: int = 7  # fewer than this and the result is labelled "thin baseline"
    spike: tuple[int, int] = (0, 6)  # days after day 0, inclusive
    lasting: tuple[int, int] = (14, 27)
    reach_extra_visits: int = 100  # bar: at least this many visits above the counterfactual in the spike window
    lasting_ratio: float = 2.0  # bar: lasting-window visit rate at least this multiple of the baseline
    certainty: float = 0.9  # a bar is met when its posterior probability is at least this
    followers_lag: int = 7  # followers gained from day -1 to day +7


PLAN = LaunchPlan()


def load_daily(con: duckdb.DuckDBPyConnection) -> dict[str, np.ndarray]:
    """fct_funnel_daily for complete days, with each day's model spend, as numpy columns."""
    rel = con.execute(
        """
        select f.* exclude (followers, keeper_excluded, is_complete), coalesce(f.followers, 0) as followers, coalesce(d.spent_usd, 0) as spent_usd
        from marts.fct_funnel_daily as f left join marts.fct_daily as d using (day)
        where f.is_complete
        order by f.day
        """
    )
    cols = {k: np.asarray(v) for k, v in rel.fetchnumpy().items()}
    cols["day"] = cols["day"].astype("datetime64[D]")
    return cols


def dispersion(counts: np.ndarray) -> float:
    """phi = variance / mean of daily counts, at least 1 (Poisson). 1 when there are too few days to say."""
    c = np.asarray(counts, dtype=float)
    if c.size < 2 or c.mean() <= 0:
        return 1.0
    return float(max(1.0, c.var(ddof=1) / c.mean()))


def rate_posterior_draws(counts: np.ndarray, n: int, rng: np.random.Generator, phi: float | None = None) -> np.ndarray:
    """Draws of the mean daily rate. Quasi-Poisson: the counts are worth sum/phi events over days/phi."""
    c = np.asarray(counts, dtype=float)
    phi = dispersion(c) if phi is None else phi
    r = per_unit(c.sum() / phi, c.size / phi)
    return rng.gamma(r.shape, r.scale, size=n)


def counterfactual_totals(baseline: np.ndarray, days: int, n: int = 100_000, seed: int = 0) -> np.ndarray:
    """Simulated visit totals over `days` had there been no launch: a rate drawn from the baseline posterior,
    then that many days of negative-binomial counts with the baseline's dispersion."""
    rng = np.random.default_rng(seed)
    phi = dispersion(baseline)
    mu = rate_posterior_draws(baseline, n, rng, phi)
    if phi <= 1.0:
        return rng.poisson(mu * days).astype(float)
    # The sum of `days` NB(r, p) days with mean mu and variance phi*mu is NB(days*r, p), r = mu/(phi-1), p = 1/phi.
    return rng.negative_binomial(days * mu / (phi - 1), 1 / phi).astype(float)


@dataclass
class LaunchReport:
    launch_day: date
    last_complete_day: date
    baseline_days: int
    baseline_mean: float
    baseline_phi: float
    thin_baseline: bool
    # reach (None until the spike window is complete)
    spike_visits: int | None = None
    extra_visits_median: float | None = None
    extra_visits_lo: float | None = None  # 5th percentile
    p_reach: float | None = None
    # lasting (None until the lasting window is complete)
    lasting_mean: float | None = None
    ratio_median: float | None = None
    ratio_lo: float | None = None
    ratio_hi: float | None = None
    p_lasting: float | None = None
    # secondary, reported without a bar
    launch_arrivals: int | None = None
    followers_gained: int | None = None
    sales_28d: int | None = None
    baseline_funnel: list[Stage] = field(default_factory=list)
    launch_funnel: list[Stage] = field(default_factory=list)
    spend_per_day_baseline: float | None = None
    spend_per_day_spike: float | None = None
    posts_per_day_baseline: float | None = None  # Murmel's own posts, which bring visits of their own
    posts_per_day_spike: float | None = None
    verdict: str = "too early"


def _window(days: np.ndarray, start: date, end: date) -> np.ndarray:
    return (days >= np.datetime64(start)) & (days <= np.datetime64(end))


def excluded(days: np.ndarray, plan: LaunchPlan = PLAN) -> np.ndarray:
    """The days `plan` leaves out of the baseline."""
    return np.isin(days.astype("datetime64[D]"), np.array(plan.baseline_excluded, dtype="datetime64[D]"))


def _totals(rows: dict[str, np.ndarray], mask: np.ndarray) -> dict[str, float]:
    return {k: float(np.asarray(v)[mask].sum()) for k, v in rows.items() if k != "day" and np.issubdtype(np.asarray(v).dtype, np.number)}


def launch_report(rows: dict[str, np.ndarray], launch_day: date, plan: LaunchPlan = PLAN, n: int = 100_000, seed: int = 0) -> LaunchReport:
    """Every pre-registered measure for a launch on `launch_day`.

    `rows` is fct_funnel_daily as columns (complete days only), plus optional `spent_usd` from fct_daily.
    Windows that haven't finished yet are left as None."""
    days = np.asarray(rows["day"], dtype="datetime64[D]")
    visits = np.asarray(rows["visits"], dtype=float)
    last = days.max().astype(date)
    d0 = launch_day

    base_mask = _window(days, plan.baseline_from, d0 - timedelta(days=1)) & ~excluded(days, plan)
    baseline = visits[base_mask]
    if baseline.size == 0:
        raise ValueError(f"no complete baseline days between {plan.baseline_from} and {d0 - timedelta(days=1)}")
    rep = LaunchReport(
        launch_day=d0,
        last_complete_day=last,
        baseline_days=int(baseline.size),
        baseline_mean=float(baseline.mean()),
        baseline_phi=dispersion(baseline),
        thin_baseline=baseline.size < plan.min_baseline_days,
    )
    rep.baseline_funnel = funnel(_totals(rows, base_mask))
    if "spent_usd" in rows:
        rep.spend_per_day_baseline = float(np.asarray(rows["spent_usd"], dtype=float)[base_mask].mean())
    if "posts_sent" in rows:
        rep.posts_per_day_baseline = float(np.asarray(rows["posts_sent"], dtype=float)[base_mask].mean())

    s0, s1 = d0 + timedelta(days=plan.spike[0]), d0 + timedelta(days=plan.spike[1])
    if last >= s1:
        m = _window(days, s0, s1)
        observed = visits[m].sum()
        cf = counterfactual_totals(baseline, int(m.sum()), n=n, seed=seed)
        extra = observed - cf
        rep.spike_visits = int(observed)
        rep.extra_visits_median = float(np.median(extra))
        rep.extra_visits_lo = float(np.quantile(extra, 0.05))
        rep.p_reach = float(np.mean(extra >= plan.reach_extra_visits))
        if "arrivals_from_launch" in rows:
            rep.launch_arrivals = int(np.asarray(rows["arrivals_from_launch"])[m].sum())
        if "posts_sent" in rows:
            rep.posts_per_day_spike = float(np.asarray(rows["posts_sent"], dtype=float)[m].mean())
        if "spent_usd" in rows:
            rep.spend_per_day_spike = float(np.asarray(rows["spent_usd"], dtype=float)[m].mean())

    f_before, f_after = d0 - timedelta(days=1), d0 + timedelta(days=plan.followers_lag)
    if last >= f_after and "followers" in rows:
        fol = np.asarray(rows["followers"], dtype=float)
        before, after = fol[days == np.datetime64(f_before)], fol[days == np.datetime64(f_after)]
        if before.size and after.size and not (np.isnan(before[0]) or np.isnan(after[0])):
            rep.followers_gained = int(after[0] - before[0])

    l0, l1 = d0 + timedelta(days=plan.lasting[0]), d0 + timedelta(days=plan.lasting[1])
    if last >= l1:
        m = _window(days, l0, l1)
        rng = np.random.default_rng(seed + 1)
        post = rate_posterior_draws(visits[m], n, rng)
        pre = rate_posterior_draws(baseline, n, rng)
        ratio = post / pre
        rep.lasting_mean = float(visits[m].mean())
        rep.ratio_median = float(np.median(ratio))
        rep.ratio_lo, rep.ratio_hi = (float(x) for x in np.quantile(ratio, [0.05, 0.95]))
        rep.p_lasting = float(np.mean(ratio >= plan.lasting_ratio))
        whole = _window(days, d0, l1)
        rep.launch_funnel = funnel(_totals(rows, whole))
        if "sales" in rows:
            rep.sales_28d = int(np.asarray(rows["sales"])[whole].sum())

    rep.verdict = verdict(rep, plan)
    return rep


def verdict(rep: LaunchReport, plan: LaunchPlan = PLAN) -> str:
    """The pre-registered reading of the report. Each bar can be met (P >= certainty), clearly missed
    (P <= 1 - certainty) or unclear in between. Few visits make "unclear" likely; it is never read as failure.

    'it lasted' | 'a spike that faded' | 'reached people; too few visits to tell whether it lasted' |
    "didn't land" | "didn't land; too few visits to tell whether anything lasted" | ... 'too early' (+ ', thin baseline')."""
    reach = rep.p_reach is not None and rep.p_reach >= plan.certainty
    if rep.p_lasting is None:
        v = "too early" if rep.p_reach is None else ("reached people; too early to say if it lasts" if reach else "didn't land (so far)")
    elif rep.p_lasting >= plan.certainty:
        v = "it lasted"
    elif rep.p_lasting <= 1 - plan.certainty:
        v = "a spike that faded" if reach else "didn't land"
    else:
        v = (
            "reached people; too few visits to tell whether it lasted"
            if reach
            else "didn't land; too few visits to tell whether anything lasted"
        )
    return v + (", thin baseline" if rep.thin_baseline else "")


def lasting_power(
    baseline_mean: float,
    baseline_days: int,
    phi: float,
    true_ratio: float,
    plan: LaunchPlan = PLAN,
    n_sims: int = 400,
    n_draws: int = 4000,
    seed: int = 0,
) -> float:
    """How often the lasting bar would be met if the launch truly multiplied daily visits by `true_ratio`.
    Simulates a baseline and a lasting window from negative-binomial days, then runs the same posterior test."""
    rng = np.random.default_rng(seed)
    days = plan.lasting[1] - plan.lasting[0] + 1

    def nb(mean: float, size: int) -> np.ndarray:
        if phi <= 1.0:
            return rng.poisson(mean, size).astype(float)
        return rng.negative_binomial(mean / (phi - 1), 1 / phi, size).astype(float)

    hits = 0
    for _ in range(n_sims):
        pre, post = nb(baseline_mean, baseline_days), nb(baseline_mean * true_ratio, days)
        ratio = rate_posterior_draws(post, n_draws, rng) / rate_posterior_draws(pre, n_draws, rng)
        hits += np.mean(ratio >= plan.lasting_ratio) >= plan.certainty
    return hits / n_sims


def report_text(rep: LaunchReport, plan: LaunchPlan = PLAN) -> str:
    def win(a: int, b: int) -> str:
        return f"{rep.launch_day + timedelta(days=a)}..{rep.launch_day + timedelta(days=b)}"

    out = [
        f"Launch day {rep.launch_day}; data through {rep.last_complete_day}.",
        f"Baseline: {rep.baseline_days} days from {plan.baseline_from}"
        f"{' (left out: ' + ', '.join(map(str, plan.baseline_excluded)) + ')' if plan.baseline_excluded else ''},"
        f" {rep.baseline_mean:.2f} visits/day, dispersion {rep.baseline_phi:.2f}" + (" (thin)" if rep.thin_baseline else ""),
    ]
    if rep.p_reach is None:
        out.append(f"Reach ({win(*plan.spike)}): window not complete yet.")
    else:
        out.append(
            f"Reach ({win(*plan.spike)}): {rep.spike_visits} visits, about {rep.extra_visits_median:.0f} above no-launch"
            f" (5th pct {rep.extra_visits_lo:.0f}); P(≥{plan.reach_extra_visits} extra) = {rep.p_reach:.2f}."
            + (f" Tagged launch arrivals: {rep.launch_arrivals}." if rep.launch_arrivals is not None else "")
        )
    if rep.p_lasting is None:
        out.append(f"Lasting ({win(*plan.lasting)}): window not complete yet.")
    else:
        out.append(
            f"Lasting ({win(*plan.lasting)}): {rep.lasting_mean:.2f} visits/day, {rep.ratio_median:.1f}x baseline"
            f" (90% {rep.ratio_lo:.1f}–{rep.ratio_hi:.1f}); P(≥{plan.lasting_ratio:g}x) = {rep.p_lasting:.2f}."
            + (f" Sales in 28 days: {rep.sales_28d}." if rep.sales_28d is not None else "")
        )
    if rep.posts_per_day_spike is not None and rep.posts_per_day_baseline is not None:
        out.append(
            f"Murmel's own posts: {rep.posts_per_day_spike:.1f}/day in the spike window vs {rep.posts_per_day_baseline:.1f}/day before."
        )
    if rep.followers_gained is not None:
        out.append(f"Followers gained day -1 to +{plan.followers_lag}: {rep.followers_gained}.")
    if rep.spend_per_day_spike is not None and rep.spend_per_day_baseline is not None:
        out.append(
            f"Guardrail, model spend: ${rep.spend_per_day_spike:.3f}/day in the spike window vs ${rep.spend_per_day_baseline:.3f}/day before."
        )
    out.append(f"Verdict: {rep.verdict}.")
    return "\n".join(out)
