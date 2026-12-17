-- One row per Pacific day and being: how much each recall of memories overlapped the one before it.
-- auto_ai #353/#356 counts two daily keys per being: `recall_overlap_milli:<being>` (the sum of each recall's
-- overlap with the previous one, in thousandths) and `recall_overlap_n:<being>` (how many recalls were compared).
-- The mean overlap is milli / n / 1000: 0 = every recall brought different memories, 1 = the same ones again.
-- The counters start on 2026-12-16/17, so before then (and for any being without them) there are no rows.
with parts as (
    select
        day,
        ref as being,
        sum(n) filter (where metric = 'recall_overlap_milli') as overlap_milli,
        sum(n) filter (where metric = 'recall_overlap_n') as recalls_compared
    from {{ ref('stg_metrics') }}
    where metric in ('recall_overlap_milli', 'recall_overlap_n') and ref is not null
    group by 1, 2
)

select
    day,
    being,
    cast(overlap_milli as bigint) as overlap_milli,
    cast(recalls_compared as bigint) as recalls_compared,
    overlap_milli / nullif(recalls_compared, 0) / 1000.0 as mean_overlap
from parts
order by day, being
