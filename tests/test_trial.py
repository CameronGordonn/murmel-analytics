"""The recall trial's analysis (docs/recall-trial-plan.md): calendars, randomisation inference, the bars, the
guardrails, power, and the mart that feeds them."""

import importlib.util
import sqlite3
from itertools import combinations
from math import comb
from pathlib import Path

import duckdb
import numpy as np
import pytest

from murmel_analytics import main, transform
from murmel_analytics.extract import extract
from murmel_analytics.trial import (
    REAL_CALENDAR,
    RandomisationResult,
    calendar_array,
    guardrails,
    longest_run,
    power,
    randomisation_test,
    valid_calendars,
    verdict,
)
from test_extract import make_snapshot

PEN, TOD = "penalty", "today"


# --- calendars ---------------------------------------------------------------------------------------------------


def test_valid_calendars_are_the_balanced_ones_with_runs_of_at_most_three():
    cal = valid_calendars()
    assert cal.shape[1] == 14
    assert (cal.sum(axis=1) == 7).all()
    assert max(longest_run(r) for r in cal) <= 3
    assert len({r.tobytes() for r in cal}) == len(cal)
    # the filter takes it down from C(14,7); with no run limit nothing is dropped
    assert len(valid_calendars(14, max_run=14)) == comb(14, 7) == 3432
    assert 0 < len(cal) < 3432
    assert len(cal) == 1972


def test_valid_calendars_agree_with_a_plain_count():
    n = sum(
        1
        for pen in combinations(range(14), 7)
        if max(
            len(run) for run in "".join("P" if i in pen else "T" for i in range(14)).replace("PT", "P,T").replace("TP", "T,P").split(",")
        )
        <= 3
    )
    assert len(valid_calendars()) == n


def test_the_real_calendar_is_one_of_them_and_matches_the_plan():
    real = calendar_array(REAL_CALENDAR)
    cal = valid_calendars()
    assert (cal == real).all(axis=1).sum() == 1
    assert real.sum() == 7 and longest_run(real) == 3
    # penalty 12-25, 12-26, 12-28, 12-29, 01-02, 01-03, 01-04 from 12-24
    assert np.flatnonzero(real).tolist() == [1, 2, 4, 5, 9, 10, 11]


def test_the_calendar_set_is_symmetric_under_swapping_the_arms():
    cal = {r.tobytes() for r in valid_calendars()}
    assert all((~np.frombuffer(b, dtype=bool)).tobytes() in cal for b in cal)


# --- randomisation inference -------------------------------------------------------------------------------------


def test_p_value_is_exact_on_a_toy_case():
    # 4 days, 2 per arm: all 6 balanced calendars are valid (runs of at most 2). Values 1..4.
    # Penalty-minus-today difference by calendar: PPTT -2, PTPT -1, PTTP 0, TPPT 0, TPTP +1, TTPP +2.
    r = randomisation_test([1, 2, 3, 4], [PEN, PEN, TOD, TOD], "lower")
    assert r.diff == pytest.approx(-2)
    assert r.n_calendars == 6
    assert r.p == pytest.approx(1 / 6)  # only PPTT is as low
    assert r.p_other == pytest.approx(1.0)  # every calendar is at least as high as -2
    r = randomisation_test([1, 2, 3, 4], [TOD, PEN, PEN, TOD], "higher")  # observed 0: PTTP, TPPT tie it
    assert r.diff == pytest.approx(0)
    assert r.p == pytest.approx(4 / 6)  # 0, 0, +1, +2
    assert r.p_other == pytest.approx(4 / 6)  # -2, -1, 0, 0


def test_ties_give_p_of_one():
    r = randomisation_test([5.0] * 14, list(REAL_CALENDAR), "lower")
    assert r.p == 1.0 and r.p_other == 1.0 and r.diff == 0


def brute_force(values, modes, direction):
    """The same test written the slow way: enumerate on the full frame, compute each statistic on included days."""
    n = len(values)
    inc = [i for i in range(n) if not np.isnan(values[i]) and modes[i] in (PEN, TOD)]
    stat = lambda pen: np.mean([values[i] for i in inc if i in pen]) - np.mean([values[i] for i in inc if i not in pen])  # noqa: E731
    obs = stat({i for i in inc if modes[i] == PEN})
    count = total = 0
    for pen in combinations(range(n), n // 2):
        if (
            max(len(r) for r in "".join("P" if i in pen else "T" for i in range(n)).replace("PT", "P,T").replace("TP", "T,P").split(","))
            > 3
        ):
            continue
        if not any(i in pen for i in inc) or all(i in pen for i in inc):
            continue
        s = stat(set(pen) & set(inc))
        total += 1
        count += s <= obs + 1e-9 if direction == "lower" else s >= obs - 1e-9
    return obs, count / total, total


@pytest.mark.parametrize("direction", ["lower", "higher"])
def test_matches_a_brute_force_enumeration_with_excluded_days(direction):
    rng = np.random.default_rng(3)
    values = rng.normal(0.5, 0.1, 14)
    modes = list(REAL_CALENDAR)
    values[5] = np.nan  # excluded: both modes or under 20 recalls
    values[8] = np.nan
    obs, p, total = brute_force(values, modes, direction)
    r = randomisation_test(values, modes, direction)
    assert r.diff == pytest.approx(obs)
    assert r.p == pytest.approx(p)
    assert r.n_calendars == total
    assert r.n_penalty + r.n_today == 12


def test_an_unknown_mode_is_excluded_like_a_nan_value():
    values = np.arange(14, dtype=float)
    modes = list(REAL_CALENDAR)
    modes[3] = None  # type: ignore[call-overload]
    values2 = values.copy()
    values2[3] = np.nan
    a, b = randomisation_test(values, modes, "lower"), randomisation_test(values2, list(REAL_CALENDAR), "lower")
    assert a.diff == pytest.approx(b.diff) and a.p == pytest.approx(b.p)


def test_too_few_days_in_an_arm_is_not_a_test():
    values = [np.nan] * 14
    values[0] = 1.0
    r = randomisation_test(values, list(REAL_CALENDAR), "lower")
    assert np.isnan(r.p) and verdict("P1", r) == "unclear"


# --- the bars ----------------------------------------------------------------------------------------------------


def res(diff, p, p_other=0.5):
    return RandomisationResult(diff=diff, p=p, p_other=p_other, n_penalty=6, n_today=6, n_calendars=1972)


def test_p1_needs_both_a_small_p_and_a_drop_of_at_least_a_tenth():
    assert verdict("P1", res(-0.10, 0.10)) == "met"  # both bars exactly at the line
    assert verdict("P1", res(-0.30, 0.001)) == "met"
    assert verdict("P1", res(-0.0999, 0.01)) == "unclear"  # significant but too small a drop
    assert verdict("P1", res(-0.30, 0.1001)) == "unclear"  # a big drop, not clear enough
    assert verdict("P1", res(0.0, 1.0)) == "unclear"


def test_p1_is_clearly_missed_only_when_overlap_rises_with_p_at_most_a_tenth():
    assert verdict("P1", res(0.05, 0.9, p_other=0.10)) == "clearly missed"
    assert verdict("P1", res(0.05, 0.9, p_other=0.1001)) == "unclear"
    assert verdict("P1", res(-0.05, 0.9, p_other=0.01)) == "unclear"  # a wrong-way p with a drop is not a miss


def test_p2_is_met_when_goal_changes_are_higher_with_p_at_most_a_tenth():
    assert verdict("P2", res(0.5, 0.10)) == "met"
    assert verdict("P2", res(0.5, 0.1001)) == "unclear"
    assert verdict("P2", res(0.0001, 0.001)) == "met"  # no minimum size for P2
    assert verdict("P2", res(-0.5, 0.9, p_other=0.10)) == "clearly missed"
    assert verdict("P2", res(-0.5, 0.9, p_other=0.11)) == "unclear"


# --- guardrails --------------------------------------------------------------------------------------------------


def arms(spend_p, spend_t, works_p, works_t, flags=()):
    modes = [PEN] * 7 + [TOD] * 7
    spend = [spend_p] * 7 + [spend_t] * 7
    works = [works_p] * 7 + [works_t] * 7
    flag = [i in flags for i in range(14)]
    return guardrails(spend, works, modes, flag)


def test_guardrail_boundaries():
    assert not arms(1.2, 1.0, 1, 1).cost_breach  # exactly 1.2x is not over
    assert arms(1.21, 1.0, 1, 1).cost_breach
    assert not arms(1, 1, 0.7, 1.0).making_breach  # exactly 0.7x is not under
    assert arms(1, 1, 0.69, 1.0).making_breach
    assert not arms(1, 1, 1, 1, flags={0}).health_breach
    assert arms(1, 1, 1, 1, flags={0, 3}).health_breach
    assert not arms(1, 1, 1, 1, flags={0, 8, 9}).health_breach  # flags on today days don't count
    g = arms(1.5, 1.0, 1, 1)
    assert g.stop and g.cost_ratio == pytest.approx(1.5)


def test_guardrails_ignore_days_of_unknown_mode_and_survive_missing_data():
    modes = [PEN, TOD, None, None]
    g = guardrails([2.0, 1.0, 100.0, np.nan], [1, 1, 0, np.nan], modes, [False, False, True, True])
    assert g.cost_ratio == pytest.approx(2.0) and g.health_flags == 0
    empty = guardrails([np.nan] * 2, [np.nan] * 2, [PEN, TOD], [False, False])
    assert np.isnan(empty.cost_ratio) and not empty.stop


# --- power -------------------------------------------------------------------------------------------------------


def test_power_grows_with_the_effect_and_shrinks_with_noise():
    p1 = [power(0.08, d, 1000, seed=1) for d in (0.0, 0.1, 0.2, 0.3)]
    assert p1 == sorted(p1) and p1[0] < 0.05 < 0.4 < p1[1] < p1[3]
    p2 = [power(2.0, f, 1000, seed=1, measure="P2", baseline=4.0) for f in (1.0, 1.5, 2.0, 3.0)]
    assert p2 == sorted(p2) and 0.05 < p2[0] < 0.15  # false positives near the 10% level
    assert power(0.05, 0.2, 1000, seed=1) >= power(0.15, 0.2, 1000, seed=1)
    assert power(1.0, 2.0, 1000, seed=1, measure="P2", baseline=4.0) >= power(6.0, 2.0, 1000, seed=1, measure="P2", baseline=4.0)


def test_power_is_repeatable():
    assert power(0.1, 0.2, 500, seed=7) == power(0.1, 0.2, 500, seed=7)


# --- the mart and the warehouse --------------------------------------------------------------------------------


def add_metrics(path: Path, rows: list[tuple[str, str, int]]) -> None:
    con = sqlite3.connect(path)
    con.executemany("INSERT INTO metrics VALUES (?, ?, ?)", rows)
    con.commit()
    con.close()


@pytest.mark.slow
def test_two_colon_keys_and_the_exclusion_rules(tmp_path: Path):
    backups = tmp_path / "backups"
    backups.mkdir()
    path = make_snapshot(backups, "world-2026-12-30_04-17-00.db", extra=True)
    rows: list[tuple[str, str, int]] = [("2026-12-25", "work_open:12", 3)]  # a one-colon key keeps its old shape
    # day, recalls, milli, goal changes, moves, mode counters
    days = {
        "2026-12-24": (30, 15000, 3, 9, [("today", 30)]),  # ordinary day
        "2026-12-25": (20, 6000, 2, 4, [("penalty", 20)]),  # exactly 20 recalls: included
        "2026-12-26": (19, 5700, 1, 5, [("penalty", 19)]),  # 19: excluded
        "2026-12-27": (40, 20000, 4, 8, [("today", 25), ("penalty", 15)]),  # both modes: excluded
        "2026-12-28": (40, 20000, 4, 8, []),  # no mode counter: no trial set that day
    }
    for day, (n, milli, goals, moves, modes) in days.items():
        rows += [(day, "recall_overlap_n:murmel", n), (day, "recall_overlap_milli:murmel", milli)]
        rows += [(day, "goal_changes:murmel", goals), (day, "moves:murmel", moves)]
        rows += [(day, f"recall_mode:murmel:{m}", k) for m, k in modes]
        rows += [(day, "place_moments:murmel:garden", 10), (day, "place_moments:murmel:glass-garden", 5)]
    rows += [("2026-12-24", "recall_overlap_n:neighbour", 50), ("2026-12-24", "recall_overlap_milli:neighbour", 25000)]  # Ilo, own row
    add_metrics(path, rows)
    wh = tmp_path / "wh.duckdb"
    extract(backups, wh)
    assert transform(wh)
    db = duckdb.connect(str(wh), read_only=True)
    assert db.execute("select metric, ref, ref2 from staging.stg_metrics where key = 'recall_mode:murmel:penalty' limit 1").fetchone() == (
        "recall_mode",
        "murmel",
        "penalty",
    )
    assert db.execute("select ref, ref2 from staging.stg_metrics where key = 'work_open:12'").fetchone() == ("12", None)
    assert db.execute("select ref, ref2 from staging.stg_metrics where key = 'place_moments:murmel:glass-garden' limit 1").fetchone() == (
        "murmel",
        "glass-garden",
    )
    assert db.execute("select ref, ref2 from staging.stg_metrics where key = 'visits' limit 1").fetchone() == (None, None)
    got = {
        (str(r[0]), r[1]): r[2:]
        for r in db.execute(
            "select day, being, mode, excluded_reason, mean_overlap, goal_changes_per_100, moves_per_100, distinct_places, modes_seen"
            " from marts.fct_recall_trial_daily order by day, being"
        ).fetchall()
    }
    assert got[("2026-12-24", "murmel")] == ("today", None, pytest.approx(0.5), pytest.approx(10.0), pytest.approx(30.0), 2, 1)
    assert got[("2026-12-25", "murmel")][:2] == ("penalty", None)  # exactly 20: kept
    assert got[("2026-12-26", "murmel")][:2] == ("penalty", "under_20_recalls")
    assert got[("2026-12-27", "murmel")][:2] == (None, "both_modes")
    assert got[("2026-12-27", "murmel")][-1] == 2
    assert got[("2026-12-28", "murmel")][:2] == (None, None)  # no mode counter, enough recalls: no exclusion, mode unknown
    assert got[("2026-12-24", "neighbour")][:2] == (None, None)  # Ilo has no mode counter in this fixture
    assert ("2026-12-25", "12") not in got  # a one-colon counter is not a being
    db.close()


@pytest.fixture(scope="module")
def synthetic_warehouse(tmp_path_factory) -> Path:
    """The CI warehouse: scripts/synthetic_backups.py's snapshots, with simulated trial counters under the real calendar."""
    here = Path(__file__).resolve().parents[1] / "scripts" / "synthetic_backups.py"
    spec = importlib.util.spec_from_file_location("synthetic_backups", here)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    tmp = tmp_path_factory.mktemp("synthetic")
    mod.main(tmp / "backups")
    wh = tmp / "wh.duckdb"
    extract(tmp / "backups", wh)
    assert transform(wh)
    return wh


@pytest.mark.slow
def test_the_known_effect_is_found_on_simulated_data(synthetic_warehouse, capsys):
    assert main(["trial-verdict", "--warehouse", str(synthetic_warehouse)]) == 0
    out = capsys.readouterr().out
    assert "2026-12-29  -         excluded: both_modes" in out
    assert "2027-01-01  today     excluded: under_20_recalls" in out
    assert "-> MET" in out.split("P1 ")[1].split("\n")[0]
    assert "no guardrail breached" in out
    assert "Ilo (neighbour)" in out


@pytest.mark.slow
def test_the_interim_look_reads_guardrails_only(synthetic_warehouse, capsys):
    assert main(["trial-verdict", "--interim", "--warehouse", str(synthetic_warehouse)]) == 0
    out = capsys.readouterr().out
    assert "Guardrails" in out and "P1 recall" not in out and "P2 goal" not in out


@pytest.mark.slow
def test_trial_power_prints_the_plans_tables_from_the_run_in(synthetic_warehouse, capsys):
    assert main(["trial-power", "--from-run-in", "--sims", "100", "--warehouse", str(synthetic_warehouse)]) == 0
    out = capsys.readouterr().out
    assert "1972 valid calendars" in out and "P1 met" in out and "P2 met" in out and "observed in the run-in" in out
    assert main(["trial-power", "--sims", "50"]) == 0
    assert "No run-in rows" in capsys.readouterr().out
