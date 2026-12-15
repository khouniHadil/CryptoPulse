-- tests/assert_no_nan_or_inf_in_marts.sql
-- ─────────────────────────────────────────────────────────────────────────────
-- Test singulier : aucun NaN ni Inf dans les colonnes DOUBLE des marts Gold.
--
-- Un NaN ou un Inf dans une métrique agrégée ou calculée (corrélation, volatilité,
-- z-score, rendement) viole la cohérence des marts et doit être converti en NULL.
--
-- Toute ligne retournée par cette requête signale un échec du test.
-- ─────────────────────────────────────────────────────────────────────────────

WITH corr_nan AS (
    SELECT
        'mart_correlation' AS mart_name,
        coin_id || ' | ' || date_key::VARCHAR AS record_key,
        'corr_with_btc_7d' AS column_name,
        corr_with_btc_7d::DOUBLE AS val
    FROM {{ ref('mart_correlation') }}
    WHERE corr_with_btc_7d IS NOT NULL
      AND (isnan(corr_with_btc_7d) OR isinf(corr_with_btc_7d))
),

vol_nan AS (
    SELECT
        'mart_volatility' AS mart_name,
        coin_id || ' | ' || date_key::VARCHAR AS record_key,
        'vol_24h' AS column_name,
        vol_24h::DOUBLE AS val
    FROM {{ ref('mart_volatility') }}
    WHERE vol_24h IS NOT NULL
      AND (isnan(vol_24h) OR isinf(vol_24h))

    UNION ALL

    SELECT
        'mart_volatility' AS mart_name,
        coin_id || ' | ' || date_key::VARCHAR AS record_key,
        'vol_7d' AS column_name,
        vol_7d::DOUBLE AS val
    FROM {{ ref('mart_volatility') }}
    WHERE vol_7d IS NOT NULL
      AND (isnan(vol_7d) OR isinf(vol_7d))
),

sentiment_nan AS (
    SELECT
        'mart_sentiment' AS mart_name,
        value_date::VARCHAR AS record_key,
        'avg_return_pct' AS column_name,
        avg_return_pct::DOUBLE AS val
    FROM {{ ref('mart_sentiment') }}
    WHERE avg_return_pct IS NOT NULL
      AND (isnan(avg_return_pct) OR isinf(avg_return_pct))

    UNION ALL

    SELECT
        'mart_sentiment' AS mart_name,
        value_date::VARCHAR AS record_key,
        'avg_return_pct_next_day' AS column_name,
        avg_return_pct_next_day::DOUBLE AS val
    FROM {{ ref('mart_sentiment') }}
    WHERE avg_return_pct_next_day IS NOT NULL
      AND (isnan(avg_return_pct_next_day) OR isinf(avg_return_pct_next_day))
),

anomalies_nan AS (
    SELECT
        'mart_anomalies' AS mart_name,
        coin_id || ' | ' || last_updated::VARCHAR AS record_key,
        'zscore_return' AS column_name,
        zscore_return::DOUBLE AS val
    FROM {{ ref('mart_anomalies') }}
    WHERE zscore_return IS NOT NULL
      AND (isnan(zscore_return) OR isinf(zscore_return))

    UNION ALL

    SELECT
        'mart_anomalies' AS mart_name,
        coin_id || ' | ' || last_updated::VARCHAR AS record_key,
        'zscore_volume' AS column_name,
        zscore_volume::DOUBLE AS val
    FROM {{ ref('mart_anomalies') }}
    WHERE zscore_volume IS NOT NULL
      AND (isnan(zscore_volume) OR isinf(zscore_volume))
),

agg_daily_nan AS (
    SELECT
        'agg_daily' AS mart_name,
        coin_id || ' | ' || date_key::VARCHAR AS record_key,
        'return_pct' AS column_name,
        return_pct::DOUBLE AS val
    FROM {{ ref('agg_daily') }}
    WHERE return_pct IS NOT NULL
      AND (isnan(return_pct) OR isinf(return_pct))
),

agg_hourly_nan AS (
    SELECT
        'agg_hourly' AS mart_name,
        coin_id || ' | ' || hour_utc::VARCHAR AS record_key,
        'return_pct' AS column_name,
        return_pct::DOUBLE AS val
    FROM {{ ref('agg_hourly') }}
    WHERE return_pct IS NOT NULL
      AND (isnan(return_pct) OR isinf(return_pct))
),

events_nan AS (
    SELECT
        'mart_anomaly_events' AS mart_name,
        bucket_time::VARCHAR || ' | ' || model_name AS record_key,
        'anomaly_ratio' AS column_name,
        anomaly_ratio::DOUBLE AS val
    FROM {{ ref('mart_anomaly_events') }}
    WHERE anomaly_ratio IS NOT NULL
      AND (isnan(anomaly_ratio) OR isinf(anomaly_ratio))
)

SELECT * FROM corr_nan
UNION ALL
SELECT * FROM vol_nan
UNION ALL
SELECT * FROM sentiment_nan
UNION ALL
SELECT * FROM anomalies_nan
UNION ALL
SELECT * FROM agg_daily_nan
UNION ALL
SELECT * FROM agg_hourly_nan
UNION ALL
SELECT * FROM events_nan

