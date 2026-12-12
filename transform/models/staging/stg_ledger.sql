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
    tokens_cache_write,
    coalesce(being, 'murmel') as being
from {{ source('raw', 'ledger') }}
-- One being's rows (auto_ai #186/#187): Murmel's unless `--vars '{being: neighbour}'` asks for another.
where coalesce(being, 'murmel') = '{{ var("being") }}'
