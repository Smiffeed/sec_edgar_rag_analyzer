-- A model with `+schema: marts` goes to the schema `marts`, not `staging_marts` (dbt's default prefixes the profile schema).
-- A model or seed with no custom schema stays in the profile schema, `staging`.
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
