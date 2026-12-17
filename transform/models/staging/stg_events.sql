select
    id as event_id,
    {{ local_ts('at_ms') }} as at_local,
    type as event_type,
    actor,
    action,
    mode,
    model,
    location_id,
    minutes,
    artifact_id,
    artifact_kind,
    is_photograph,
    is_exhibit,
    coalesce(is_reflection, false) as is_reflection,
    tool,
    reflect_tier,
    reflect_moments,
    reflect_idle,
    reflect_actions,
    reflect_kinds,
    reflect_making,
    reflect_people,
    reflect_trigger,
    reflect_done,
    coalesce(being, 'murmel') as being
from {{ source('raw', 'events') }}
-- One being's rows (auto_ai #186/#187): Murmel's unless `--vars '{being: neighbour}'` asks for another.
where coalesce(being, 'murmel') = '{{ var("being") }}'
