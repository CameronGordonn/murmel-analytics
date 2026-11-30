-- One row per release proposal: how long it waited for the keeper, what happened to its price, and, for
-- listings in the shop, how long it has been for sale and whether it has sold. A listing that hasn't sold
-- yet is right-censored at the newest snapshot: "not yet", not "never".
with newest as (select max(snapshot_at) as at from {{ source('raw', '_loads') }}),

prices as (
    select
        proposal_id,
        arg_min(price_usd, version) as first_price_usd,
        count(distinct price_usd) - 1 as price_changes,
        count(*) as versions
    from {{ ref('scd_proposals') }}
    group by 1
),

sales as (
    select product_id, min(at_local) as first_sale_at, count(*) as sales, sum(net_usd) as net_usd
    from {{ ref('stg_store_sales') }}
    where not reversed
    group by 1
)

select
    p.proposal_id,
    p.artifact_id,
    p.channel,
    p.kind,
    p.status,
    p.proposed_at,
    p.decided_at,
    -- Waiting for the keeper: done when decided, otherwise still waiting at the newest snapshot (censored).
    date_diff('minute', p.proposed_at, coalesce(p.decided_at, newest.at)) / 60.0 as wait_hours,
    p.decided_at is not null as wait_ended,
    coalesce(prices.first_price_usd, p.price_usd) as first_price_usd,
    p.price_usd,
    p.pwyw,
    coalesce(prices.price_changes, 0) as price_changes,
    p.repriced_at,
    -- In the shop: from publishing to the first sale, or to the newest snapshot if none yet.
    p.status = 'published' and p.channel = 'shop' as listed,
    case when p.status = 'published' and p.channel = 'shop'
        then date_diff('minute', p.decided_at, coalesce(sales.first_sale_at, newest.at)) / 1440.0 end as listed_days,
    sales.first_sale_at is not null as sold,
    sales.first_sale_at,
    coalesce(sales.sales, 0) as sales,
    coalesce(sales.net_usd, 0) as net_usd
from {{ ref('stg_proposals') }} as p
cross join newest
left join prices using (proposal_id)
left join sales on sales.product_id = p.external_id
