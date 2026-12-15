-- tests/assert_agg_daily_count_equals_fact_prices.sql
-- ─────────────────────────────────────────────────────────────────────────────
-- Invariant de réconciliation :
-- Le nombre total de relevés par coin et par date dans agg_daily (n_records)
-- doit être exactement égal au décompte dans fact_prices.
-- ─────────────────────────────────────────────────────────────────────────────

WITH agg AS (

    SELECT
        coin_id,
        date_key,
        SUM(n_records) AS n_agg
    FROM {{ ref('agg_daily') }}
    GROUP BY coin_id, date_key

),

fact AS (

    SELECT
        coin_id,
        date_key,
        COUNT(*) AS n_fact
    FROM {{ ref('fact_prices') }}
    GROUP BY coin_id, date_key

)

SELECT
    COALESCE(a.coin_id, f.coin_id)   AS coin_id,
    COALESCE(a.date_key, f.date_key) AS date_key,
    a.n_agg,
    f.n_fact
FROM agg a
FULL OUTER JOIN fact f
    ON  a.coin_id  = f.coin_id
    AND a.date_key = f.date_key
WHERE a.n_agg != f.n_fact
   OR a.n_agg IS NULL
   OR f.n_fact IS NULL

