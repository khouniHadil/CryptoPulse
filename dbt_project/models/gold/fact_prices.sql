{{
    config(
        materialized='table',
        schema='gold'
    )
}}

/*
  fact_prices – Phase 3 Gold
  ─────────────────────────────────────────────────────────────────────────────
  Grain : 1 coin × 1 relevé CoinGecko (coin_id + last_updated).

  MATÉRIALISATION : table (pas incremental)
    Raison : le rendement close-to-close utilise LAG() sur last_updated.
    En mode incremental, le premier relevé d'un nouveau lot aurait le LAG
    du dernier relevé du lot précédent manquant en contexte → calcul faux.
    Rebuild complet garantit la cohérence du LAG sur toute l'historique.
    Volume ~4 800 lignes/jour : rebuild < 1 s sur DuckDB/MotherDuck.

  PRICE_SK :
    generate_surrogate_key(['coin_id', 'last_updated']) → hash MD5 stable.
    Utilisé comme PK surrogate pour les jointures dans le dashboard.

  RETURN_PCT (rendement, en %) :
    Unité : pourcentage (ex : 1.5 = +1,5 %).
    Règle close-to-close : (price_t - price_{t-1}) / price_{t-1} × 100
    où t-1 = relevé précédent du MÊME coin (LAG sur last_updated).
    NULL si :
      - prev_price IS NULL (premier relevé du coin)
      - prev_price = 0    (prix invalide)
      - gap_minutes > max_gap_minutes (var dbt, 45 min par défaut)
        → discontinuité temporelle : le rendement serait sur une période inconnue
    0 % EST valide (prix stable entre deux relevés).

  GAP_MINUTES :
    DATE_DIFF('minute', prev_last_updated, last_updated).
    NULL pour le premier relevé. Conservé dans la table pour tests et analyses.

  CURRENT_PRICE NULL :
    Si current_price est NULL (ex: cardano sans cotation),
    le LAG de ce relevé sera NULL pour le relevé suivant → return_pct = NULL.
    Comportement attendu documenté.
*/

WITH src AS (

    SELECT
        coin_id,
        last_updated,
        current_price,
        market_cap,
        total_volume,
        high_24h,
        low_24h,
        price_change_pct_24h,

        DATE_TRUNC('day', last_updated)::DATE AS date_key,

        LAG(last_updated) OVER (
            PARTITION BY coin_id
            ORDER BY last_updated
        ) AS prev_last_updated,

        LAG(current_price) OVER (
            PARTITION BY coin_id
            ORDER BY last_updated
        ) AS prev_price

    FROM {{ ref('stg_markets') }}

),

with_gap AS (

    SELECT
        *,
        CASE
            WHEN prev_last_updated IS NULL THEN NULL
            ELSE DATE_DIFF('minute', prev_last_updated, last_updated)
        END AS gap_minutes

    FROM src

),

with_return AS (

    SELECT
        *,
        CASE
            WHEN prev_price IS NULL                           THEN NULL   -- premier relevé
            WHEN prev_price = 0                               THEN NULL   -- prix invalide
            WHEN gap_minutes > {{ var('max_gap_minutes') }}   THEN NULL   -- trou > 45 min
            ELSE (current_price - prev_price) / prev_price * 100.0
        END AS return_pct

    FROM with_gap

)

SELECT
    {{ dbt_utils.generate_surrogate_key(['coin_id', 'last_updated']) }} AS price_sk,
    coin_id,
    date_key,
    last_updated,
    prev_last_updated,
    gap_minutes,
    current_price,
    market_cap,
    total_volume,
    high_24h,
    low_24h,
    price_change_pct_24h,
    return_pct
FROM with_return
