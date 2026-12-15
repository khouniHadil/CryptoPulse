{{
    config(
        materialized='table',
        schema='gold'
    )
}}

/*
  agg_hourly – Phase 3 Gold
  ─────────────────────────────────────────────────────────────────────────────
  Grain : 1 coin × 1 heure UTC (coin_id + hour_utc).

  OPEN / CLOSE :
    open_price  = prix du PREMIER  relevé de l'heure (ORDER BY last_updated ASC)
    close_price = prix du DERNIER  relevé de l'heure (ORDER BY last_updated DESC)
    OHLC calculé uniquement sur les relevés avec current_price non NULL.

  RETURN_PCT (rendement horaire, en %) :
    Règle close-to-close : (close_t - close_{t-1}) / close_{t-1} × 100
    où t-1 = heure précédente du même coin (LAG sur hour_utc).
    NULL si l'heure précédente est absente ou si close_price IS NULL.

  N_RECORDS :
    Compte TOUS les relevés de l'heure (prix NULL inclus) pour cohérence
    avec le test assert_agg_daily_count_equals_fact_prices.

  IS_COMPLETE :
    TRUE si (1) la période est terminée : MAX(last_updated) global ≥ hour_utc + 1h
         ET (2) n_records ≥ CEIL(expected_obs_per_hour × 0.8)
    Utilise MAX(last_updated) des données (pas CURRENT_TIMESTAMP) pour
    que les résultats soient reproductibles quelle que soit l'heure du build.

  MATÉRIALISATION : table
    Dérivé de fact_prices, rebuild complet rapide. Le LAG close-to-close
    requiert la cohérence temporelle de fact_prices (même raison que fact_prices).
*/

WITH fact AS (

    SELECT
        coin_id,
        last_updated,
        DATE_TRUNC('hour', last_updated) AS hour_utc,
        current_price,
        total_volume

    FROM {{ ref('fact_prices') }}

),

-- Référence temporelle globale (MAX des données ou variable ref_timestamp, pas CURRENT_TIMESTAMP)
ref_ts AS (

    SELECT
        {% if var('ref_timestamp', none) is not none %}
            '{{ var("ref_timestamp") }}'::TIMESTAMP AS max_ts_global
        {% else %}
            MAX(last_updated) AS max_ts_global
        {% endif %}
    FROM {{ ref('fact_prices') }}

),

-- Rang pour open (ASC) et close (DESC) — sur les prix non NULL
ranked AS (

    SELECT
        coin_id,
        hour_utc,
        current_price,
        ROW_NUMBER() OVER (
            PARTITION BY coin_id, hour_utc
            ORDER BY last_updated ASC
        ) AS rn_open,
        ROW_NUMBER() OVER (
            PARTITION BY coin_id, hour_utc
            ORDER BY last_updated DESC
        ) AS rn_close

    FROM fact
    WHERE current_price IS NOT NULL

),

open_close AS (

    SELECT
        coin_id,
        hour_utc,
        MAX(CASE WHEN rn_open  = 1 THEN current_price END) AS open_price,
        MAX(CASE WHEN rn_close = 1 THEN current_price END) AS close_price

    FROM ranked
    GROUP BY coin_id, hour_utc

),

-- Agrégats sur TOUS les relevés (n_records inclut les prix NULL)
agg AS (

    SELECT
        coin_id,
        hour_utc,
        -- OHLC uniquement sur les prix non NULL (FILTER DuckDB)
        MIN(current_price) FILTER (WHERE current_price IS NOT NULL) AS min_price,
        MAX(current_price) FILTER (WHERE current_price IS NOT NULL) AS max_price,
        AVG(total_volume)  FILTER (WHERE total_volume  IS NOT NULL) AS avg_volume,
        COUNT(*)                                                    AS n_records

    FROM fact
    GROUP BY coin_id, hour_utc

),

joined AS (

    SELECT
        oc.coin_id,
        oc.hour_utc,
        oc.open_price,
        oc.close_price,
        a.min_price,
        a.max_price,
        a.avg_volume,
        a.n_records,

        -- Rendement close-to-close (heure courante vs heure précédente)
        LAG(oc.close_price) OVER (
            PARTITION BY oc.coin_id
            ORDER BY oc.hour_utc
        ) AS prev_close_price,

        ref.max_ts_global

    FROM open_close oc
    JOIN agg a
        ON oc.coin_id  = a.coin_id
       AND oc.hour_utc = a.hour_utc
    CROSS JOIN ref_ts ref

)

SELECT
    coin_id,
    hour_utc,
    open_price,
    close_price,
    min_price,
    max_price,
    avg_volume,
    n_records,

    -- return_pct : close-to-close, NULL si heure précédente absente ou prix NULL
    CASE
        WHEN prev_close_price IS NULL OR prev_close_price = 0 THEN NULL
        ELSE (close_price - prev_close_price) / prev_close_price * 100.0
    END AS return_pct,

    -- is_complete : période terminée ET >= 80 % des relevés attendus
    -- CEIL(4 * 0.8) = 4 → pour 1h complète on exige 4 relevés sur 4
    (
        max_ts_global >= hour_utc + INTERVAL '1 hour'
        AND n_records >= CAST(CEIL({{ var('expected_obs_per_hour') }} * 0.8) AS INTEGER)
    ) AS is_complete

FROM joined
