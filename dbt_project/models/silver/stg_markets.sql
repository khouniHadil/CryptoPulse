{{
    config(
        materialized='view',
        schema='silver'
    )
}}

/*
  stg_markets – Phase 2 Silver
  ─────────────────────────────────────────────────────────────────────────────
  Source : bronze.raw_markets (append-only, ~50 coins × 96 runs/jour ≈ 4 800 lignes/jour)

  MATÉRIALISATION : view
  → La view recalcule à la demande : toujours fraîche après chaque ingestion.
  → Pas de stockage redondant ; la Gold lira cette view une fois par run.
  → À convertir en incremental si le volume dépasse ~100k lignes/jour
    ou si le coût de requête MotherDuck devient significatif (voir PROJECT_SPEC.md).

  COLONNE last_updated :
  → Lue directement depuis bronze.raw_markets (TIMESTAMPTZ), PAS depuis raw_data JSON.
  → Convertie en TIMESTAMP UTC explicite via AT TIME ZONE 'UTC'.
  → TIMESTAMPTZ est stocké en UTC internalement ; AT TIME ZONE 'UTC' extrait
    la wall-clock UTC sans fuseau — compatible avec fenêtrage DuckDB et Gold.
  → La convention "TIMESTAMP naïf = UTC" est documentée ici et dans PROJECT_SPEC.md.

  DÉDUPLICATION : (coin_id, last_updated_utc)
  → CoinGecko peut retourner le même last_updated sur plusieurs appels successifs
    (données pas encore mises à jour côté API). ROW_NUMBER OVER (... ORDER BY
    ingested_at DESC) garde la ligne la plus récemment ingérée de chaque relevé.

  RÈGLE NULL :
  → Aucun remplacement silencieux par 0.
  → current_price NULL = prix inconnu (ex: nouveau token sans cotation).
    Un prix de 0 serait une donnée invalide ; le test accepted_range severity:error
    porte uniquement sur les lignes non-NULL.
  → Les autres colonnes numériques : NULL permis, testé accepted_range (≥ 0).
*/

WITH source AS (

    SELECT
        coin_id,

        -- TIMESTAMPTZ (bronze) → TIMESTAMP UTC naïf (silver)
        -- AT TIME ZONE 'UTC' sur un TIMESTAMPTZ retourne le TIMESTAMP en wall-clock UTC
        last_updated AT TIME ZONE 'UTC'                                AS last_updated,

        -- Extraction JSON des champs utiles
        -- TRY_CAST : retourne NULL si le cast échoue (chaîne vide, "null", etc.)
        raw_data ->> 'symbol'                                          AS symbol,
        raw_data ->> 'name'                                            AS name,
        TRY_CAST(raw_data ->> 'current_price'               AS DOUBLE) AS current_price,
        TRY_CAST(raw_data ->> 'market_cap'                  AS DOUBLE) AS market_cap,
        TRY_CAST(raw_data ->> 'market_cap_rank'             AS BIGINT) AS market_cap_rank,
        TRY_CAST(raw_data ->> 'total_volume'                AS DOUBLE) AS total_volume,
        TRY_CAST(raw_data ->> 'high_24h'                    AS DOUBLE) AS high_24h,
        TRY_CAST(raw_data ->> 'low_24h'                     AS DOUBLE) AS low_24h,
        TRY_CAST(raw_data ->> 'price_change_percentage_24h' AS DOUBLE) AS price_change_pct_24h,
        TRY_CAST(raw_data ->> 'circulating_supply'          AS DOUBLE) AS circulating_supply,
        TRY_CAST(raw_data ->> 'ath'                         AS DOUBLE) AS ath,

        ingested_at,

        -- Rang de déduplication : 1 = ligne la plus récemment ingérée
        ROW_NUMBER() OVER (
            PARTITION BY coin_id, last_updated AT TIME ZONE 'UTC'
            ORDER BY ingested_at DESC
        )                                                              AS _rn

    FROM {{ source('bronze', 'raw_markets') }}
    WHERE coin_id    IS NOT NULL
      AND last_updated IS NOT NULL

),

deduplicated AS (

    SELECT *
    FROM source
    WHERE _rn = 1

)

SELECT
    coin_id,
    last_updated,
    symbol,
    name,
    current_price,
    market_cap,
    market_cap_rank,
    total_volume,
    high_24h,
    low_24h,
    price_change_pct_24h,
    circulating_supply,
    ath,
    ingested_at
FROM deduplicated
