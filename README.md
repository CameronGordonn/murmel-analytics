# murmel-analytics

A local data warehouse and analysis of [Murmel](https://murmel.vps.webdock.cloud), an autonomous AI being that lives on a small island, makes art, and tries to pay for its own thinking by selling it (so far it has not: the numbers below say how far off it is).

The live system ([auto_ai](https://github.com/CameronGordonn/auto_ai)) writes everything it does to SQLite. Daily backups of that database are copied to a laptop. This repo turns those snapshots into a DuckDB warehouse with tested dbt models, for questions about cost, behaviour and audience.

It never touches the live server and costs nothing to run.

**A note on scale.** This is one being (Murmel's rows; the neighbour that arrived on Dec 4 has its own wallet and is not in these numbers), a month old, with about a thousand model calls and 109 visits, 50 of them on a single day (Nov 29). The point is to say honest things about small numbers: every rate comes with a range, "no sales yet" becomes an upper bound rather than "0%", and the launch analysis was written down before the launch. The forecasts cover noise in the current pace, not Murmel deciding to live differently.

## What it found, and what changed because of it

| Finding | What happened in auto_ai |
|---|---|
| Replaying real call times under each prompt-cache policy: on Sonnet and Opus, reflections came hours apart, so every cache write was paid for and never read. On Haiku, the current policy was already within 5% of a perfect oracle. | auto_ai #69 stopped cache writes on the sparse modes. After deploying, 0 of 77 Sonnet calls wrote to the cache, as intended. The first 8 averaged $0.0107 a call against $0.0115 before, which looked like a 7% saving; across all 77 the mean is $0.0119, +$0.0003 (90% bootstrap range -$0.0001 to +$0.0007), so no saving shows. These are different calls, not the same ones repriced: a call's cost is exactly its tokens times a fixed price list, skipping the write saves about $0.0014 a call, and the prompt grew by about 800 tokens over the same weeks, which costs about $0.0017 (notebook 03). Haiku was left alone. |
| Reflections were over half of all spend, and most followed naps rather than activity. | auto_ai #79: a minimum number of completed actions before a nap reflects. Replaying the real stretches, a floor of 12 actions cuts reflections from 16 to 10 (the first 16 stretches) and from 101 to 62 (all 101 to Dec 16), about 38% either way; reflections are now 54% of spend. A replay, not a forecast. |
| The health check, backtested on Nov 22–28, stayed quiet until Nov 28: "posts: 2 over the last 3 days, against about 10 expected". | The stall it caught was auto_ai #119: Murmel was waiting on proposals that had already been refused. |
| Schema-drift monitoring would have flagged the new reflection fields on Nov 25, two days before they were found by hand. | The extractor now loads them, and every refresh reports any new shape. |
| Outside the one-day spike on Nov 29, visits run at about a quarter of a visit a day (20 baseline days), so a true doubling after a launch post would meet the pre-registered bar only about 10% of the time (7 or 14 baseline days; about ±2 points of simulation noise). Even a 4-fold lift is seen only 40% to 53% of the time; 8-fold, 86% to 96%. | The launch plan ([docs/launch-plan.md](docs/launch-plan.md)) treats "unclear" as its own outcome, not a failure, and labels a result with under 7 baseline days as a thin baseline. |

<table>
<tr>
<td width="50%"><img src="docs/img/runway-forecast.png" alt="Fan chart of the wallet balance from $7.56 on Dec 16: the median reaches the hibernation floor after about 117 days, and the 90% band spans about 45 to 300 days"><br><sub><b>Runway</b> (notebook 01, Dec 16): Monte Carlo with an hour-of-day bootstrap and a pace term per simulated future. At the average pace since Nov 17: median 117 days, 90% range 45 to 303. **At the last 7 days' pace, which is faster, it is about 66 days (90% range 36 to 121), close to the 57 the live site shows from its recent spend.** The backtest below explains the gap.</sub></td>
<td width="50%"><img src="docs/img/where-the-money-goes.png" alt="Bar chart of model spend by what each moment led to: reflection is 54% of spend from 118 moments"><br><sub><b>Where the money goes</b> (notebook 02): each paid call's cost, attributed to what Murmel did next.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/img/funnel-rates.png" alt="Funnel stages with 90% ranges: zero buy clicks in 81 visits still allows up to about 0.04 per visit"><br><sub><b>Funnel</b> (notebook 04, 81 visits since Nov 19, 50 of them on one day): Gamma-Poisson posteriors. The open ring is the naive ratio a dashboard would show.</sub></td>
<td width="50%"><img src="docs/img/keeper-wait-km.png" alt="Kaplan-Meier curve of how long proposals wait for the keeper, with pending proposals censored"><br><sub><b>Keeper waits</b> (notebook 05): Kaplan-Meier, with proposals still pending treated as censored.</sub></td>
</tr>
</table>

## Did the runway forecast hold up?

The first runway chart (Nov 29: median about 145 days, 90% range about 70 to 310) can now be checked. Notebook 06 rebuilds it from the data that existed on Nov 29 (median 143 days, 90% range 66 to 307, wallet $8.92, $0.068 a day) and lays the next 17 days on top.

<img src="docs/img/runway-backtest.png" alt="Three panels: the wallet so far on the Nov 29 forecast's fan; daily spend against the forecast's band, 15 of 17 days inside; and the runway then and now, 143 days then, 117 with all hours, 66 on the last 7 days">

- **What held.** Daily spend fell inside the forecast's 90% band on 15 of 17 days (90% range for that share: 71% to 97%; one day above, one below), and the wallet stayed inside its band every day: $7.56 against a median of $7.90 and a band of $6.65 to $8.45. Seventeen days say little about a 145-day claim.
- **What did not.** The forecast took the November pace as the pace. Murmel's calls a day went from 33 (Nov 18 to 29) to 14 (Nov 29 to Dec 3), 40 (Dec 4 to 10) and 58 (Dec 11 to 16); the cost per call stayed at about $0.002, and Sonnet calls a day went from 1.0 to 6.6. Spending is $0.12 to $0.13 a day now, so plain arithmetic gives about 55 to 60 days (the simulation on the last 7 days: median 66, 90% range 36 to 121). Today's pace sits at the forecast's 5th percentile, not outside it.
- **Whose runway.** Murmel's alone. The neighbour has a separate $5 wallet and did not exist on Nov 29; it adds about $0.08 a day to the keeper's bill. The spend rose around the day it was born, but these data cannot say whether that is a cause.
- **Top-ups.** None after Nov 17. Every ledger row since the forecast is a model call.
- **Not in the data.** The newest snapshot is Dec 16 04:17 Pacific, so a change made later that day (the reported doubling of the making limit) has not reached these numbers.

## Does memory recall feed itself?

If Murmel recalls a memory, the memory looks fresh, so it is more likely to be recalled again, and the same few memories could crowd out the rest. auto_ai's `scripts/recall-experiment.ts` ([PR #356](https://github.com/CameronGordonn/auto_ai/pull/356)) tests that on `world-2026-12-16_12-17-01.db` (Murmel): 200 simulated moments, 3 minutes apart, 8 memories recalled each time. It was run twice and the two runs were identical.

| variant | mean consecutive Jaccard | distinct recalled | top-10 share | mean relevance |
|---|---|---|---|---|
| (a) today: recency from last recall | 0.717 | 28 | 79.3% | 0.451 |
| (b) recency from creation | 0.648 | 41 | 73.1% | 0.478 |
| (c) + penalty 0.25 (last 5) | 0.263 | 57 | 56.5% | 0.448 |
| (c) + penalty 0.5 | 0.048 | 87 | 32.6% | 0.413 |
| control: recall never refreshes | 0.695 | 35 | 79.9% | 0.457 |

Consecutive Jaccard is the overlap between one recall and the next (1 = the same memories again). Top-10 share is the part of all recalls that went to the 10 most recalled memories.

- **Reading.** The refresh-on-recall channel adds only about 0.02 of overlap over the frozen control (0.717 against 0.695); recency from creation and a repeat penalty bring it down much more, the penalty at some cost in relevance.
- **What this cannot show.** The queries are scripted from past events, so this tests only the `last_accessed` channel. It does not test the behavioural loop (recalled memories, then thoughts, then the same goal, then the same query). A closed-loop run with the model is being built in auto_ai, and its results will follow here.
- **Range.** This is a deterministic replay on one database and one being, so there is no sampling range to give; the two identical runs show it is repeatable, not that it generalises.
- **Production baseline.** From Dec 17 the live system counts each recall's overlap with the previous one, per being and day. `marts.fct_recall_overlap_daily` holds the daily mean (0 = all different, 1 = the same again) and the number of recalls compared. It is empty until the first counters arrive, and it is the real-world number to set against 0.7 here.

**Closed loop on the real model** (auto_ai #366, 16 Dec 2026). The replay above can't see the behavioural loop, so the same three settings also ran live. That was 5 runs each, 17 moments per run, on Haiku in auto_ai's sandboxed eval island, for $0.20 in total:

| variant | recall overlap | distinct memories | goal changes | distinct places | journal novelty |
|---|---|---|---|---|---|
| today | 0.52 ± 0.07 | 24 ± 5 | 0.6 | 2.0 | 0.79 |
| never stamp | 0.43 ± 0.13 | 35 ± 4 | 1.0 | 2.8 | 0.87 |
| penalty 0.25 | 0.32 ± 0.02 | 36 ± 5 | 0.6 | 2.6 | 0.81 |

(Means ± the standard deviation across runs; no significance test is claimed at n = 5.)

Live, stamping memories as used matters more than in the replay (0.52 against 0.43), and both fixes recall about half again as many distinct memories. But over 17 moments neither changed goal changes, tool mix or novelty beyond run-to-run noise. More varied memories did not become more varied behaviour in the short run, which fits the loop living in the goal and the query. The Dec 14 to 16 loop lasted days, so whether a fix helps over days is still open. The daily recall-overlap mart is where that will show.

## How it's built

```mermaid
flowchart LR
  SNAP[("backup snapshots<br/>SQLite, ~/hamlet-backups/world-*.db")] -- "extract.py<br/>allowlisted columns only<br/>incremental, read-only" --> RAW["raw.*<br/>DuckDB, git-ignored"]
  RAW -- dbt --> STG["staging.*<br/>typed, Pacific time, renamed"]
  STG --> HIST["history.*<br/>scd_proposals · scd_artifacts"]
  STG --> MARTS["marts.*<br/>fct_daily · fct_model_calls · fct_moments<br/>fct_action_transitions · fct_reflection_stretches<br/>fct_funnel_daily · fct_listings<br/>fct_recall_overlap_daily · fct_recall_trial_daily"]
  HIST --> MARTS
  RAW --> MON["monitoring.schema_drift"]
  MARTS --> PY["analysis · rates · launch · survival · health<br/>(tested) + notebooks"]
  PY --> OUT["runway · break-even · spend · behaviour<br/>funnel · launch plan · waits"]
  PY --> PUB["public.py<br/>aggregate-only JSON"]
```

## Run it

```bash
uv sync
uv run murmel-analytics refresh      # extract new snapshots, dbt build (models + data tests), schema check, health note
uv run pytest                        # extractor, privacy, statistics and end-to-end tests
uv run ruff check . && uv run ruff format --check . && uv run mypy   # lint, formatting, types (CI runs these too)
uv run murmel-analytics funnel       # post-to-sale rates with 90% ranges (--since YYYY-MM-DD)
uv run murmel-analytics launch --day YYYY-MM-DD   # the pre-registered launch report (docs/launch-plan.md)
uv run murmel-analytics health       # the latest health note
uv run murmel-analytics trial-power  # what the recall trial's plan can detect (--from-run-in once 17-23 Dec are loaded)
uv run murmel-analytics trial-verdict   # the recall trial's P1, P2, guardrails and Ilo's measures (--interim after day 7)
uv run murmel-analytics docs         # dbt docs with the lineage graph, in transform/target/index.html
uv run murmel-analytics export-public   # aggregate-only JSON for the public page, in warehouse/public/
```

## The public page

"Murmel by the numbers" (a Claude artifact, private until shared) is drawn from `export-public`'s files: daily
counts, the funnel's ranges, the runway forecast, the launch plan's power check, approval waits, listings and
the health check replayed on the past. `public.py` is a second privacy boundary after the extractor: every
exported value must be a number, a boolean, an ISO date or a fixed label, or nothing is written. Each file carries
`public.py`'s own source in its `meta`, so the page shows how each number was made.

## Running by itself

- **After every backup pull.** auto_ai's `deploy/pull-backups.sh` runs `~/hamlet-backups/post-pull.sh` when a pull
  brings new snapshots. Link it once: `ln -s ~/repos/murmel-analytics/scripts/post-pull.sh ~/hamlet-backups/post-pull.sh`.
  It refreshes, logging to `warehouse/refresh.log`.
- **A health note on each refresh** (`health.py`, saved to `warehouse/health.md` with a history in
  `warehouse/health.log`):
  - activity drops: actions, works made, posts and model calls over the last 1–3 days against what the 14
    days before predict (quasi-Poisson; flagged when in the bottom 1% *and* under half the expected);
  - stale snapshots, proposals waiting over 48 hours for the keeper, a runway under 30 days, schema drift.

  Backtested on Nov 22–28, it raises nothing until Nov 28 ("posts: 2 over the last 3 days, against about 10
  expected"), the stall auto_ai #119 fixed. Set `MURMEL_NTFY_TOPIC` to get alerts (never notes) on a phone.
  The note describes; a quiet stretch can be Murmel's own choice.
- **On GitHub** (`.github/workflows/checks.yml`), on every push to main and every pull request: the tests (including
  dbt end to end on synthetic snapshots), then a warehouse built from `scripts/synthetic_backups.py`, with the
  dbt docs site uploaded as the `dbt-docs` artifact. No real data ever goes to GitHub.

To re-run the notebooks against fresh data:

```bash
uv run --group notebooks jupyter nbconvert --to notebook --execute --inplace notebooks/*.ipynb
```

Set `MURMEL_BACKUPS` or `MURMEL_WAREHOUSE` (or use `--backups`/`--warehouse`) to point elsewhere.

## Privacy

The extractor is the privacy boundary. No free text is loaded: no visitor chat or names, no social mentions, no notes, memories or the contents of works.
- Where text has structure we need, it becomes a label and the text is dropped. Murmel's action narration ("Murmel sets off for Glass Garden.") becomes `move`, classified only on the part before any quoted text.
- `tests/test_extract.py` plants private strings in a fake snapshot and checks that none appear anywhere in the warehouse, before or after dbt.

## How loading works

| Table | Strategy |
|---|---|
| `ledger`, `events` | append-only: rows with an id above the highest loaded |
| `artifacts`, `metrics`, `proposals`, `store_sales`, `social_posts` | replaced by the newest snapshot's state (a post's `link`, `status` and `asks` are allowlisted labels; its text is never loaded) |
| `memory_snapshots`, `follower_snapshots`, `proposal_versions`, `artifact_versions` | appended per snapshot: a history of how they change |

Each snapshot is recorded in `raw._loads` and never loaded twice, and an older snapshot is never applied after a newer one.
Snapshot file names are UTC (auto_ai `deploy/backup.mjs`); `snapshot_at` is converted to Pacific time like every other timestamp.

### Keeping history

A proposal's status and price, and a work's status, are overwritten in the live database. Each snapshot's
copy is kept in `raw.*_versions`, and `history.scd_proposals` / `history.scd_artifacts` collapse them into
versions with `valid_from`/`valid_to` (a type-2 slowly changing dimension). A change is known only to lie
between two snapshots, so each version also carries `changed_after`, the last snapshot that still showed
the old one.

Why not dbt's `snapshot`: it only records changes from the day it's switched on, and its tables live in the
warehouse, which is git-ignored and rebuilt from the backups at will. Building history from the backups
themselves means the whole past is there, and a rebuild never loses it.

## When auto_ai changes shape

auto_ai keeps growing, and the extractor only loads what it knows about. Each snapshot's shape is recorded
as names only: tables, columns, event types, event data keys, ledger kinds, metric families and kv keys.
`monitoring.schema_drift` compares it with the seed `expected_schema.csv`, and every refresh ends with what
changed:

```
schema: 2 change(s) from expected_schema.csv. Load them in extract.py or accept with `murmel-analytics schema --accept`:
  + event_key done  (first in world-2026-11-25_12-17-02.db)
  + event_key trigger  (first in world-2026-11-25_12-17-02.db)
```

That is what it would have said about reflection `trigger`/`done` (auto_ai #95) on Nov 25, two days before
they were found by hand. A warn-level dbt test reports the same thing, so a change never stops a refresh.
Once a change is loaded (or deliberately skipped), `murmel-analytics schema --accept` rewrites the seed, and
the diff to the seed shows up in review.

## Notebooks

| Notebook | Question | Method |
|---|---|---|
| `01_runway.ipynb` | When does the wallet run out, and what would stop the clock? | Monte Carlo with an hour-of-day bootstrap plus a log-normal pace term per simulated future; scenario table; break-even sales by price after store fees |
| `02_moments_and_behaviour.ipynb` | Where does the money go, and how varied are Murmel's days? | Spend attributed to each paid call's outcome (`fct_moments`); daily entropy of doings; back-and-forth detection; next-action probabilities |
| `03_cache_and_reflection.ipynb` | Would a different prompt-cache policy save money, do reflections follow activity, and how often does the cheap reflection tier run? | Replays real call times under each caching policy (`cache_prefix_cost`); before/after check of auto_ai #69; reflection stretches from `data.why` counts, with a minimum-actions floor (`reflections_with_floor`); which tier rule each stretch hit, from tool names (`fct_reflection_stretches`) |
| `04_funnel_and_launch.ipynb` | Where does the path from a post to a sale leak, and what can the launch post's analysis detect? | Gamma-Poisson posteriors per funnel stage (`rates.py`: zero events give the rule-of-three bound, not 0%); traffic needed to rule a rate out; simulated power of the pre-registered launch test; a dry run of the launch report |
| `05_history_and_time_to_sale.ipynb` | How long do proposals wait for the keeper, how long does a work take to be released, and what does "no sales yet" rule out? | Kaplan-Meier with pending proposals right-censored (`survival.py`); interval bounds from snapshot history; time to first sale as censored listing-days with a rate bound |
| `06_forecast_backtest.ipynb` | Did the Nov 29 runway forecast hold up, and why did the runway move? | The forecast rebuilt as of Nov 29 (`load_hourly_spend(until=...)`), compared per day with what followed (`backtest_forecast`), with a range on the share of days inside the band (`coverage_range`); spend by period; both beings' wallets side by side |
| `07_recall_trial.ipynb` | What did the recall penalty trial show? | The pre-registered analysis ([`docs/recall-trial-plan.md`](https://github.com/CameronGordonn/murmel-analytics/pull/15)), coded in `trial.py`: randomisation inference over every valid 14-day calendar, the three outcomes, guardrails, Ilo alongside, power. **Runs on simulated data until after 6 Jan.** |

The launch post is analysed against a plan written before it went out: [`docs/launch-plan.md`](docs/launch-plan.md).
The windows, bars and model are fixed in `launch.LaunchPlan`, and tested on simulated launches that lasted,
faded, didn't land, or are too small to call.

The notebooks only read the warehouse, so their outputs contain aggregates, never private text. They only
*forecast the present pace*: the uncertainty bands cover noise and pace, not Murmel deciding to live differently.

## Data tests

- unique and not-null keys;
- ledger kinds are known;
- model calls only ever take money out;
- each day's closing balance reconciles exactly with the ledger;
- every dollar of model spend belongs to exactly one moment;
- the funnel carries every visit, work open, buy click, sale and sent post exactly once;
- each proposal's and work's history ends at its state in the newest snapshot, with one current version;
- auto_ai's data has the shape in `expected_schema.csv` (a warning);
- every tool Murmel uses is in the `tool_activity` seed, a copy of `BY_TOOL` in auto_ai `brain/tally.ts` (a warning, so a new tool doesn't stop a refresh).

## Where findings go

When an analysis turns up something Murmel or its keeper should know, it becomes an issue in `auto_ai`, built there as a small TypeScript feature. Results feed back into the live system as code, never as data copied from this repo.

## Licence

[MIT](LICENSE). The notebooks' saved outputs and the charts in `docs/img/` are aggregates only.
