# murmel-analytics

A local data warehouse and analysis of [Murmel](https://murmel.vps.webdock.cloud), an autonomous AI being that lives on a small island, makes art, and pays for its own thinking.

The live system ([auto_ai](https://github.com/CameronGordonn/auto_ai)) writes everything it does to SQLite. Daily backups of that database are copied to a laptop. This repo turns those snapshots into a DuckDB warehouse with tested dbt models, for questions about cost, behaviour and audience.

It never touches the live server and costs nothing to run.

```
backup snapshots (SQLite, ~/hamlet-backups/world-*.db)
        │  extract.py: allowlisted columns only, incremental, read-only
        ▼
raw.*        DuckDB (warehouse/murmel.duckdb, git-ignored)
        │  dbt
        ▼
staging.*    typed, Pacific-time, renamed
history.*    scd_proposals · scd_artifacts (every version, rebuilt from all snapshots)
marts.*      fct_daily · fct_model_calls · fct_moments · fct_action_transitions · fct_reflection_stretches · fct_funnel_daily · fct_listings
        │  analysis.py · rates.py · launch.py · survival.py (tested) + notebooks/
        ▼
runway forecast · break-even · where the money goes · behaviour · post-to-sale funnel · launch plan · waits and time to first sale
```

## Run it

```bash
uv sync
uv run murmel-analytics refresh      # extract new snapshots, dbt build (models + data tests), schema check, health note
uv run pytest                        # extractor, privacy, statistics and end-to-end tests
uv run murmel-analytics funnel       # post-to-sale rates with 90% ranges (--since YYYY-MM-DD)
uv run murmel-analytics launch --day YYYY-MM-DD   # the pre-registered launch report (docs/launch-plan.md)
uv run murmel-analytics health       # the latest health note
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
