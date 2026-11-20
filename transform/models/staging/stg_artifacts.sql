select
    id as artifact_id,
    {{ local_ts('at_ms') }} as made_at_local,
    kind,
    status,
    exhibit_slot is not null as is_exhibited
from {{ source('raw', 'artifacts') }}
