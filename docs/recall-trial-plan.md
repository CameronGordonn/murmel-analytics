# Recall penalty trial: analysis plan (pre-registered)

**Written 2026-12-16, before the trial starts (auto_ai #353, #356, #366).** The commit that adds this file is the
timestamp. The bars below are **proposed**: once the keeper signs off (bottom of this file) and day 1 has passed,
nothing in this plan changes. Anything learned later goes in a dated note *after* the plan, never into it.

## The question

Murmel's journal looped for days in mid-December ("still no hum"). Part of that was a world bug, fixed in #332. Two
experiments looked at whether memory recall also feeds such loops:

- **Offline replay** (#356): stamping recalled memories as "just used" adds only a little overlap between
  consecutive moments (0.72 against 0.70 for a control that never stamps).
- **Closed loop on the real model** (#366, 5 runs × 17 moments on Haiku):
  - A small penalty for recently recalled memories (0.25 over the last 5 recalls) cut overlap from 0.52 to 0.32 and
    recalled about 50% more distinct memories.
  - Over that short horizon it did **not** change goal changes, places, tool mix or novelty.

The open question is whether the penalty changes behaviour **over days**, which is how long the loop lasted, without
hurting what Murmel makes or what it costs.

## Design

- **Unit:** one Murmel-day. Days follow the metrics' day boundary (`dayOf`), the same boundary the mode switch uses.
  **Only Murmel is randomised:** the setting reaches Murmel's memory only (auto_ai #368), and Ilo's memory always uses
  today's recall. Ilo is therefore an **untreated comparison running alongside**: the same days, holidays and island,
  with no penalty. Ilo is reported as a check on calendar effects and never pooled with Murmel. The two beings meet,
  so Ilo is not fully independent of Murmel.
- **Arms:**
  - **today:** recall as it has always been.
  - **penalty:** `RECALL_PENALTY=0.25`, `RECALL_PENALTY_WINDOW=5`.
- **Calendar:**
  - 14 days, randomised per day by `RECALL_TRIAL=2026-12-24:14:20261224` (auto_ai `trialCalendar`).
  - Exactly 7 days per arm, with at most 3 same-arm days in a row.
  - The seed is fixed here, so the calendar is fixed by the code before day 1. It is printed below, before the trial
    starts, with `scripts/recall-trial-calendar.ts 2026-12-24 14 20261224`.
  - Randomising by day, not week on, week off, balances Christmas, New Year and anything else on the calendar across
    the arms.
- **Run-in:** 17–23 Dec, all *today*, the production baseline that #356 started recording. It is used only to check that the measures behave and to estimate day-to-day variation for the power note. It is **not** part of the comparison.
- **What ran on each day:** taken from the `recall_mode:<being>:<mode>` counter, never assumed from the calendar.
  - A day where both modes appear (e.g. a restart across midnight) is excluded.
  - A day with no mode counter at all is excluded (the setting was missing, or the being never recalled).
  - A day with fewer than 20 compared recalls (`recall_overlap_n < 20`, one fewer than the recalls themselves) is
    excluded (the being slept, or the server was down).
  - Only Murmel writes the mode counter: the trial setting reaches Murmel's memory only (auto_ai `app.ts`). Ilo's
    days are split by Murmel's mode on the same day.
  - These rules are fixed now, before any data exists.

## Primary measures and bars

| # | Measure | How | Bar (proposed) |
|---|---|---|---|
| P1 | **Recall overlap** (the mechanism) | Daily mean Jaccard between consecutive moments' recalled memory ids (`recall_overlap_milli / recall_overlap_n / 1000`) | Penalty days lower than today days by **at least 0.10** |
| P2 | **Goal changes** (the behaviour) | Goal changes per 100 moments per day (`goal_changes` over `recall_overlap_n` × 100) | Penalty days **higher** than today days |

**Test:**
- Randomisation inference: the difference of arm means, compared against the same statistic under every calendar
  the randomiser could have produced (balanced, run limit at most 3, all assignments enumerated: 1,972 of the 3,432
  balanced calendars). The randomiser draws uniformly from that set (a seeded shuffle, redrawn while a run is over 3).
  Excluded days are dropped from the statistic, not from the calendar. A reference calendar that would leave an arm
  with no included day is dropped from the reference set.
- One-sided p-values: P1 lower, P2 higher.

**Each bar reads:**
- **met:** p ≤ 0.10, and for P1 also the difference ≥ 0.10;
- **clearly missed:** the difference points the wrong way with p ≤ 0.10 in that direction;
- **unclear:** anything else.

"Unclear" is not failure; see the power note.

## Secondary measures (reported with ranges, no bar)

- Distinct places per day, and moves per 100 moments (`place_moments:<being>:*`, `moves`).
- Journal lexical novelty and key-word persistence per day, from auto_ai's `scripts/novelty-report.ts` run over the
  backups. Aggregates only, never text. Lexical, so it misses reworded loops (#363).
- Works made per day, tool mix, model calls per day.
- The same measures for Ilo, the untreated comparison: if Ilo's measures move the same way on Murmel's penalty days, the calendar, not the penalty, is the likelier cause.

## Guardrails

These are checked once at an **interim look after day 7**, on guardrails only, never on the primary measures, and again at the end.

| Guardrail | Stop the trial (set everything back to *today*) if |
|---|---|
| Cost | Model spend per day on penalty days is more than 1.2× today days |
| Making | Works made per day on penalty days is less than 0.7× today days |
| Health | The health check (`health.detect_drops`, replayed on each trial day) flags a stall or a drop on two or more penalty days |

## Known threats to the reading

- **Carry-over.** A goal set on a penalty day can last into a today day. That pulls the arms together, so it biases
  P2 towards "unclear", not towards a false win.
- **Changes during the trial.** Any deploy that touches the brain, prompts, memory or tools during the 14 days is
  noted here with its date. The trial reads as **unclear** unless the change is balanced across the arms. Merging
  such changes should wait until after the trial.
- **Small n.** 7 days per arm. P1 should be easy to see (the closed loop showed a 0.2 drop with a run-to-run sd of
  0.02 to 0.07). P2 will probably read as unclear unless the effect is large.
- **Goal changes as a proxy.** They stand in for "stopped circling". A being can keep a goal for good reasons. P2
  says whether the penalty frees goals, not whether that is good.
- **Ilo is not randomised.** It shows calendar effects but is not a control in the strict sense: it shares the island and talks with Murmel.

## Power: what this plan can and can't see

Filled in from the run-in (17–23 Dec) before day 1, by simulating day-level noise at the observed sd:

- how often P1 is met for true drops of 0.1, 0.2 and 0.3;
- how often P2 is met for goal-change rates of 1.5× and 2×, at the run-in's baseline rate.

`murmel-analytics trial-power --from-run-in` prints it (PR #16).

**Before the run-in** (16 Dec), on the real calendar over a grid of day-level sd (4,000 simulations each):

| Case | Power |
|---|---|
| P1, true drop 0.1, sd 0.05 | 50% |
| P1, true drop 0.1, sd 0.12 | 49% |
| P1, true drop 0.2, sd 0.12 | 93% |
| P1, no effect, sd 0.12 (a false "met") | 6% |
| P2, 2×, baseline 4 per 100, sd 2 / 4 / 6 | 99% / 70% / 46% |
| P2, 1.5×, baseline 4 per 100, sd 4 | 36% |

- **P1's bar has two parts.** It needs both p ≤ 0.10 and an observed drop of at least 0.10, so a true drop of exactly
  0.10 reads "met" only about half the time, whatever the noise. The bar is meant as "a drop worth having", not "any
  drop". The closed-loop test saw about 0.2, where power is above 90%.
- **P2 depends on how noisy goal changes are from day to day.** Only the run-in can say that.

If P2's power is under 50% at 2×, this plan says so before the trial starts. In that case the trial is a P1 trial,
with P2 descriptive.

## Decision

After day 14, the keeper decides:

- **P1 met, no guardrail breached, P2 not clearly missed:** set `RECALL_MODE=penalty` and keep recording.
- **P1 met but P2 clearly missed** (goals more stuck): keep *today*.
- **P1 not met:** keep *today*. The mechanism didn't carry over from the tests, so look at the goal and the query
  instead.

## Running it

1. ~~Merge the trial support in auto_ai and print the calendar into this file.~~ Done 2026-12-16 (auto_ai #368, a0c4a37); calendar below.
2. Fill in the power note from the run-in.
3. **The keeper signs off.**
4. Set `RECALL_TRIAL=2026-12-24:14:20261224`, `RECALL_PENALTY=0.25` and `RECALL_PENALTY_WINDOW=5` in the server's
   `.env`, then deploy. That step needs the keeper's go-ahead.
5. After day 14: refresh the warehouse, run the analysis notebook (`07_recall_trial.ipynb`, written before day 1
   against simulated data), and add the verdict as a dated note below.
6. Remove `RECALL_TRIAL` from the server's `.env`. Outside its window the setting already falls back to *today*.

## Calendar

From `scripts/recall-trial-calendar.ts 2026-12-24 14 20261224` on auto_ai a0c4a37 (merged and deployed 2026-12-16):

| day | date | weekday | mode |
|---|---|---|---|
| 1 | 2026-12-24 | Thu | today |
| 2 | 2026-12-25 | Fri | penalty |
| 3 | 2026-12-26 | Sat | penalty |
| 4 | 2026-12-27 | Sun | today |
| 5 | 2026-12-28 | Mon | penalty |
| 6 | 2026-12-29 | Tue | penalty |
| 7 | 2026-12-30 | Wed | today |
| 8 | 2026-12-31 | Thu | today |
| 9 | 2027-01-01 | Fri | today |
| 10 | 2027-01-02 | Sat | penalty |
| 11 | 2027-01-03 | Sun | penalty |
| 12 | 2027-01-04 | Mon | penalty |
| 13 | 2027-01-05 | Tue | today |
| 14 | 2027-01-06 | Wed | today |

7 penalty days and 7 today days; the longest run is 3. Christmas Day falls on a penalty day and New Year's Day on a
today day. The randomiser chose that; it is not adjusted.

## Sign-off

- [x] The keeper agrees the bars: P1 a drop of at least 0.10 with p ≤ 0.10; P2 higher with p ≤ 0.10; the guardrails;
  the exclusions.

Signed off 2026-12-16: the keeper asked for this plan to be merged, which is their agreement to the bars above. That was before any trial data existed; the run-in starts 17 Dec.
