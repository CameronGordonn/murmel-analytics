select
    snapshot_at,
    id as memory_id,
    {{ local_ts('at_ms') }} as formed_at_local,
    kind,
    importance,
    {{ local_ts('last_accessed_ms') }} as last_accessed_local
from {{ source('raw', 'memory_snapshots') }}
