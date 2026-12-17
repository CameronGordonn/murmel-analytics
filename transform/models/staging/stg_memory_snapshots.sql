select
    snapshot_at,
    id as memory_id,
    {{ local_ts('at_ms') }} as formed_at_local,
    kind,
    importance,
    {{ local_ts('last_accessed_ms') }} as last_accessed_local,
    coalesce(being, 'murmel') as being
from {{ source('raw', 'memory_snapshots') }}
-- One being's rows (auto_ai #186/#187): Murmel's unless `--vars '{being: neighbour}'` asks for another.
where coalesce(being, 'murmel') = '{{ var("being") }}'
