{{
    config(
        materialized='table',
        schema='gold'
    )
}}

/*
  agg_daily – Phase 3 Gold
  ─────────────────────────────────────────────────────────────────────────────
  Grain : 1 coin × 1 jour UTC (coin_id + date_key).

  Même logique qu'agg_hourly, période = jour.

  IS_COMPLETE :
    CEIL(96 × 0.8) = 77 → ≥ 77 relevés sur 96 attendus.

  RETURN_PCT (rendement journalier, en %) :
    Règle close-to-close : (close_J - close_{J-1}) / close_{J-1} × 100
    NULL si jour précédent absent ou close_price NULL.

  N_RECORDS :
    Compte TOUS les relevés du jour (prix NULL inclus).
    Invariant : SUM(agg_daily.n_records) par date_key = COUNT(fact_prices) par date_key.
    Vérifié par le test singulier assert_agg_daily_count_equals_fact_prices.

  MATÉRIALISATION : table (même justification que agg_hourly).
*/

WITH fact AS (

    SELECT
        coin_id,
        last_updated,
        date_key,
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

-- Rang pour open (ASC) et close (DESC) — sur les prix non NULL uniquement
ranked AS (

    SELECT
        coin_id,
        date_key,
        current_price,
        ROW_NUMBER() OVER (
            PARTITION BY coin_id, date_key
            ORDER BY last_updated ASC
        ) AS rn_open,
        ROW_NUMBER() OVER (
            PARTITION BY coin_id, date_key
            ORDER BY last_updated DESC
        ) AS rn_close

    FROM fact
    WHERE current_price IS NOT NULL

),

open_close AS (

    SELECT
        coin_id,
        date_key,
        MAX(CASE WHEN rn_open  = 1 THEN current_price END) AS open_price,
        MAX(CASE WHEN rn_close = 1 THEN current_price END) AS close_price

    FROM ranked
    GROUP BY coin_id, date_key

),

agg AS (

    SELECT
        coin_id,
        date_key,
        MIN(current_price) FILTER (WHERE current_price IS NOT NULL) AS min_price,
        MAX(current_price) FILTER (WHERE current_price IS NOT NULL) AS max_price,
        AVG(total_volume)  FILTER (WHERE total_volume  IS NOT NULL) AS avg_volume,
        COUNT(*)                                                    AS n_records

    FROM fact
    GROUP BY coin_id, date_key

),

joined AS (

    SELECT
        oc.coin_id,
        oc.date_key,
        oc.open_price,
        oc.close_price,
        a.min_price,
        a.max_price,
        a.avg_volume,
        a.n_records,

        -- Rendement close-to-close (jour courant vs jour précédent)
        LAG(oc.close_price) OVER (
            PARTITION BY oc.coin_id
            ORDER BY oc.date_key
        ) AS prev_close_price,

        ref.max_ts_global

    FROM open_close oc
    JOIN agg a
        ON oc.coin_id  = a.coin_id
       AND oc.date_key = a.date_key
    CROSS JOIN ref_ts ref

)

SELECT
    coin_id,
    date_key,
    open_price,
    close_price,
    min_price,
    max_price,
    avg_volume,
    n_records,

    -- return_pct : close-to-close, NULL si jour précédent absent ou prix NULL
    CASE
        WHEN prev_close_price IS NULL OR prev_close_price = 0 THEN NULL
        ELSE (close_price - prev_close_price) / prev_close_price * 100.0
    END AS return_pct,

    -- is_complete : période terminée ET >= 80 % des relevés attendus
    -- CEIL(96 * 0.8) = 77 → ≥ 77 relevés sur 96 attendus
    (
        max_ts_global >= (date_key::TIMESTAMP + INTERVAL '1 day')
        AND n_records >= CAST(CEIL({{ var('expected_obs_per_day') }} * 0.8) AS INTEGER)
    ) AS is_complete

FROM joined
