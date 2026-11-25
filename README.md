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
marts.*      fct_daily · fct_model_calls · fct_moments · fct_action_transitions · fct_reflection_stretches
        │  analysis.py (tested) + notebooks/
        ▼
runway forecast · break-even · where the money goes · behaviour
```

## Run it

```bash
uv sync
uv run murmel-analytics refresh      # extract new snapshots, then dbt build (models + data tests)
uv run pytest                        # extractor, privacy and end-to-end tests
```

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
| `artifacts`, `metrics`, `proposals`, `store_sales`, `social_posts` | replaced by the newest snapshot's state |
| `memory_snapshots`, `follower_snapshots` | appended per snapshot: a history of how they change |

Each snapshot is recorded in `raw._loads` and never loaded twice, and an older snapshot is never applied after a newer one.

## Notebooks

| Notebook | Question | Method |
|---|---|---|
| `01_runway.ipynb` | When does the wallet run out, and what would stop the clock? | Monte Carlo with an hour-of-day bootstrap plus a log-normal pace term per simulated future; scenario table; break-even sales by price after store fees |
| `02_moments_and_behaviour.ipynb` | Where does the money go, and how varied are Murmel's days? | Spend attributed to each paid call's outcome (`fct_moments`); daily entropy of doings; back-and-forth detection; next-action probabilities |
| `03_cache_and_reflection.ipynb` | Would a different prompt-cache policy save money, do reflections follow activity, and how often does the cheap reflection tier run? | Replays real call times under each caching policy (`cache_prefix_cost`); before/after check of auto_ai #69; reflection stretches from `data.why` counts, with a minimum-actions floor (`reflections_with_floor`); which tier rule each stretch hit, from tool names (`fct_reflection_stretches`) |

The notebooks only read the warehouse, so their outputs contain aggregates, never private text. They only
*forecast the present pace*: the uncertainty bands cover noise and pace, not Murmel deciding to live differently.

## Data tests

- unique and not-null keys;
- ledger kinds are known;
- model calls only ever take money out;
- each day's closing balance reconciles exactly with the ledger;
- every dollar of model spend belongs to exactly one moment;
- every tool Murmel uses is in the `tool_activity` seed, a copy of `BY_TOOL` in auto_ai `brain/tally.ts` (a warning, so a new tool doesn't stop a refresh).

## Where findings go

When an analysis turns up something Murmel or its keeper should know, it becomes an issue in `auto_ai`, built there as a small TypeScript feature. Results feed back into the live system as code, never as data copied from this repo.
