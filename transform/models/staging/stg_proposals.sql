-- Murmel's release proposals as they stand in the newest snapshot. `external_id` is the store's product id,
-- which is how a sale finds its listing.
select
    id as proposal_id,
    {{ local_ts('at_ms') }} as proposed_at,
    artifact_id,
    channel,
    kind,
    price_usd,
    pwyw,
    status,
    {{ local_ts('decided_at_ms') }} as decided_at,
    {{ local_ts('repriced_at_ms') }} as repriced_at,
    external_id
from {{ source('raw', 'proposals') }}
