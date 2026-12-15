{% macro generate_schema_name(custom_schema_name, node) -%}
    {#-
      Pourquoi ce macro ?
      Par défaut dbt concatène target.schema + custom_schema → "main_silver".
      On veut "silver" et "gold" tels quels, sans préfixe, sur dev ET prod.
      Ce pattern (utiliser custom_schema_name brut) est recommandé par dbt-labs
      pour les projets sans namespace multi-client.
      Référence : https://docs.getdbt.com/docs/build/custom-schemas
    -#}
    {%- set default_schema = target.schema -%}
    {%- if custom_schema_name is none -%}
        {{ default_schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
