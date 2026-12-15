{{
    config(
        materialized='table',
        schema='gold'
    )
}}

/*
  dim_date – Phase 3 Gold
  ─────────────────────────────────────────────────────────────────────────────
  Grain : 1 ligne par jour (calendrier continu).

  MATÉRIALISATION : table
    Calendrier borné sur la plage de données réelles. Rebuild complet trivial.
    Pas d'incremental : la borne inférieure est fixe, la borne supérieure grandit
    → rebuild complet est plus simple et aussi rapide.

  DATE_SPINE :
    start_date = MIN(DATE_TRUNC('day', last_updated)) de stg_markets
    end_date   = MAX(DATE_TRUNC('day', last_updated)) + 1 jour (exclusif)
    Générée avec dbt_utils.date_spine (grain : day).

  DAY_OF_WEEK :
    ISODOW() : 1 = lundi, 7 = dimanche (ISO 8601).
    Test de cohérence : 2025-01-15 = mercredi → ISODOW attendu = 3.
    is_weekend = ISODOW >= 6 (samedi ou dimanche).

  BORNE end_date EXCLUSIVE :
    dbt_utils.date_spine génère les dates [start, end[.
    end_date = MAX(date) + 1 jour garantit que la dernière date est incluse.
*/

{% set date_range_query %}
    SELECT
        MIN(DATE_TRUNC('day', last_updated))::DATE                            AS min_date,
        (MAX(DATE_TRUNC('day', last_updated))::DATE + INTERVAL '1 day')::DATE AS max_date
    FROM {{ ref('stg_markets') }}
{% endset %}

{% if execute %}
    {% set results = run_query(date_range_query) %}
    {% set min_date = results.rows[0][0] %}
    {% set max_date = results.rows[0][1] %}
{% else %}
    {# Valeurs fictives à la compilation (parse-time) #}
    {% set min_date = '2020-01-01' %}
    {% set max_date = '2020-01-02' %}
{% endif %}

WITH spine AS (

    {{ dbt_utils.date_spine(
        datepart = 'day',
        start_date = "CAST('" ~ min_date ~ "' AS DATE)",
        end_date   = "CAST('" ~ max_date ~ "' AS DATE)"
    ) }}

)

SELECT
    date_day::DATE                   AS date_key,
    EXTRACT(YEAR  FROM date_day)::INT AS year,
    EXTRACT(MONTH FROM date_day)::INT AS month,
    EXTRACT(DAY   FROM date_day)::INT AS day,

    -- isodow : 1 = lundi … 7 = dimanche (ISO 8601)
    -- Validation : 2025-01-15 (mercredi) → ISODOW = 3
    ISODOW(date_day)::INT            AS day_of_week,

    -- is_weekend : samedi (6) ou dimanche (7)
    ISODOW(date_day) >= 6            AS is_weekend

FROM spine
