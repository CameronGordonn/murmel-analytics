-- Each work's status (draft, proposed, released ...) and exhibit slot over time, rebuilt from every snapshot.
-- Same shape as scd_proposals: a change happened between `changed_after` and `valid_from`.
with versions as (
    select
        snapshot_at, id as artifact_id, status, exhibit_slot,
        lag(snapshot_at) over w as prev_snapshot_at,
        coalesce(status is distinct from lag(status) over w or exhibit_slot is distinct from lag(exhibit_slot) over w, true) as changed
    from {{ source('raw', 'artifact_versions') }}
    window w as (partition by id order by snapshot_at)
),

numbered as (
    select *, sum(case when changed then 1 else 0 end) over (partition by artifact_id order by snapshot_at) as version
    from versions
),

grouped as (
    select
        artifact_id, version,
        any_value(status) as status, any_value(exhibit_slot) as exhibit_slot,
        min(snapshot_at) as valid_from,
        first(prev_snapshot_at order by snapshot_at) as changed_after,
        max(snapshot_at) as last_seen
    from numbered
    group by 1, 2
)

select
    *,
    lead(valid_from) over (partition by artifact_id order by version) as valid_to,
    lead(valid_from) over (partition by artifact_id order by version) is null as is_current
from grouped
