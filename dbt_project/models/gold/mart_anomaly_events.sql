{{
    config(
        materialized='view',
        schema='gold'
    )
}}

/*
  mart_anomaly_events – Phase 6 Gold
  ─────────────────────────────────────────────────────────────────────────────
  Agrégation des anomalies ML au grain créneau de 15 min (time_bucket) et modèle.

  RÈGLES MÉTIER :
    1. Regroupement par créneau de 15 min (time_bucket(INTERVAL '15 minutes', last_updated))
       pour absorber les décalages de quelques secondes entre les relevés au sein du même batch.
    2. Exclusion des stablecoins et tokens à rendement stable (via reference.stablecoins)
       car leur comportement sans volatilité diluerait le diagnostic systémique.
    3. Dénominateur = coins non stables DONT LE SCORE EST NON NULL au créneau
       (zscore_return IS NOT NULL et non NaN/inf).
    4. Numérateur = coins non stables avec is_anomaly = TRUE au créneau.
    5. Seuil de significativité : minimum 20 coins non stables scorés.
       En dessous de 20, is_systemic est NULL (échantillon insuffisant).
    6. Seuil systémique : ratio >= 0.30 (30 % des coins scorés en alerte).
    7. Vue en lecture seule : ne modifie jamais ml.anomaly_scores.
*/

WITH scored_anomalies AS (
    SELECT
        time_bucket(INTERVAL '15 minutes', a.last_updated) AS bucket_time,
        a.last_updated,
        a.coin_id,
        a.model_name,
        a.zscore_return,
        a.is_anomaly,
        a.scored_at
    FROM {{ ref('mart_anomalies') }} a
    LEFT JOIN {{ ref('stablecoins') }} s
        ON a.coin_id = s.coin_id
    WHERE (s.is_stable IS NULL OR s.is_stable = FALSE)
      AND a.zscore_return IS NOT NULL
      AND NOT isnan(a.zscore_return)
      AND NOT isinf(a.zscore_return)
),

aggregated AS (
    SELECT
        bucket_time,
        model_name,
        MIN(last_updated) AS window_start_utc,
        MAX(last_updated) AS window_end_utc,
        COUNT(DISTINCT coin_id) AS total_non_stable_coins,
        COUNT(DISTINCT CASE WHEN is_anomaly = TRUE THEN coin_id END) AS anomalies_count,
        MAX(scored_at) AS scored_at
    FROM scored_anomalies
    GROUP BY
        bucket_time,
        model_name
)

SELECT
    bucket_time,
    model_name,
    window_start_utc,
    window_end_utc,
    total_non_stable_coins,
    anomalies_count,
    ROUND(anomalies_count::DOUBLE / NULLIF(total_non_stable_coins, 0), 4) AS anomaly_ratio,
    CASE
        WHEN total_non_stable_coins < 20 THEN NULL
        WHEN (anomalies_count::DOUBLE / NULLIF(total_non_stable_coins, 0)) >= 0.30 THEN TRUE
        ELSE FALSE
    END AS is_systemic,
    CASE
        WHEN total_non_stable_coins < 20 THEN 'Échantillon insuffisant (< 20 coins)'
        WHEN (anomalies_count::DOUBLE / NULLIF(total_non_stable_coins, 0)) >= 0.30
            THEN 'Choc systémique (' || CAST(anomalies_count AS VARCHAR) || ' coins)'
        ELSE 'Anomalies isolées (' || CAST(anomalies_count AS VARCHAR) || ' coins)'
    END AS event_label,
    scored_at
FROM aggregated

