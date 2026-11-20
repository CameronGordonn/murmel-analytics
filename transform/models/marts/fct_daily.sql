-- One row per Pacific day from the wallet's first entry to its latest: money, activity and visitors.
with bounds as (
    select cast(min(at_local) as date) as first_day, cast(max(at_local) as date) as last_day
    from {{ ref('stg_ledger') }}
),

spine as (
    select cast(unnest(generate_series(first_day, last_day, interval 1 day)) as date) as day
    from bounds
),

money as (
    select
        cast(at_local as date) as day,
        sum(case when kind = 'compute' then -amount_usd else 0 end) as spent_usd,
        sum(case when kind in ('income', 'refund') then amount_usd else 0 end) as earned_usd,
        sum(case when kind = 'support' then amount_usd else 0 end) as support_usd,
        count(*) filter (where kind = 'compute') as model_calls,
        sum(amount_usd) as net_change_usd
    from {{ ref('stg_ledger') }}
    group by 1
),

activity as (
    select
        cast(at_local as date) as day,
        count(*) filter (where event_type = 'thought') as thoughts,
        count(*) filter (where event_type = 'action') as actions,
        count(*) filter (where event_type = 'slept') as sleeps
    from {{ ref('stg_events') }}
    group by 1
),

works as (
    select cast(made_at_local as date) as day, count(*) as works_made
    from {{ ref('stg_artifacts') }}
    group by 1
),

visitors as (
    select
        day,
        sum(n) filter (where metric = 'visits') as visits,
        sum(n) filter (where metric = 'chat') as chats,
        sum(n) filter (where metric = 'work_open') as work_opens,
        sum(n) filter (where metric = 'buy') as shop_clicks,
        sum(n) filter (where metric = 'donate') as donate_clicks
    from {{ ref('stg_metrics') }}
    group by 1
)

select
    spine.day,
    coalesce(money.spent_usd, 0) as spent_usd,
    coalesce(money.earned_usd, 0) as earned_usd,
    coalesce(money.support_usd, 0) as support_usd,
    coalesce(money.model_calls, 0) as model_calls,
    sum(coalesce(money.net_change_usd, 0)) over (order by spine.day) as balance_end_usd,
    coalesce(activity.thoughts, 0) as thoughts,
    coalesce(activity.actions, 0) as actions,
    coalesce(activity.sleeps, 0) as sleeps,
    coalesce(works.works_made, 0) as works_made,
    coalesce(visitors.visits, 0) as visits,
    coalesce(visitors.chats, 0) as chats,
    coalesce(visitors.work_opens, 0) as work_opens,
    coalesce(visitors.shop_clicks, 0) as shop_clicks,
    coalesce(visitors.donate_clicks, 0) as donate_clicks
from spine
left join money using (day)
left join activity using (day)
left join works using (day)
left join visitors using (day)
order by spine.day
