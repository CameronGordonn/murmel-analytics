-- One row per Pacific day, the stages from a post to a sale. The stages are separate daily counters
-- (auto_ai metrics), not one visitor followed through, so a later stage can exceed an earlier one on a day.
--   posts_to_island → arrivals_from_posts (via:bluesky, via:mastodon) → visits → studio_opens → work_opens → buy_clicks → sales
-- `keeper_excluded`: from this day on the keeper's own devices aren't counted (auto_ai #88).
-- `is_complete`: the newest snapshot was taken after this day ended.
with bounds as (
    select
        least(
            (select min(day) from {{ ref('stg_metrics') }}),
            (select cast(min(at_local) as date) from {{ ref('stg_social_posts') }})
        ) as first_day,
        (select cast(max(snapshot_at) as date) from {{ source('raw', '_loads') }}) as last_day
),

spine as (
    select cast(unnest(generate_series(first_day, last_day, interval 1 day)) as date) as day
    from bounds
),

posts as (
    select
        cast(at_local as date) as day,
        count(*) as posts_sent,
        count(*) filter (where link = 'world') as posts_to_island,
        count(*) filter (where link = 'shop') as posts_to_shop,
        count(*) filter (where link = 'tip_jar') as posts_to_tip_jar,
        count(*) filter (where asks) as posts_asking
    from {{ ref('stg_social_posts') }}
    where went_out
    group by 1
),

counters as (
    select
        day,
        cast(sum(n) filter (where key in ('via:bluesky', 'via:mastodon')) as bigint) as arrivals_from_posts,
        cast(sum(n) filter (where key in ('via:hn', 'via:reddit', 'via:launch')) as bigint) as arrivals_from_launch,
        cast(sum(n) filter (where metric = 'via') as bigint) as arrivals_tagged,
        cast(sum(n) filter (where metric = 'visits') as bigint) as visits,
        cast(sum(n) filter (where metric = 'studio_open') as bigint) as studio_opens,
        cast(sum(n) filter (where metric = 'work_open') as bigint) as work_opens,
        cast(sum(n) filter (where metric = 'buy') as bigint) as buy_clicks,
        cast(sum(n) filter (where metric = 'donate') as bigint) as donate_clicks,
        cast(sum(n) filter (where metric = 'chat') as bigint) as chats,
        -- auto_ai #243 (deployed 2026-12-11): a browser that couldn't show the 3D island got the plain page.
        cast(sum(n) filter (where metric = 'no_3d') as bigint) as no_3d,
        -- auto_ai #244: a person followed a shop or tip-jar link in one of its posts (the island's /go/ redirect).
        cast(sum(n) filter (where metric = 'shop_via') as bigint) as shop_clicks_from_posts
    from {{ ref('stg_metrics') }}
    group by 1
),

sales as (
    select cast(at_local as date) as day, count(*) as sales, sum(net_usd) as sales_net_usd
    from {{ ref('stg_store_sales') }}
    where not reversed
    group by 1
),

-- Each platform's latest count seen by the end of each day, carried forward, then summed.
follower_days as (
    select spine.day, f.platform, arg_max(f.followers, f.checked_at_local) as followers
    from spine
    join {{ ref('stg_follower_snapshots') }} as f on cast(f.checked_at_local as date) <= spine.day
    group by 1, 2
),

followers as (
    select day, cast(sum(followers) as bigint) as followers from follower_days group by 1
)

select
    spine.day,
    spine.day >= cast('{{ var("keeper_excluded_from") }}' as date) as keeper_excluded,
    spine.day < (select last_day from bounds) as is_complete,
    coalesce(posts.posts_sent, 0) as posts_sent,
    coalesce(posts.posts_to_island, 0) as posts_to_island,
    coalesce(posts.posts_to_shop, 0) as posts_to_shop,
    coalesce(posts.posts_to_tip_jar, 0) as posts_to_tip_jar,
    coalesce(posts.posts_asking, 0) as posts_asking,
    coalesce(counters.arrivals_from_posts, 0) as arrivals_from_posts,
    coalesce(counters.arrivals_from_launch, 0) as arrivals_from_launch,
    coalesce(counters.arrivals_tagged, 0) as arrivals_tagged,
    coalesce(counters.visits, 0) as visits,
    coalesce(counters.studio_opens, 0) as studio_opens,
    coalesce(counters.work_opens, 0) as work_opens,
    coalesce(counters.buy_clicks, 0) as buy_clicks,
    coalesce(counters.donate_clicks, 0) as donate_clicks,
    coalesce(counters.chats, 0) as chats,
    coalesce(counters.no_3d, 0) as no_3d,
    coalesce(counters.shop_clicks_from_posts, 0) as shop_clicks_from_posts,
    coalesce(sales.sales, 0) as sales,
    coalesce(sales.sales_net_usd, 0) as sales_net_usd,
    followers.followers
from spine
left join posts using (day)
left join counters using (day)
left join sales using (day)
left join followers using (day)
order by spine.day
