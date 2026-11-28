-- One row per tiered reflection, with what Murmel did in the stretch since the previous one.
-- `reflect_*` are the tally counts the brain used to pick the model (auto_ai `reflectModeFor`). Tool events
-- (recorded since auto_ai #70) show which activities those counts came from, so we can see which rule
-- sent a stretch to the bigger model. The weekly look-back resets the tally too, so it ends a stretch,
-- but it has its own schedule and model and isn't a row here.
with all_reflections as (
    select
        event_id,
        at_local,
        reflect_tier,
        reflect_moments,
        reflect_idle,
        reflect_actions,
        reflect_kinds,
        reflect_making,
        reflect_people,
        reflect_trigger,
        reflect_done,
        lag(event_id) over (order by event_id) as prev_event_id
    from {{ ref('stg_events') }}
    where reflect_tier is not null
),

reflections as (
    select * from all_reflections where reflect_tier <> 'weekly look-back'
),

first_tool as (
    select min(event_id) as event_id from {{ ref('stg_events') }} where tool is not null
),

tool_events as (
    select e.event_id, e.tool, coalesce(a.activity, 'unmapped') as activity
    from {{ ref('stg_events') }} as e
    left join {{ ref('tool_activity') }} as a using (tool)
    where e.tool is not null
),

per_stretch as (
    select
        r.event_id,
        count(t.event_id) as tool_events,
        count(*) filter (where t.activity = 'making') as tool_making,
        count(*) filter (where t.activity = 'people') as tool_people,
        count(*) filter (where t.tool = 'post_update') as tool_posts,
        count(distinct t.activity) filter (where t.activity is not null) as tool_kinds
    from reflections as r
    left join tool_events as t
        on t.event_id < r.event_id and (r.prev_event_id is null or t.event_id > r.prev_event_id)
    group by 1
)

select
    r.event_id,
    r.at_local,
    cast(r.at_local as date) as day,
    r.reflect_tier,
    r.reflect_moments,
    r.reflect_idle,
    r.reflect_actions,
    r.reflect_kinds,
    r.reflect_making,
    r.reflect_people,
    -- What started it and the actions done since the last reflection (auto_ai #79; null before it).
    r.reflect_trigger,
    r.reflect_done,
    -- Tools are only trustworthy when the whole stretch came after tool names were recorded.
    r.prev_event_id is not null and r.prev_event_id >= (select event_id from first_tool) as tools_recorded,
    p.tool_events,
    p.tool_making,
    p.tool_people,
    p.tool_posts,
    p.tool_kinds,
    -- Which rule of reflectModeFor put a 'varied' stretch on the bigger model, in the order it checks.
    -- `people` there also counts visitors who came by, which no tool records, hence 'people_or_visitors'.
    case
        when r.reflect_tier <> 'varied' then null
        when r.reflect_making > 0 then 'making'
        when r.reflect_people > 0 and r.prev_event_id >= (select event_id from first_tool)
             and p.tool_people > 0 and p.tool_people = p.tool_posts then 'posts_only'
        when r.reflect_people > 0 then 'people_or_visitors'
        else 'four_kinds'
    end as varied_by
from reflections as r
join per_stretch as p using (event_id)
order by r.event_id
