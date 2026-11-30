{{ config(severity='warn') }}
-- auto_ai's data changed shape: see `murmel-analytics refresh` output, then load the change or accept it.
select * from {{ ref('schema_drift') }}
