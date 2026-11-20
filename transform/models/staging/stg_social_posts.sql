select
    id as post_id,
    {{ local_ts('at_ms') }} as at_local,
    platform,
    kind,
    artifact_id,
    is_reply
from {{ source('raw', 'social_posts') }}
