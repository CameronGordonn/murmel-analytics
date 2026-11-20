-- Every dollar of model spend belongs to exactly one moment.
with m as (select sum(cost_usd) as s, count(*) as n from {{ ref('fct_moments') }}),
c as (select sum(cost_usd) as s, count(*) as n from {{ ref('fct_model_calls') }})
select * from m, c where m.n <> c.n or abs(m.s - c.s) > 1e-9
