select
    id as ledger_id,
    {{ local_ts('at_ms') }} as at_local,
    kind,
    amount as amount_usd,
    model,
    mode,
    tokens_in,
    tokens_out,
    tokens_cache_read,
    tokens_cache_write
from {{ source('raw', 'ledger') }}
