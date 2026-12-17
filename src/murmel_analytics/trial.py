"""The recall penalty trial's analysis, written before day 1 (docs/recall-trial-plan.md).

Murmel's days are randomised between two recall modes, `today` and `penalty`, by auto_ai's `trialCalendar`: half of
the 14 days each, shuffled, and reshuffled while any run of the same mode is longer than 3. So the randomiser's
draw is uniform over the balanced calendars whose longest run is at most 3, and randomisation inference enumerates
every one of them (C(14,7) = 3432 balanced calendars, filtered by the run limit).

Everything here is a pure function of arrays. The mode of each day comes from the `recall_mode` counter, never from
the calendar; `REAL_CALENDAR` is used only to simulate power, before any data exists.

- P1 (mechanism): the daily mean recall overlap is lower on penalty days, by at least 0.10 and with p <= 0.10.
- P2 (behaviour): goal changes per 100 moments are higher on penalty days, with p <= 0.10.
- Guardrails (interim look after day 7, and at the end): cost, making, health.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from itertools import combinations
from typing import TYPE_CHECKING, Literal

import numpy as np

if TYPE_CHECKING:
    import duckdb

Direction = Literal["lower", "higher"]
Verdict = Literal["met", "clearly missed", "unclear"]

TRIAL_START = date(2026, 12, 24)
TRIAL_DAYS = 14
MAX_RUN = 3
ALPHA = 0.10  # one-sided p-value bar, both measures
P1_MIN_DROP = 0.10  # P1 also needs a drop of at least this much
MIN_RECALLS = 20  # a day with fewer is excluded (also in fct_recall_trial_daily)
COST_RATIO_MAX = 1.2  # guardrail: penalty-day spend per day over today-day spend per day
MAKING_RATIO_MIN = 0.7  # guardrail: penalty-day works per day over today-day works per day
INTERIM_AFTER = 7  # the interim look reads guardrails on days 1-7 only
HEALTH_FLAG_DAYS = 2  # guardrail: the health note flagged a stall or drop on this many penalty days
_EPS = 1e-9  # tolerance for comparing floating-point sums at a bar

# From auto_ai scripts/recall-trial-calendar.ts 2026-12-24 14 20261224 (docs/recall-trial-plan.md). Used only to
# simulate power before the trial; a real analysis reads each day's mode from the counters.
REAL_CALENDAR: tuple[str, ...] = (
    "today", "penalty", "penalty", "today", "penalty", "penalty", "today",
    "today", "today", "penalty", "penalty", "penalty", "today", "today",
)  # fmt: skip


def trial_days(start: date = TRIAL_START, days: int = TRIAL_DAYS) -> list[date]:
    return [start + timedelta(days=i) for i in range(days)]


def longest_run(row: np.ndarray) -> int:
    best = run = 1
    for a, b in zip(row[:-1], row[1:], strict=True):
        run = run + 1 if a == b else 1
        best = max(best, run)
    return best


def valid_calendars(days: int = TRIAL_DAYS, max_run: int = MAX_RUN) -> np.ndarray:
    """Every calendar the randomiser could draw: shape (n, days), True = penalty. Exactly days // 2 penalty days and
    no run of the same mode longer than `max_run`. For 14 days and a run limit of 3 that is a filter of the
    C(14,7) = 3432 balanced calendars."""
    if days % 2:
        raise ValueError("the trial has half of its days on each arm, so an even number of days")
    rows = []
    for pen in combinations(range(days), days // 2):
        row = np.zeros(days, dtype=bool)
        row[list(pen)] = True
        if longest_run(row) <= max_run:
            rows.append(row)
    return np.array(rows, dtype=bool).reshape(len(rows), days)


def calendar_array(modes: list[str | None] | tuple[str | None, ...]) -> np.ndarray:
    """Modes as a boolean row, True = penalty (an unknown mode is False; mask it out with `included`)."""
    return np.array([m == "penalty" for m in modes], dtype=bool)


@dataclass(frozen=True)
class RandomisationResult:
    diff: float  # penalty mean minus today mean, on the included days
    p: float  # one-sided, in the direction asked
    p_other: float  # one-sided, the opposite direction
    n_penalty: int  # included days per arm
    n_today: int
    n_calendars: int  # calendars in the reference set that left both arms with an included day


def _diffs(cal: np.ndarray, values: np.ndarray, included: np.ndarray) -> np.ndarray:
    """Penalty minus today mean over the included days, for each calendar (rows of `cal`) and each outcome row
    of `values` (shape (m, days)): result (m, n_calendars), nan where an arm has no included day."""
    c = cal.astype(float)
    w = included.astype(float)
    v = np.where(included, values, 0.0)
    sum_p = v @ c.T  # (m, n_cal)
    n_p = (c @ w)[None, :]
    sum_t = v.sum(axis=1, keepdims=True) - sum_p
    n_t = w.sum() - n_p
    with np.errstate(divide="ignore", invalid="ignore"):
        d = sum_p / n_p - sum_t / n_t
    return np.where((n_p > 0) & (n_t > 0), d, np.nan)


def _p_values(obs: np.ndarray, ref: np.ndarray, direction: Direction) -> tuple[np.ndarray, np.ndarray]:
    """One-sided p in `direction` and in the other, for observed diffs `obs` (m,) against reference diffs (m, n_cal)."""
    ok = ~np.isnan(ref)
    n = ok.sum(axis=1)
    le = (ok & (ref <= obs[:, None] + _EPS)).sum(axis=1) / np.maximum(n, 1)
    ge = (ok & (ref >= obs[:, None] - _EPS)).sum(axis=1) / np.maximum(n, 1)
    lo, hi = (le, ge) if direction == "lower" else (ge, le)
    bad = (n == 0) | np.isnan(obs)
    return np.where(bad, np.nan, lo), np.where(bad, np.nan, hi)


def randomisation_test(
    values_by_day: list[float] | np.ndarray,
    modes_by_day: list[str | None] | tuple[str | None, ...],
    direction: Direction,
    calendars: np.ndarray | None = None,
) -> RandomisationResult:
    """One-sided randomisation test of 'penalty minus today' on a 14-day frame.

    A day is excluded when its value is nan (the plan's exclusions) or its mode is unknown. The reference set is
    every calendar the randomiser could have drawn, enumerated on the FULL frame (the draw did not know which days
    would be lost); the statistic, observed and under each calendar, is computed on the included days only, with
    their outcomes held fixed (the sharp null of no effect on any day). A calendar that would leave an arm with no
    included day has no statistic and is left out of the reference set. p = the share of calendars whose
    statistic is at least as extreme as the observed one in `direction`."""
    values = np.asarray(values_by_day, dtype=float)
    days = len(values)
    if len(modes_by_day) != days:
        raise ValueError("one mode per day")
    cal = valid_calendars(days) if calendars is None else calendars
    included = ~np.isnan(values) & np.array([m in ("today", "penalty") for m in modes_by_day])
    obs_cal = calendar_array(modes_by_day)[None, :]
    obs = _diffs(obs_cal, values[None, :], included)[0]
    ref = _diffs(cal, values[None, :], included)
    p, p_other = _p_values(obs, ref, direction)
    n_p = int((included & obs_cal[0]).sum())
    return RandomisationResult(
        diff=float(obs[0]),
        p=float(p[0]),
        p_other=float(p_other[0]),
        n_penalty=n_p,
        n_today=int(included.sum()) - n_p,
        n_calendars=int((~np.isnan(ref)).sum()),
    )


def verdict(measure: Literal["P1", "P2"], r: RandomisationResult) -> Verdict:
    """The plan's three outcomes.
    P1 (lower is the goal): met = p <= 0.10 and a drop of at least 0.10; clearly missed = higher with p_other <= 0.10.
    P2 (higher is the goal): met = higher with p <= 0.10; clearly missed = lower with p_other <= 0.10.
    Anything else, including too few days to test, is unclear (not a failure)."""
    if np.isnan(r.p) or np.isnan(r.diff):
        return "unclear"
    if measure == "P1":
        if r.p <= ALPHA + _EPS and -r.diff >= P1_MIN_DROP - _EPS:
            return "met"
        if r.diff > 0 and r.p_other <= ALPHA + _EPS:
            return "clearly missed"
    else:
        if r.diff > 0 and r.p <= ALPHA + _EPS:
            return "met"
        if r.diff < 0 and r.p_other <= ALPHA + _EPS:
            return "clearly missed"
    return "unclear"


@dataclass(frozen=True)
class Guardrails:
    cost_ratio: float  # model spend per day, penalty days over today days (nan if not computable)
    making_ratio: float  # works made per day, penalty over today
    health_flags: int  # penalty days on which the health note flagged a stall or a drop
    cost_breach: bool
    making_breach: bool
    health_breach: bool

    @property
    def stop(self) -> bool:
        return self.cost_breach or self.making_breach or self.health_breach


def _arm_mean(x: np.ndarray, penalty: np.ndarray, today: np.ndarray, arm: str) -> float:
    sel = penalty if arm == "penalty" else today
    sel = sel & ~np.isnan(x)
    return float(x[sel].mean()) if sel.any() else float("nan")


def guardrails(
    spend_by_day: list[float] | np.ndarray,
    works_by_day: list[float] | np.ndarray,
    modes_by_day: list[str | None] | tuple[str | None, ...],
    health_flag_by_day: list[bool] | np.ndarray,
) -> Guardrails:
    """Stop the trial if penalty-day spend per day is more than 1.2x today days, works per day under 0.7x, or the
    health note flagged a stall or drop on two or more penalty days. Days of unknown mode count in no arm. Unlike the
    primary measures these use every day with a known mode (the 20-recall rule is about the overlap's reliability)."""
    spend = np.asarray(spend_by_day, dtype=float)
    works = np.asarray(works_by_day, dtype=float)
    pen = np.array([m == "penalty" for m in modes_by_day])
    tod = np.array([m == "today" for m in modes_by_day])

    def ratio(x: np.ndarray) -> float:
        a, b = _arm_mean(x, pen, tod, "penalty"), _arm_mean(x, pen, tod, "today")
        return a / b if b and not np.isnan(a) and not np.isnan(b) else float("nan")

    cost, making = ratio(spend), ratio(works)
    flags = int((np.asarray(health_flag_by_day, dtype=bool) & pen).sum())
    return Guardrails(
        cost_ratio=cost,
        making_ratio=making,
        health_flags=flags,
        cost_breach=bool(cost > COST_RATIO_MAX + _EPS),
        making_breach=bool(making < MAKING_RATIO_MIN - _EPS),
        health_breach=flags >= HEALTH_FLAG_DAYS,
    )


def power(
    sd: float,
    true_effect: float,
    n_sims: int = 2000,
    seed: int = 0,
    *,
    measure: Literal["P1", "P2"] = "P1",
    baseline: float = 0.5,
    modes: tuple[str, ...] = REAL_CALENDAR,
) -> float:
    """The share of simulated trials in which the measure is 'met', on the real calendar.

    Each day is `baseline` plus normal noise of sd `sd` (day-level, independent, no exclusions, no clipping).
    P1: `true_effect` is the DROP on penalty days (0.1 = 0.1 lower); met needs p <= 0.10 and an observed drop >= 0.10.
    P2: `true_effect` is the MULTIPLIER on penalty days (2 = twice the baseline rate); met needs higher with p <= 0.10.
    With true_effect = 0 (P1) or 1 (P2) this is the false-positive rate. The same seed gives the same noise for every
    effect size, so power curves are comparable."""
    rng = np.random.default_rng(seed)
    pen = calendar_array(modes)
    noise = rng.normal(0.0, sd, size=(n_sims, len(modes)))
    shift = -true_effect if measure == "P1" else baseline * (true_effect - 1.0)
    values = baseline + noise + np.where(pen, shift, 0.0)[None, :]
    cal = valid_calendars(len(modes))
    included = np.ones(len(modes), dtype=bool)
    obs = _diffs(pen[None, :], values, included)[:, 0]
    ref = _diffs(cal, values, included)
    direction: Direction = "lower" if measure == "P1" else "higher"
    p, _ = _p_values(obs, ref, direction)
    if measure == "P1":
        met = (p <= ALPHA + _EPS) & (-obs >= P1_MIN_DROP - _EPS)
    else:
        met = (p <= ALPHA + _EPS) & (obs > 0)
    return float(met.mean())


# --- Reading the warehouse -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Frame:
    """One being's trial days, in calendar order: the 14-day frame, with a row for every day, data or not."""

    days: list[date]
    mode: list[str | None]  # from the recall_mode counter; None = unknown or both modes
    reason: list[str | None]  # why a day is excluded: both_modes, under_20_recalls, no_mode, no_data
    cols: dict[str, np.ndarray]

    def values(self, col: str) -> np.ndarray:
        """A measure with excluded days as nan (the plan's two exclusions, and any day without a known mode)."""
        x = self.cols[col].astype(float).copy()
        x[[r is not None for r in self.reason]] = np.nan
        return x


MEASURE_COLS = ("mean_overlap", "goal_changes_per_100", "moves_per_100", "distinct_places", "recalls_compared")


def load_frame(con: duckdb.DuckDBPyConnection, being: str, start: date = TRIAL_START, days: int = TRIAL_DAYS) -> Frame:
    frame_days = trial_days(start, days)
    rows = {
        r[0]: r
        for r in con.execute(
            f"select day, mode, excluded_reason, {', '.join(MEASURE_COLS)} from marts.fct_recall_trial_daily"
            " where being = ? and day between ? and ?",
            [being, frame_days[0], frame_days[-1]],
        ).fetchall()
    }
    mode: list[str | None] = []
    reason: list[str | None] = []
    cols = {c: np.full(days, np.nan) for c in MEASURE_COLS}
    for i, d in enumerate(frame_days):
        r = rows.get(d)
        if r is None:
            mode.append(None)
            reason.append("no_data")
            continue
        mode.append(r[1])
        reason.append(r[2] or (None if r[1] else "no_mode"))
        for c, v in zip(MEASURE_COLS, r[3:], strict=True):
            cols[c][i] = np.nan if v is None else float(v)
    return Frame(frame_days, mode, reason, cols)


def under_modes_of(other: Frame, murmel: Frame) -> Frame:
    """Another being's days split by MURMEL's modes (Ilo was never randomised). A day counts when Murmel's mode is
    known and the other being's own exclusion rules pass; the other being's own recall_mode counter is not used."""
    reason = [
        None if m and r in (None, "no_mode") else (r if r not in (None, "no_mode") else "murmel_mode_unknown")
        for m, r in zip(murmel.mode, other.reason, strict=True)
    ]
    return Frame(other.days, murmel.mode, reason, other.cols)


def load_murmel_costs(con: duckdb.DuckDBPyConnection, frame_days: list[date]) -> tuple[np.ndarray, np.ndarray]:
    """Murmel's model spend and works made per frame day (nan for a day the warehouse does not cover yet)."""
    got = {r[0]: r for r in con.execute("select day, spent_usd, works_made from marts.fct_daily").fetchall()}
    snap = con.execute("select max(snapshot_at) from raw._loads").fetchone()
    complete_to = snap[0].date() - timedelta(days=1) if snap and snap[0] else date.min
    spend = np.array([float(got[d][1]) if d in got and d <= complete_to else np.nan for d in frame_days])
    works = np.array([float(got[d][2]) if d in got and d <= complete_to else np.nan for d in frame_days])
    return spend, works


def health_flags(con: duckdb.DuckDBPyConnection, frame_days: list[date], n: int = 5000) -> np.ndarray:
    """Whether the health note would have flagged a stall or a drop (health.detect_drops) on each frame day, replayed
    on the data through that day. Days the warehouse does not reach are False."""
    from .health import SIGNALS, detect_drops

    daily = con.execute(
        """
        select d.day, d.actions, d.works_made, d.model_calls, coalesce(f.posts_sent, 0) as posts_sent
        from marts.fct_daily as d left join marts.fct_funnel_daily as f using (day) order by d.day
        """
    ).fetchnumpy()
    days = np.asarray(daily["day"]).astype("datetime64[D]")
    out = np.zeros(len(frame_days), dtype=bool)
    for i, d in enumerate(frame_days):
        k = int((days <= np.datetime64(d)).sum())
        if k and days[k - 1] == np.datetime64(d):
            out[i] = bool(detect_drops(days[:k], {key: np.asarray(daily[key])[:k] for key, _ in SIGNALS}, n=n))
    return out


@dataclass(frozen=True)
class RunIn:
    """The 17-23 Dec run-in (all `today`): how far a day's measure wanders from the week's mean."""

    n_days: int
    overlap_mean: float
    overlap_sd: float
    goals_mean: float  # goal changes per 100 recalls
    goals_sd: float


RUN_IN_FROM = date(2026, 12, 17)
RUN_IN_TO = date(2026, 12, 23)


def run_in_stats(con: duckdb.DuckDBPyConnection, being: str = "murmel") -> RunIn | None:
    rows = con.execute(
        "select mean_overlap, goal_changes_per_100 from marts.fct_recall_trial_daily"
        " where being = ? and day between ? and ? and excluded_reason is null and mean_overlap is not null",
        [being, RUN_IN_FROM, RUN_IN_TO],
    ).fetchall()
    if len(rows) < 2:
        return None
    o = np.array([float(r[0]) for r in rows])
    g = np.array([float(r[1]) for r in rows])
    return RunIn(len(rows), float(o.mean()), float(o.std(ddof=1)), float(g.mean()), float(g.std(ddof=1)))


# --- Reports ---------------------------------------------------------------------------------------------------

P1_DROPS = (0.1, 0.2, 0.3)
P1_SDS = (0.03, 0.05, 0.08, 0.12, 0.15)
P2_FACTORS = (1.5, 2.0)
P2_BASELINES = (2.0, 4.0, 8.0)  # goal changes per 100 moments
P2_SDS = (1.0, 2.0, 4.0, 6.0)


def power_text(run_in: RunIn | None = None, n_sims: int = 4000, seed: int = 0) -> str:
    """The plan's power note, printed: how often each bar is met on the real calendar, by simulation."""
    lines = [
        f"Power on the real calendar ({len(valid_calendars())} valid calendars, {n_sims} simulated trials per cell, seed {seed}).",
        "Each day is the baseline plus independent normal noise of the given sd; no days are excluded.",
        "",
        "P1 met (overlap down by at least 0.10, one-sided p <= 0.10), by sd of the daily mean overlap and true drop on penalty days:",
        f"  {'sd':>8}  " + "  ".join(f"{d:>7.1f}" for d in (0.0, *P1_DROPS)) + "   (0.0 = no effect: the false-positive rate)",
    ]
    p1_sds = [(f"{sd:g}", sd) for sd in P1_SDS]
    if run_in:
        p1_sds.insert(0, (f"{run_in.overlap_sd:.3f}*", run_in.overlap_sd))
    for label, sd in p1_sds:
        lines.append(f"  {label:>8}  " + "  ".join(f"{power(sd, d, n_sims, seed):>7.0%}" for d in (0.0, *P1_DROPS)))
    lines += [
        "",
        "P2 met (goal changes per 100 moments higher, one-sided p <= 0.10), by baseline rate, sd and true multiplier on penalty days:",
        f"  {'baseline':>8}  {'sd':>6}  " + "  ".join(f"{f:>6.1f}x" for f in (1.0, *P2_FACTORS)) + "   (1.0x = no effect)",
    ]
    cells = [(b, sd, "") for b in P2_BASELINES for sd in P2_SDS]
    if run_in:
        cells.insert(0, (run_in.goals_mean, run_in.goals_sd, "*"))
    worst = None
    for b, sd, star in cells:
        ps = [power(sd, f, n_sims, seed, measure="P2", baseline=b) for f in (1.0, *P2_FACTORS)]
        if star:
            worst = ps[-1]
        lines.append(f"  {b:>7.1f}{star or ' '}  {sd:>5.1f}{star or ' '}  " + "  ".join(f"{p:>7.0%}" for p in ps))
    if run_in:
        lines += [
            "",
            f"* observed in the run-in, 17-23 Dec ({run_in.n_days} usable days): overlap sd {run_in.overlap_sd:.3f}, "
            f"goal changes {run_in.goals_mean:.1f} per 100 with sd {run_in.goals_sd:.1f}.",
        ]
        if worst is not None and worst < 0.5:
            lines.append("P2's power at 2x is under 50% at the observed sd: by the plan, this is a P1 trial, with P2 descriptive.")
    else:
        lines += ["", "No run-in rows: sds above are a grid, not observed. Use --from-run-in once 17-23 Dec are in the warehouse."]
    return "\n".join(lines)


def _arm_text(f: Frame, col: str) -> str:
    x = f.values(col)
    pen = np.array([m == "penalty" for m in f.mode])
    tod = np.array([m == "today" for m in f.mode])
    a, b = x[pen & ~np.isnan(x)], x[tod & ~np.isnan(x)]
    if not a.size or not b.size:
        return "not enough days"
    return f"penalty {a.mean():.3g} (n={a.size}), today {b.mean():.3g} (n={b.size}), difference {a.mean() - b.mean():+.3g}"


def verdict_text(con: duckdb.DuckDBPyConnection, ilo: str = "neighbour", interim: bool = False) -> str:
    me = load_frame(con, "murmel")
    spend, works = load_murmel_costs(con, me.days)
    modes = [m if not interim or i < INTERIM_AFTER else None for i, m in enumerate(me.mode)]  # the interim look sees days 1-7
    g = guardrails(spend, works, modes, health_flags(con, me.days))
    lines = [
        f"Recall trial, {me.days[0]} to {me.days[-1]} (docs/recall-trial-plan.md). Murmel is randomised; the mode of each day is read from the recall_mode counter."
    ]
    lines.append("")
    lines.append("Days:")
    for d, m, r in zip(me.days, me.mode, me.reason, strict=True):
        lines.append(f"  {d}  {m or '-':<8}  " + (f"excluded: {r}" if r else "included"))
    lines.append("")

    def fmt(x: float) -> str:
        return "n/a" if np.isnan(x) else f"{x:.2f}x"

    lines.append("Guardrails (stop and set everything back to today if breached):")
    lines.append(
        f"  cost: penalty days spend {fmt(g.cost_ratio)} of today days (stop above {COST_RATIO_MAX}x): {'BREACH' if g.cost_breach else 'ok'}"
    )
    lines.append(
        f"  making: penalty days make {fmt(g.making_ratio)} of today days (stop below {MAKING_RATIO_MIN}x): {'BREACH' if g.making_breach else 'ok'}"
    )
    lines.append(
        f"  health: flagged on {g.health_flags} penalty day(s) (stop at {HEALTH_FLAG_DAYS}): {'BREACH' if g.health_breach else 'ok'}"
    )
    lines.append(f"  => {'STOP: set everything back to today' if g.stop else 'no guardrail breached'}")
    if interim:
        lines.append("")
        lines.append("Interim look: guardrails only; the primary measures are not read until after day 14.")
        return "\n".join(lines)
    lines.append("")
    primary: list[tuple[Literal["P1", "P2"], str, Direction, str]] = [
        ("P1", "mean_overlap", "lower", "recall overlap (mean Jaccard)"),
        ("P2", "goal_changes_per_100", "higher", "goal changes per 100 moments"),
    ]
    for name, col, direction, what in primary:
        res = randomisation_test(me.values(col), me.mode, direction)
        lines.append(
            f"{name} {what}: {_arm_text(me, col)}; one-sided p ({direction}) = {res.p:.3f} over {res.n_calendars} calendars"
            f" -> {verdict(name, res).upper()}"
        )
    lines.append("")
    lines.append("Secondary, Murmel (descriptive, no bar):")
    for col in ("distinct_places", "moves_per_100"):
        lines.append(f"  {col}: {_arm_text(me, col)}")
    il = load_frame(con, ilo)
    lines.append("")
    lines.append(f"Ilo ({ilo}), the untreated comparison, split by MURMEL's modes; descriptive, never pooled with Murmel:")
    il = under_modes_of(il, me)
    for col in ("mean_overlap", "goal_changes_per_100", "distinct_places", "moves_per_100"):
        lines.append(f"  {col}: {_arm_text(il, col)}")
    lines.append("  If Ilo moves the same way on Murmel's penalty days, the calendar, not the penalty, is the likelier cause.")
    return "\n".join(lines)
