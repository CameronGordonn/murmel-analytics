-- One row per paid model call: what it cost, which model and thinking mode, and how much of the prompt was cached.
select
    ledger_id,
    at_local,
    cast(at_local as date) as day,
    model,
    mode,
    -amount_usd as cost_usd,
    tokens_in,
    tokens_out,
    tokens_cache_read,
    tokens_cache_write,
    coalesce(tokens_in, 0) + coalesce(tokens_cache_read, 0) + coalesce(tokens_cache_write, 0) as prompt_tokens,
    case when prompt_tokens > 0 then coalesce(tokens_cache_read, 0) / prompt_tokens end as cache_read_share
from {{ ref('stg_ledger') }}
where kind = 'compute'
