import numpy as np
import pytest

from murmel_analytics.survival import kaplan_meier, rate_bound


def test_kaplan_meier_by_hand():
    # Events at 2 and 5; censored at 3 and 6. At 2: 4 at risk, 1 event -> 3/4. At 5: 2 at risk, 1 event -> 3/4 * 1/2.
    km = kaplan_meier([2, 3, 5, 6], [True, False, True, False])
    assert km.times.tolist() == [2, 5]
    assert km.at_risk.tolist() == [4, 2]
    assert km.survival == pytest.approx([0.75, 0.375])
    assert km.at(1) == 1.0 and km.at(4) == 0.75 and km.at(10) == 0.375
    assert km.median() == 5


def test_censored_items_are_not_failures():
    # Dropping the censored ones would say everyone had the event by 2; counting them as events would too.
    km = kaplan_meier([2, 10, 10, 10], [True, False, False, False])
    assert km.at(9) == 0.75 and km.median() is None


def test_no_events_is_a_flat_line():
    km = kaplan_meier([3, 4.5, 11], [False, False, False])
    assert km.times.size == 0 and km.at(100) == 1.0 and km.median() is None


def test_rate_bound_without_events():
    b = rate_bound([10, 20, 30], [False, False, False], horizon=30)
    assert b.events == 0 and b.exposure == 60
    assert b.hi == pytest.approx(-np.log(0.05) / 60)
    assert b.p_by_horizon_hi == pytest.approx(1 - np.exp(-30 * b.hi))


def test_bad_input():
    with pytest.raises(ValueError):
        kaplan_meier([1, 2], [True])
    with pytest.raises(ValueError):
        kaplan_meier([-1], [True])
