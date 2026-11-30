-- What differs between auto_ai's data and the shape this repo expects (seed expected_schema).
-- 'new': a table, column, event type, event data key, ledger kind, metric family or kv key not in the seed.
-- 'missing': a table or column in the seed that the newest snapshot no longer has.
-- Tables and columns are judged on the newest snapshot; the rest on every snapshot loaded (keys are sparse).
with newest as (select max(snapshot_at) as at from {{ source('raw', '_schema_seen') }}),

seen as (
    select category, name, min(file) as first_file, max(snapshot_at) as last_at
    from {{ source('raw', '_schema_seen') }}
    group by 1, 2
),

current as (
    select seen.* from seen, newest
    where seen.category not in ('table', 'column') or seen.last_at = newest.at
),

expected as (select category, name from {{ ref('expected_schema') }})

select 'new' as change, c.category, c.name, c.first_file
from current as c
where not exists (select 1 from expected as e where e.category = c.category and e.name = c.name)

union all

select 'missing' as change, e.category, e.name, null as first_file
from expected as e
where e.category in ('table', 'column')
  and not exists (select 1 from current as c where c.category = e.category and c.name = e.name)
