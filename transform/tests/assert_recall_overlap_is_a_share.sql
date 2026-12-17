-- A recall's overlap with the one before is a share of its memories, so the mean lies between 0 and 1. Returns violations.
select * from {{ ref('fct_recall_overlap_daily') }}
where mean_overlap < 0 or mean_overlap > 1
