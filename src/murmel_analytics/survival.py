"""How long until something happens, when for many it hasn't happened yet.

A listing that hasn't sold is not a listing that never sells: it has been on sale for so many days *so far*
(right-censored). Dropping it, or counting it as a failure, both give wrong answers. Kaplan-Meier uses
each one for as long as it was watched.

With no events at all (no sales yet), Kaplan-Meier is a flat line at 1 and says nothing more. The total
time watched still bounds how fast sales could plausibly be coming: `rate_bound`.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .rates import per_unit


@dataclass(frozen=True)
class KaplanMeier:
    times: np.ndarray  # distinct event times
    survival: np.ndarray  # P(no event yet) just after each time
    at_risk: np.ndarray
    events: np.ndarray

    def at(self, t: float) -> float:
        """P(no event by time t)."""
        i = np.searchsorted(self.times, t, side="right")
        return 1.0 if i == 0 else float(self.survival[i - 1])

    def median(self) -> float | None:
        """The first time survival drops to 0.5 or below; None if it never does within what was watched."""
        hit = np.nonzero(self.survival <= 0.5)[0]
        return float(self.times[hit[0]]) if hit.size else None


def kaplan_meier(durations, observed) -> KaplanMeier:
    """`durations`: time watched for each item; `observed`: True if the event happened at that time,
    False if watching stopped first (censored). Censored items count as at risk up to their time."""
    d = np.asarray(durations, dtype=float)
    e = np.asarray(observed, dtype=bool)
    if d.shape != e.shape:
        raise ValueError("durations and observed must have the same length")
    if np.any(d < 0):
        raise ValueError("durations can't be negative")
    times = np.unique(d[e])
    at_risk = np.array([np.sum(d >= t) for t in times], dtype=float)
    events = np.array([np.sum((d == t) & e) for t in times], dtype=float)
    surv = np.cumprod(1 - events / at_risk) if times.size else np.array([])
    return KaplanMeier(times, surv, at_risk, events)


@dataclass(frozen=True)
class RateBound:
    events: int
    exposure: float  # total time watched, summed over items
    hi: float  # 95% upper bound on the event rate per unit of time
    horizon: float
    p_by_horizon_hi: float  # the most an item's chance of an event within `horizon` could plausibly be


def rate_bound(durations, observed, horizon: float = 30.0) -> RateBound:
    """A constant-rate (exponential) view: events over total time watched, as a Gamma-Poisson posterior.
    With no events, the 95% upper bound is ~3 / total time, and an item's chance of an event within
    `horizon` is at most 1 - exp(-horizon * bound)."""
    d = np.asarray(durations, dtype=float)
    k = int(np.sum(np.asarray(observed, dtype=bool)))
    r = per_unit(k, float(d.sum()))
    return RateBound(k, float(d.sum()), r.hi, horizon, float(1 - np.exp(-horizon * r.hi)))
