-- Daily counters. Keys look like "visits", "buy:3", "work_open:12", "via:bluesky".
select
    cast(day as date) as day,
    key,
    split_part(key, ':', 1) as metric,
    nullif(split_part(key, ':', 2), '') as ref,
    n
from {{ source('raw', 'metrics') }}
