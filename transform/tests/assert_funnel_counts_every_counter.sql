-- The funnel must carry every visit, click and sale, and every post that went out, exactly once.
with funnel as (
    select sum(visits) as visits, sum(work_opens) as work_opens, sum(buy_clicks) as buy_clicks, sum(sales) as sales, sum(posts_sent) as posts
    from {{ ref('fct_funnel_daily') }}
),
src as (
    select
        (select coalesce(sum(n), 0) from {{ ref('stg_metrics') }} where metric = 'visits') as visits,
        (select coalesce(sum(n), 0) from {{ ref('stg_metrics') }} where metric = 'work_open') as work_opens,
        (select coalesce(sum(n), 0) from {{ ref('stg_metrics') }} where metric = 'buy') as buy_clicks,
        (select count(*) from {{ ref('stg_store_sales') }} where not reversed) as sales,
        (select count(*) from {{ ref('stg_social_posts') }} where went_out) as posts
)
select * from funnel, src
where funnel.visits != src.visits or funnel.work_opens != src.work_opens or funnel.buy_clicks != src.buy_clicks
   or funnel.sales != src.sales or funnel.posts != src.posts
