"""Honest rates from very small numbers: Bayesian estimates with uncertainty ranges.

With 0 buy clicks from 11 visits, "0%" says nothing. The useful questions are how high the real rate
could plausibly be, and how much more traffic it would take to tell. Each estimate here is a posterior
with an interval, so a stage with no data shows a wide range instead of a confident zero.

Two models:
- `per_unit`: events per unit of exposure (arrivals per post, work opens per visit). A Gamma-Poisson
  model. Murmel's counters are daily tallies, not visitors followed through, so one visit can produce
  several work opens. A rate, not a proportion, is the right shape for that.
- `proportion`: a Beta-Binomial model, for outcomes that happen at most once per unit.

The default priors are flat, so the 95% upper bound for zero events in n is 3/n: the "rule of three".
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats


@dataclass(frozen=True)
class Rate:
    events: float
    exposure: float
    mean: float  # posterior mean
    lo: float  # lower end of the equal-tailed interval (0 when nothing was seen)
    hi: float  # upper end; with level=0.9 this is also the one-sided 95% upper bound
    level: float
    shape: float  # posterior parameters, kept for sampling and comparisons
    scale: float
    model: str  # 'per_unit' or 'proportion'

    @property
    def naive(self) -> float | None:
        """The plain ratio, which is what a dashboard would show (None when there is no exposure)."""
        return self.events / self.exposure if self.exposure else None

    def draws(self, n: int, rng: np.random.Generator) -> np.ndarray:
        if self.model == "per_unit":
            return rng.gamma(self.shape, self.scale, size=n)
        return rng.beta(self.shape, self.scale, size=n)


def per_unit(events: float, exposure: float, prior: tuple[float, float] = (1.0, 0.0), level: float = 0.9) -> Rate:
    """Gamma-Poisson posterior for a rate (events per unit of exposure).

    `prior` is (shape, rate) of a Gamma prior. (1, 0) is flat, (0.5, 0) is Jeffreys. With no exposure and
    an improper prior there is nothing to say, so that raises."""
    a, b = prior[0] + events, prior[1] + exposure
    if b <= 0:
        raise ValueError("no exposure and an improper prior: the rate is undefined")
    tail = (1 - level) / 2
    g = stats.gamma(a, scale=1 / b)
    return Rate(events, exposure, float(g.mean()), _lo(g, tail, events), float(g.ppf(1 - tail)), level, a, 1 / b, "per_unit")


def proportion(successes: int, trials: int, prior: tuple[float, float] = (1.0, 1.0), level: float = 0.9) -> Rate:
    """Beta-Binomial posterior for a proportion. Needs successes <= trials."""
    if not 0 <= successes <= trials:
        raise ValueError("a proportion needs 0 <= successes <= trials; use per_unit for counts that can exceed their base")
    a, b = prior[0] + successes, prior[1] + trials - successes
    tail = (1 - level) / 2
    d = stats.beta(a, b)
    return Rate(successes, trials, float(d.mean()), _lo(d, tail, successes), float(d.ppf(1 - tail)), level, a, b, "proportion")


def _lo(dist, tail: float, events: float) -> float:
    # With nothing seen, zero is the most plausible value, so the range starts there instead of cutting it off.
    return 0.0 if events == 0 else float(dist.ppf(tail))


def exposure_to_rule_out(rate: float, q: float = 0.95, prior_shape: float = 1.0) -> float:
    """How much exposure, with zero events seen, puts the q-upper bound below `rate`.
    E.g. visits needed with no sale before "fewer than 1 sale per 100 visits" holds at 95%: 3 / 0.01 = 300."""
    if rate <= 0:
        raise ValueError("rate must be positive")
    return float(stats.gamma(prior_shape).ppf(q) / rate)


def p_greater(a: Rate, b: Rate, n: int = 100_000, seed: int = 0) -> float:
    """Posterior probability that rate `a` is above rate `b` (independent posteriors)."""
    rng = np.random.default_rng(seed)
    return float(np.mean(a.draws(n, rng) > b.draws(n, rng)))


# ---------- the post-to-sale funnel ----------

# (name, the count, what it is counted against). Every stage is a per-unit rate: see the module docstring.
FUNNEL_STAGES: tuple[tuple[str, str, str], ...] = (
    ("arrivals per island post", "arrivals_from_posts", "posts_to_island"),
    ("Studio opens per visit", "studio_opens", "visits"),
    ("work opens per visit", "work_opens", "visits"),
    ("buy clicks per work open", "buy_clicks", "work_opens"),
    ("buy clicks per visit", "buy_clicks", "visits"),
    ("sales per visit", "sales", "visits"),
)


@dataclass(frozen=True)
class Stage:
    name: str
    rate: Rate
    exposure_to_halve: float | None  # more exposure needed (with no new events) to halve the upper bound


def funnel(totals: dict[str, float], level: float = 0.9, prior: tuple[float, float] = (1.0, 0.0)) -> list[Stage]:
    """Rates for each funnel stage from window totals (column name -> sum over the days in the window).
    A stage whose base is zero is left out: there is nothing to learn from it."""
    out = []
    for name, num, den in FUNNEL_STAGES:
        k, n = float(totals.get(num, 0)), float(totals.get(den, 0))
        if n <= 0:
            continue
        r = per_unit(k, n, prior=prior, level=level)
        # With zero events the upper bound is ~c/n, so halving it needs n more.
        out.append(Stage(name, r, n if k == 0 else None))
    return out


def funnel_text(stages: list[Stage]) -> str:
    lines = []
    for s in stages:
        r = s.rate
        pct = f"{r.level:.0%}"
        naive = "n/a" if r.naive is None else f"{r.naive:.3g}"
        lines.append(
            f"{s.name:<26} {r.events:>5g} / {r.exposure:<5g} naive {naive:<6} mean {r.mean:.3g}  {pct} range {r.lo:.3g}–{r.hi:.3g}"
        )
    return "\n".join(lines)
