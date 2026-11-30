-- Murmel's own posts and replies. `link` is what a post pointed to (world = the island, carrying ?via=;
-- shop and tip_jar go straight to the store, so their visits can't be counted). Status is null on snapshots
-- older than the column.
select
    id as post_id,
    {{ local_ts('at_ms') }} as at_local,
    platform,
    kind,
    artifact_id,
    is_reply,
    coalesce(link, 'none') as link,
    status,
    coalesce(asks, false) as asks,
    kind = 'post' and coalesce(status, 'posted') in ('posted', 'deleted') as went_out
from {{ source('raw', 'social_posts') }}
