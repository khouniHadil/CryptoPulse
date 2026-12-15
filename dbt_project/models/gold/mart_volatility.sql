{{
    config(
        materialized='table',
        schema='gold'
    )
}}

/*
  mart_volatility – Phase 3 Gold
  ─────────────────────────────────────────────────────────────────────────────
  Grain : 1 coin × 1 jour UTC (coin_id + date_key).

  VOLATILITÉ :
    STDDEV_SAMP(return_pct) sur les fenêtres temporelles :
      - 24h : return_pct du MÊME jour (date_key = current date_key)
      - 7j  : return_pct des 7 derniers jours (date_key ∈ [d-6, d])
    Rendement utilisé : return_pct de fact_prices (close-to-close, en %).
    n_obs ne compte que les return_pct non NULL.
    Date de calcul = date_key (le dernier jour de la fenêtre).

  SEUILS (variables dbt) :
    min_obs_vol_24h = 48  → ~12 h de données à 15 min
    min_obs_vol_7d  = 336 → ~7 jours complets à 15 min
    En dessous : NULL (pas de valeur trompeuse).
    Avec les seeds (3 jours) : vol_24h = calculé, vol_7d = NULL (attendu).

  RANK :
    RANK() OVER (PARTITION BY date_key ORDER BY vol DESC NULLS LAST)
    NULL si la volatilité est NULL (RANK attribué 1 seulement si non NULL).

  MATÉRIALISATION : table
    Les fenêtres glissantes via self-join nécessitent un rebuild complet.
*/

WITH fact AS (

    -- Uniquement les rendements non NULL
    SELECT
        coin_id,
        date_key,
        return_pct
    FROM {{ ref('fact_prices') }}
    WHERE return_pct IS NOT NULL

),

days AS (

    -- Grain : tous les (coin_id, date_key) présents dans fact_prices
    SELECT DISTINCT coin_id, date_key
    FROM {{ ref('fact_prices') }}

),

vol_calc AS (

    SELECT
        d.coin_id,
        d.date_key,

        -- Fenêtre 24h : uniquement les relevés du même jour
        COUNT(CASE WHEN f.date_key = d.date_key THEN 1 END)
            AS n_obs_24h,
        STDDEV_SAMP(CASE WHEN f.date_key = d.date_key THEN f.return_pct END)
            AS vol_24h_raw,

        -- Fenêtre 7j : relevés des 7 derniers jours (d inclus)
        COUNT(CASE WHEN f.date_key BETWEEN d.date_key - 6 AND d.date_key THEN 1 END)
            AS n_obs_7d,
        STDDEV_SAMP(CASE WHEN f.date_key BETWEEN d.date_key - 6 AND d.date_key THEN f.return_pct END)
            AS vol_7d_raw

    FROM days d
    LEFT JOIN fact f
        ON d.coin_id = f.coin_id
    GROUP BY d.coin_id, d.date_key

),

with_thresholds AS (

    SELECT
        coin_id,
        date_key,
        n_obs_24h,
        n_obs_7d,

        -- vol NULL si trop peu d'observations (seuils = variables dbt) ou valeur invalide (NaN / inf)
        CASE
            WHEN n_obs_24h < {{ var('min_obs_vol_24h') }} THEN NULL
            WHEN vol_24h_raw IS NULL THEN NULL
            WHEN isnan(vol_24h_raw) OR isinf(vol_24h_raw) THEN NULL
            ELSE vol_24h_raw
        END AS vol_24h,

        CASE
            WHEN n_obs_7d < {{ var('min_obs_vol_7d') }} THEN NULL
            WHEN vol_7d_raw IS NULL THEN NULL
            WHEN isnan(vol_7d_raw) OR isinf(vol_7d_raw) THEN NULL
            ELSE vol_7d_raw
        END AS vol_7d

    FROM vol_calc

)

SELECT
    coin_id,
    date_key,
    vol_24h,
    vol_7d,
    n_obs_24h,
    n_obs_7d,

    -- Rang : plus volatile = rang 1 (NULLS LAST = coins avec trop peu de données en bas)
    CASE
        WHEN vol_24h IS NOT NULL
            THEN RANK() OVER (PARTITION BY date_key ORDER BY vol_24h DESC NULLS LAST)
    END AS rank_vol_24h,

    CASE
        WHEN vol_7d IS NOT NULL
            THEN RANK() OVER (PARTITION BY date_key ORDER BY vol_7d DESC NULLS LAST)
    END AS rank_vol_7d

FROM with_thresholds
