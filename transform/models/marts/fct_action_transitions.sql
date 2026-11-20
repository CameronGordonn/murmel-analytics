-- What Murmel does next, given what it just did: a first-order Markov chain over its doings.
-- Thoughts and arrivals are left out (an arrival always follows a move).
with steps as (
    select event_id, coalesce(action, event_type) as state
    from {{ ref('stg_events') }}
    where actor = 'agent' and event_type not in ('thought', 'arrived', 'born')
),

pairs as (
    select lag(state) over (order by event_id) as from_state, state as to_state
    from steps
)

select
    from_state,
    to_state,
    count(*) as n,
    count(*) / sum(count(*)) over (partition by from_state) as p
from pairs
where from_state is not null
group by 1, 2
order by from_state, n desc
