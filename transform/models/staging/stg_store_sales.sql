-- Gumroad sales as polled by auto_ai. No buyer details are loaded.
select
    id as sale_id,
    {{ local_ts('at_ms') }} as at_local,
    product_id,
    net_usd,
    reversed
from {{ source('raw', 'store_sales') }}
