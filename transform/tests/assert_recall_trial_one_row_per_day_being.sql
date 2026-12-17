-- One row per day and being, and a day's mode is set only when exactly one mode ran. Returns violations.
select day, being, count(*) as n
from {{ ref('fct_recall_trial_daily') }}
group by 1, 2
having count(*) > 1
union all
select day, being, 1
from {{ ref('fct_recall_trial_daily') }}
where (modes_seen = 1) != (mode is not null)
   or (excluded_reason = 'both_modes') != (modes_seen >= 2)
