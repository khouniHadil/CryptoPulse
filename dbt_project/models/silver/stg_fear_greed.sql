{{
    config(
        materialized='view',
        schema='silver'
    )
}}

/*
  stg_fear_greed – Phase 2 Silver
  ─────────────────────────────────────────────────────────────────────────────
  Source : bronze.raw_fear_greed (quotidien, ~365 lignes/an)

  CONVERSION fg_timestamp → UTC :
  fg_timestamp est un entier Unix en SECONDES (pas millisecondes).

  Ancienne approche incorrecte :
    to_timestamp(fg_timestamp)::TIMESTAMP
    → DuckDB retourne un TIMESTAMPTZ, puis ::TIMESTAMP applique le fuseau LOCAL
      de la session (ex : Europe/Paris UTC+1 → 01:00:00 au lieu de 00:00:00).

  Approche correcte (identique à stg_markets.last_updated) :
    to_timestamp(fg_timestamp) AT TIME ZONE 'UTC'
    → Extrait la wall-clock UTC depuis le TIMESTAMPTZ (stocké en UTC internalement).
    → Retourne un TIMESTAMP naïf UTC, indépendant du fuseau de session.

  PREUVE : fg_timestamp = 1793404800
    = 20757 × 86400 → minuit UTC exact
    → to_timestamp(1793404800) AT TIME ZONE 'UTC' = 2026-10-31 00:00:00  ✓

  DÉDUPLICATION : fg_timestamp (1 ligne par relevé quotidien).
  MATÉRIALISATION : view (même raisonnement que stg_markets).
*/

WITH source AS (

    SELECT
        fg_timestamp,

        -- TIMESTAMPTZ → TIMESTAMP UTC naïf (AT TIME ZONE 'UTC', cohérent avec stg_markets)
        to_timestamp(fg_timestamp) AT TIME ZONE 'UTC'            AS fg_timestamp_utc,

        -- Date UTC extraite du timestamp (grain quotidien = clé naturelle)
        CAST(to_timestamp(fg_timestamp) AT TIME ZONE 'UTC' AS DATE) AS value_date,

        -- Valeur numérique : TRY_CAST pour gérer tout résidu non-entier
        TRY_CAST(raw_data ->> 'value' AS INTEGER)                AS value,

        raw_data ->> 'value_classification'                      AS value_classification,

        ingested_at,

        ROW_NUMBER() OVER (
            PARTITION BY fg_timestamp
            ORDER BY ingested_at DESC
        )                                                        AS _rn

    FROM {{ source('bronze', 'raw_fear_greed') }}
    WHERE fg_timestamp IS NOT NULL

),

deduplicated AS (

    SELECT *
    FROM source
    WHERE _rn = 1

)

SELECT
    value_date,
    fg_timestamp_utc,
    value,
    value_classification,
    ingested_at
FROM deduplicated
