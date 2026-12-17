-- Daily counters. Keys look like "visits", "buy:3", "work_open:12", "via:bluesky", and since the recall trial
-- (auto_ai #353/#368) with two colons: "recall_mode:<being>:<mode>" and "place_moments:<being>:<placeId>".
-- metric = before the first colon, ref = between the first and second, ref2 = everything after the second
-- (null when there is none), so a three-part key is not cut short at its second part.
select
    cast(day as date) as day,
    key,
    split_part(key, ':', 1) as metric,
    nullif(split_part(key, ':', 2), '') as ref,
    nullif(regexp_extract(key, '^[^:]*:[^:]*:(.*)$', 1), '') as ref2,
    n
from {{ source('raw', 'metrics') }}
