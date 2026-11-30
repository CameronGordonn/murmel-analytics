import numpy as np
import pytest

from murmel_analytics.rates import exposure_to_rule_out, funnel, p_greater, per_unit, proportion


def test_zero_events_gives_the_rule_of_three():
    r = per_unit(0, 100)
    assert r.lo == 0
    assert r.hi == pytest.approx(-np.log(0.05) / 100)  # ~3/n
    assert r.naive == 0
    assert exposure_to_rule_out(0.01) == pytest.approx(-np.log(0.05) / 0.01)


def test_more_exposure_narrows_the_range_and_centres_on_the_truth():
    small, big = per_unit(1, 10), per_unit(100, 1000)
    assert big.hi - big.lo < small.hi - small.lo
    assert big.lo < 0.1 < big.hi
    assert big.mean == pytest.approx(101 / 1000)


def test_proportion_matches_the_beta_posterior():
    r = proportion(0, 11)
    assert r.mean == pytest.approx(1 / 13)
    assert r.hi == pytest.approx(1 - 0.05 ** (1 / 12))  # Beta(1, 12): P(p > x) = (1 - x)^12
    with pytest.raises(ValueError):
        proportion(3, 2)


def test_improper_prior_without_exposure_is_refused():
    with pytest.raises(ValueError):
        per_unit(0, 0, prior=(0.5, 0))
    assert per_unit(0, 0, prior=(1, 2)).mean == pytest.approx(0.5)


def test_p_greater():
    assert p_greater(per_unit(50, 100), per_unit(10, 100)) > 0.99
    assert 0.4 < p_greater(per_unit(10, 100), per_unit(10, 100)) < 0.6


def test_funnel_skips_stages_without_a_base_and_says_how_much_more_is_needed():
    stages = {
        s.name: s for s in funnel({"posts_to_island": 24, "arrivals_from_posts": 1, "visits": 30, "studio_opens": 2, "work_opens": 0})
    }
    assert "buy clicks per work open" not in stages  # no work opens, nothing to learn
    assert stages["arrivals per island post"].rate.events == 1
    assert stages["arrivals per island post"].exposure_to_halve is None
    assert stages["sales per visit"].exposure_to_halve == 30
    # One visit can open several works, so a count above its base is allowed.
    assert funnel({"visits": 2, "work_opens": 5})[1].rate.naive == 2.5
