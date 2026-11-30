-- Each proposal's states over time (a type-2 slowly changing dimension), rebuilt from every backup snapshot.
-- A version starts at the first snapshot that saw it and ends at the first snapshot that saw something else,
-- so a change happened somewhere in between: `changed_after` is the last snapshot still showing the old version.
-- (dbt's own snapshots only record changes from the day they're switched on, and are lost when the
-- warehouse is rebuilt; this is rebuilt from the backups, so the whole past is kept.)
with versions as (
    select
        snapshot_at, id as proposal_id, status, price_usd, pwyw,
        lag(snapshot_at) over w as prev_snapshot_at,
        coalesce(
            status is distinct from lag(status) over w
            or price_usd is distinct from lag(price_usd) over w
            or pwyw is distinct from lag(pwyw) over w,
            true
        ) as changed
    from {{ source('raw', 'proposal_versions') }}
    window w as (partition by id order by snapshot_at)
),

numbered as (
    select *, sum(case when changed then 1 else 0 end) over (partition by proposal_id order by snapshot_at) as version
    from versions
),

grouped as (
    select
        proposal_id, version,
        any_value(status) as status, any_value(price_usd) as price_usd, any_value(pwyw) as pwyw,
        min(snapshot_at) as valid_from,
        first(prev_snapshot_at order by snapshot_at) as changed_after,
        max(snapshot_at) as last_seen
    from numbered
    group by 1, 2
)

select
    *,
    lead(valid_from) over (partition by proposal_id order by version) as valid_to,
    lead(valid_from) over (partition by proposal_id order by version) is null as is_current
from grouped
