{{
    config(
        materialized='table',
        schema='gold'
    )
}}

/*
  mart_sentiment – Phase 3 Gold
  ─────────────────────────────────────────────────────────────────────────────
  Grain : 1 jour UTC (value_date).

  OBJECTIF :
    Mettre en regard le score Fear & Greed du jour J avec le rendement
    journalier moyen des cryptos ce jour-là et le lendemain (J+1).

  RENDEMENT :
    Rendement journalier close-to-close par coin, issu de agg_daily.return_pct.
    Moyenné sur tous les coins disposant d'un return_pct non NULL ce jour.
    n_obs = nombre de coins avec return_pct non NULL (pas le nombre de relevés).

  RETURN J+1 :
    LEAD(avg_return_pct) OVER (ORDER BY value_date) : rendement du lendemain.
    NULL si aucune donnée de marché n'existe le lendemain.

  JOINTURE :
    stg_fear_greed.value_date = agg_daily.date_key (DATE UTC, même convention).
    LEFT JOIN : les jours Fear & Greed sans données de marché donnent NULL.

  ⚠️  AVERTISSEMENT (voir schema.yml) :
    Corrélation ≠ causalité.
    L'échantillon est court au démarrage (< 30 jours) : les moyennes sont peu
    robustes et ne doivent pas être utilisées pour des décisions d'investissement.

  MATÉRIALISATION : table (rebuild complet requis, volume négligeable).
*/

WITH daily_returns AS (

    -- Rendements journaliers par coin (close-to-close, en %)
    SELECT
        date_key,
        coin_id,
        return_pct
    FROM {{ ref('agg_daily') }}
    WHERE return_pct IS NOT NULL

),

daily_avg AS (

    -- Moyenne inter-coins par jour
    -- n_obs = nombre de coins avec return_pct non NULL
    SELECT
        date_key,
        AVG(return_pct)  AS avg_return_pct,
        COUNT(coin_id)   AS n_obs

    FROM daily_returns
    GROUP BY date_key

),

joined AS (

    SELECT
        fg.value_date,
        fg.value                                     AS fear_greed_value,
        fg.value_classification,
        da.avg_return_pct,
        da.n_obs,

        -- Rendement J+1 (close-to-close du lendemain)
        LEAD(da.avg_return_pct) OVER (ORDER BY fg.value_date) AS avg_return_pct_next_day

    FROM {{ ref('stg_fear_greed') }} fg
    LEFT JOIN daily_avg da
        ON fg.value_date = da.date_key

)

SELECT
    value_date,
    fear_greed_value,
    value_classification,
    avg_return_pct,
    avg_return_pct_next_day,
    n_obs
FROM joined
ORDER BY value_date
