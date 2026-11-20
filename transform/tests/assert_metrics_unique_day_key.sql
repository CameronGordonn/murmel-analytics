select day, key, count(*) as n
from {{ ref('stg_metrics') }}
group by 1, 2
having count(*) > 1
