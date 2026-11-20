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
    coalesce(is_reflection, false) as is_reflection
from {{ source('raw', 'events') }}
