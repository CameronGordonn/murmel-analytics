-- Follower counts per platform, as each snapshot saw them.
select
    snapshot_at,
    platform,
    {{ local_ts('checked_at') }} as checked_at_local,
    followers
from {{ source('raw', 'follower_snapshots') }}
