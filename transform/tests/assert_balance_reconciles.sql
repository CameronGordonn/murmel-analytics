-- The last day's closing balance must equal the sum of every ledger entry.
with last_day as (select balance_end_usd from {{ ref('fct_daily') }} order by day desc limit 1),
ledger as (select sum(amount_usd) as total from {{ ref('stg_ledger') }})
select * from last_day, ledger where abs(balance_end_usd - total) > 1e-9
