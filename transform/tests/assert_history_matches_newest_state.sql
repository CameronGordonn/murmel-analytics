-- History must end where the newest snapshot is: each proposal's and work's current version equals its
-- state in the newest snapshot, each has exactly one current version, and versions never repeat.
with proposal_current as (
    select proposal_id, count(*) filter (where is_current) as n_current, count(*) as n, count(distinct version) as n_versions,
           arg_max(status, version) as status, arg_max(price_usd, version) as price_usd
    from {{ ref('scd_proposals') }}
    group by 1
),
artifact_current as (
    select artifact_id, count(*) filter (where is_current) as n_current, count(*) as n, count(distinct version) as n_versions,
           arg_max(status, version) as status
    from {{ ref('scd_artifacts') }}
    group by 1
)
select 'proposal' as what, p.proposal_id as id
from {{ ref('stg_proposals') }} as p left join proposal_current as h using (proposal_id)
where h.n_current is distinct from 1 or h.n != h.n_versions or h.status is distinct from p.status or h.price_usd is distinct from p.price_usd
union all
select 'artifact', a.artifact_id
from {{ ref('stg_artifacts') }} as a left join artifact_current as h using (artifact_id)
where h.n_current is distinct from 1 or h.n != h.n_versions or h.status is distinct from a.status
