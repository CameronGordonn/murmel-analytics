select
    id as artifact_id,
    {{ local_ts('at_ms') }} as made_at_local,
    kind,
    status,
    exhibit_slot is not null as is_exhibited,
    coalesce(being, 'murmel') as being
from {{ source('raw', 'artifacts') }}
-- One being's rows (auto_ai #186/#187): Murmel's unless `--vars '{being: neighbour}'` asks for another.
where coalesce(being, 'murmel') = '{{ var("being") }}'
