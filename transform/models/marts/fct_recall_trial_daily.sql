-- One row per Pacific day and being for the recall penalty trial (docs/recall-trial-plan.md): every measure the
-- plan names, from the daily counters, and whether the day counts. Counters only exist once incremented, so a
-- missing one is zero. The being is the second part of each key, so Ilo's rows sit beside Murmel's and are never mixed.
--   recall_overlap_milli / recall_overlap_n : P1, the mean overlap between consecutive recalls
--   goal_changes                            : P2, per 100 recalls compared
--   moves, place_moments:<being>:<place>    : secondary measures
--   recall_mode:<being>:<mode>              : what ran that day (written only while a trial is set); never assumed from the calendar
-- Exclusions (fixed in the plan before day 1): both modes seen the same day (a restart across midnight), or fewer
-- than 20 recalls (the being slept or the server was down). A day with no mode counter has mode null (no trial running).
with parts as (
    select
        day,
        ref as being,
        cast(sum(n) filter (where metric = 'recall_overlap_milli') as bigint) as overlap_milli,
        cast(sum(n) filter (where metric = 'recall_overlap_n') as bigint) as recalls_compared,
        coalesce(cast(sum(n) filter (where metric = 'goal_changes') as bigint), 0) as goal_changes,
        coalesce(cast(sum(n) filter (where metric = 'moves') as bigint), 0) as moves,
        cast(count(distinct ref2) filter (where metric = 'place_moments' and n > 0) as bigint) as distinct_places,
        cast(count(distinct ref2) filter (where metric = 'recall_mode' and n > 0) as bigint) as modes_seen,
        min(ref2) filter (where metric = 'recall_mode' and n > 0) as one_mode
    from {{ ref('stg_metrics') }}
    where ref is not null
      and metric in ('recall_overlap_milli', 'recall_overlap_n', 'goal_changes', 'moves', 'place_moments', 'recall_mode')
    group by 1, 2
)

select
    day,
    being,
    overlap_milli,
    recalls_compared,
    overlap_milli / nullif(recalls_compared, 0) / 1000.0 as mean_overlap,
    goal_changes,
    goal_changes * 100.0 / nullif(recalls_compared, 0) as goal_changes_per_100,
    moves,
    moves * 100.0 / nullif(recalls_compared, 0) as moves_per_100,
    distinct_places,
    modes_seen,
    case when modes_seen = 1 then one_mode end as mode,
    case
        when modes_seen >= 2 then 'both_modes'
        when coalesce(recalls_compared, 0) < 20 then 'under_20_recalls'
    end as excluded_reason
from parts
order by day, being
