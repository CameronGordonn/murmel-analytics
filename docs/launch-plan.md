# Launch analysis plan (pre-registered)

**Written 2026-11-29, before the launch post (auto_ai #76).** The commit that adds this file is the timestamp.
The bars below were **agreed by the keeper on 2026-11-29**. Once day 0 has passed, nothing in this
file or in `LaunchPlan` (`src/murmel_analytics/launch.py`) changes. Anything learned afterwards goes in a
separate dated note, labelled as post hoc.

## The question

Did the keeper's launch post (Hacker News, Reddit, Bluesky) bring Murmel an audience that **stayed**, or only
a spike? And did any of it reach the shop?

The launch can only happen once. If we decide what counts as success after seeing the numbers, any outcome
can be made to look like a win. So the measures, windows and bars are fixed here first, and the code that
reads them is written and tested against simulated launches before there is any real one.

## Definitions

- **Day 0:** the Pacific day of the first launch post. Days are Pacific days, as everywhere in the warehouse.
- **Data:** `marts.fct_funnel_daily`, complete days only (the newest snapshot was taken after the day ended).
- **Baseline:** every complete day from **2026-11-25** to day −1. Nov 25 is the first full day after auto_ai
  #88 stopped counting the keeper's own visits; earlier days are inflated by them (Nov 18 shows 25).
  With fewer than **7** baseline days the result is labelled *thin baseline*.
- **Spike window:** days 0–6. **Lasting window:** days 14–27, after the post has dropped off the front pages.
- **Tagged links:** the launch post's links must carry `?via=hn`, `?via=reddit` or `?via=launch` (auto_ai #80),
  or arrivals from the launch can't be told apart from everything else. *Keeper: check this when writing the post.*

## Primary measures and bars

Daily visits are small, noisy counts: the baseline so far runs at about 1 a day, with whole days at zero.
The model is quasi-Poisson. The day-to-day spread beyond Poisson, φ = variance/mean (at least 1), widens
every interval instead of being ignored.

| Measure | How | Bar (proposed) |
|---|---|---|
| **Reach**: extra visits in the spike window | observed visits − a simulated no-launch total (baseline rate posterior, then negative-binomial days with the baseline's φ) | P(extra ≥ **100**) ≥ **0.9** |
| **Lasting**: visit rate in the lasting window ÷ baseline rate | ratio of two Gamma posteriors (quasi-Poisson, flat prior) | P(ratio ≥ **2×**) ≥ **0.9** |

Each bar is **met** (P ≥ 0.9), **clearly missed** (P ≤ 0.1), or **unclear** in between. The verdict reads:

| Reach | Lasting met | Lasting clearly missed | Lasting unclear |
|---|---|---|---|
| met | it lasted | a spike that faded | reached people; too few visits to tell whether it lasted |
| not met | it lasted | didn't land | didn't land; too few visits to tell whether anything lasted |

"Unclear" is an honest outcome, not a failure. See the power check below for how likely it is.

## Secondary measures (reported, no bar)

- Tagged launch arrivals (`via:hn` + `via:reddit` + `via:launch`) in the spike window.
- Followers gained on Bluesky + Mastodon, day −1 to day +7.
- The funnel over days 0–27 next to the baseline's: Studio opens, work opens and buy clicks per visit, and
  sales per visit, each as a posterior with a 90% range (`rates.funnel`).
- Sales in days 0–27.

## Guardrail

- Model spend per day in the spike window next to the baseline's. More visitors means more chats, and chats
  wake Murmel. This only shows *whether* the wallet was hit, never how Murmel should have responded.

## Known threats to the reading

- **Murmel's own posting changes the baseline.** It posted 2–6 times a day until it stalled on Nov 27–29
  (fixed by auto_ai #119/#120). Its posts bring very few visits (1 tagged arrival from 24 island posts), so this
  matters little, but the report lists posts per day next to visits.
- **Other things starting inside the windows:** Instagram (#81–83), a domain change, another deploy that
  changes counting. Any of these inside days 0–27 gets a dated note, and the reading is labelled confounded.
  The bars don't move.
- **Day of week** isn't modelled; there are too few baseline days to estimate it.
- **Visits are counted per websocket connection** (auto_ai `net/ws.ts`), not per person. A visitor who reloads
  counts twice. Most crawlers don't open a websocket, so they mostly don't count.
- **A keeper device that was never flagged** (`?keeper=1`) would inflate visits. Flag new devices before day 0.

## Power: what this plan can and can't see

This was simulated with the baseline as it stands (4 days, about 1 visit a day, φ ≈ 1.3), using `launch.lasting_power` with 300 simulations
per cell (notebook 04, seeded):
how often the lasting bar is met if the launch truly multiplied daily visits by the given factor.

| True lasting lift | 7 baseline days | 14 baseline days |
|---|---|---|
| 1.5× | 1% | 0% |
| 2× | 9% | 8% |
| 3× | 29% | 38% |
| 4× | 49% | 79% |
| 5× | 81% | 94% |
| 6× | 90% | 99% |

So at today's traffic the lasting test reliably sees only a lift to about 5–6 visits a day. A true doubling
will almost always read as *unclear*, which is why "unclear" isn't treated as failure. The reach bar, by
contrast, is easy to call: on the 4 baseline days so far, a week without the launch would bring about 8 visits (90% range 2–20), so the bar needs about 117 visits in days 0–6.

**Recommendation, for the keeper:** launch no earlier than **Dec 2**, so the baseline has 7 full days
(Nov 25–Dec 1). Waiting until about Dec 9 (14 days) lifts the chance of seeing a real 4× lift from about 50%
to 80%. The graphics overhaul is the story either way, so how long to wait is the keeper's call.

## Running it

```bash
uv run murmel-analytics refresh
uv run murmel-analytics launch --day 2026-12-02   # the real day 0
uv run murmel-analytics funnel                    # baseline funnel, from 2026-11-25
```

Windows that haven't finished print as "not complete yet". Read it at day +7 for reach and at day +28
for the verdict. Notebook `04_funnel_and_launch` holds the same numbers, with charts.

## Pre-launch note, 2026-12-11 (before day 0)

Written before any launch post, so it is part of the plan, not a post hoc reading. The bars don't change.

- **Nov 29 is left out of the baseline** (`LaunchPlan.baseline_excluded`). That day counted 50 visits against 4 on
  all the other baseline days together. They were the keeper's own headless screenshot runs, which didn't carry the
  keeper flag (auto_ai #88), the case "Known threats" warns about. Kept in, they put the baseline at 3.38 visits a
  day with dispersion φ ≈ 46, which would hide any real launch. Left out, the baseline (Nov 25–Dec 10) is 4 visits
  in 15 days, and 0 every day since Dec 1.
- **What that means for the bars.** With a baseline near zero, the counterfactual for days 0–6 is about 2 visits,
  so the reach bar comes down to about 100 visits in the first week. The lasting bar compares against a
  rate of about 0.25 a day, and its posterior is wide, so *unclear* stays the likely reading unless visits keep
  coming at several a day.
- **Counting changed on 2026-12-11** (auto_ai #243, #244, deployed 23:46 UTC). A browser that can't show 3D
  now gets a plain page that opens the live connection, so its visit counts where it didn't before, and the page
  reports `no_3d`. Shop links in posts now go through the island (`shop_via:<platform>`). Day 0 should come a few
  days after this, so the baseline includes days counted the new way (the plan's earliest is about Dec 15).
- **Two beings.** Since auto_ai #187 (Dec 4) a second being, Ilo, lives on the island with its own wallet. Visits
  are the island's, as before. The spend guardrail reads Murmel's ledger only (the staging models' `being` var).

## Pre-launch note, 2026-12-17 (before day 0)

Written the day before the launch. The bars don't change.

- **Planned day 0: Friday 2026-12-18** (the keeper decided on 17 Dec). Hacker News first, then Bluesky and Mastodon,
  then Reddit. Every link carries `?via=`. If the first post slips to a later day, day 0 is that day: it is recorded
  in the sign-off below from when the post went up, not from this plan.
- **Baseline update.** 1 Dec – 16 Dec: 3 visits on 2 days (Dec 15 and 16), so it is still close to zero.
- **What changed on the site since 11 Dec** (auto_ai, all deployed by 2026-12-17 08:00 UTC):
  - honest copy (#372): it *tries to* pay for its thinking, and the wallet says nothing has sold;
  - link previews of whole artworks (#373), which can raise click-through from shared work pages;
  - the phone welcome card no longer hides the panel (#376).

  None of them changes how visits or shop clicks are counted. Visits are counted on the live connection; #373's
  HEAD requests don't open one.
- **The daily cap stays at $1**, shared by both beings. A chat surge can put both to sleep until after midnight
  Pacific. Visits still count while they sleep, but a sleeping island may keep fewer people. This is a known threat to
  the *lasting* bar, not to reach.
- **Overlap with the recall trial.** Day 0 falls on day 2 of that trial's run-in (17–23 Dec, `docs/recall-trial-plan.md`).
  The run-in only sets the trial's noise level, so a launch spike makes the trial's power note more cautious, not
  wrong. The trial itself starts 24 Dec, after the launch week's first days.

## Sign-off

- [x] Keeper agrees the bars (100 extra visits in week 1; a lasting rate of 2× baseline; certainty 0.9). Agreed 2026-11-29.
- [ ] The launch post's links carry `?via=`.
- [ ] Day 0 recorded here: `____-__-__`.
