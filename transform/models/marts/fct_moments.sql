-- One row per paid model call (a "moment"), with what Murmel did before the next paid call.
-- Thought events aren't one per call (a thought is only recorded when Murmel says something),
-- so the call itself defines the moment and owns every agent doing until the next call.
{% set making = ['make_art', 'photograph', 'write', 'write_code', 'compose', 'exhibit', 'take_down', 'post_social',
                 'propose_release', 'propose_collection', 'leave_note', 'name_thing', 'request_ability', 'request_build'] %}

with calls as (
    select
        ledger_id, at_local, model, mode, cost_usd,
        lead(at_local) over (order by ledger_id) as next_at
    from {{ ref('fct_model_calls') }}
),

doings as (
    select event_id, at_local, event_type, coalesce(action, event_type) as doing, tool, is_reflection
    from {{ ref('stg_events') }}
    where actor = 'agent' and event_type not in ('arrived', 'born')
),

per_call as (
    select
        c.ledger_id,
        bool_or(d.is_reflection) as is_reflection,
        count(*) filter (where d.event_type <> 'thought') as n_doings,
        list(d.doing order by d.event_id) filter (where d.event_type <> 'thought') as doing_list,
        -- The tools behind those doings; empty before auto_ai #70 started recording them.
        list(d.tool order by d.event_id) filter (where d.tool is not null) as tool_list
    from calls as c
    join doings as d
        on d.at_local >= c.at_local and (c.next_at is null or d.at_local < c.next_at)
    group by 1
)

select
    c.ledger_id,
    c.at_local,
    cast(c.at_local as date) as day,
    c.model,
    c.mode,
    c.cost_usd,
    coalesce(p.is_reflection, false) as is_reflection,
    coalesce(p.n_doings, 0) as n_doings,
    coalesce(p.doing_list, []) as doing_list,
    coalesce(p.tool_list, []) as tool_list,
    case
        when coalesce(p.is_reflection, false) then 'reflect'
        when coalesce(p.n_doings, 0) = 0 then 'nothing'
        when list_has_any(p.doing_list, {{ making }}) then 'make_or_share'
        when list_contains(p.doing_list, 'move') then 'move'
        when list_contains(p.doing_list, 'slept') then 'sleep'
        else 'other'
    end as outcome
from calls as c
left join per_call as p using (ledger_id)
order by c.ledger_id
