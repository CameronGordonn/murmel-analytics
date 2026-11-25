-- A tool Murmel used that the tool_activity seed doesn't know: auto_ai gained a tool, so update the seed.
{{ config(severity='warn') }}
select distinct e.tool
from {{ ref('stg_events') }} as e
left join {{ ref('tool_activity') }} as a using (tool)
where e.tool is not null and a.tool is null
