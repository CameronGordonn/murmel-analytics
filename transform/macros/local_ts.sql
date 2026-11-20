{# Murmel stores epoch milliseconds; the island runs on Pacific time, so days are Pacific days. #}
{% macro local_ts(col) -%}
timezone('America/Los_Angeles', to_timestamp({{ col }} / 1000.0))
{%- endmacro %}

{# Use the custom schema name as is (staging, marts) rather than prefixing it with the target schema. #}
{% macro generate_schema_name(custom_schema_name, node) -%}
{{ custom_schema_name if custom_schema_name else target.schema }}
{%- endmacro %}
