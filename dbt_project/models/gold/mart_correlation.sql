{{
    config(
        materialized='table',
        schema='gold'
    )
}}

/*
  mart_correlation – Phase 3 Gold
  ─────────────────────────────────────────────────────────────────────────────
  Grain : 1 coin × 1 jour UTC (coin_id + date_key).

  CORRÉLATION :
    CORR(coin.return_pct, btc.return_pct) sur les rendements HORAIRES
    (depuis agg_hourly) sur une fenêtre glissante de 7 jours.
    Rendement utilisé : return_pct de agg_hourly (close-to-close horaire, en %).
    Seules les heures où BITCOIN et le coin ont tous les deux un return_pct
    non NULL sont comptées (jointure interne sur hour_utc).
    Date de calcul = date_key (dernier jour de la fenêtre).

  SEUIL (variable dbt) :
    min_obs_corr = 84 heures communes avec bitcoin.
    84 = 7 jours × 24 h × 50 % (moitié de la fenêtre).
    En dessous : NULL (corrélation statistiquement non significative).
    Avec les seeds (3 jours × ~24 h = ~72 heures) : NULL attendu.

  BITCOIN EXCLU DU RÉSULTAT :
    La corrélation de bitcoin avec lui-même serait 1.0 par définition.
    Le modèle ne produit des lignes que pour les coins ≠ bitcoin.

  MATÉRIALISATION : table (rebuild complet requis pour les fenêtres glissantes).
*/

WITH hourly AS (

    -- Rendements horaires non NULL uniquement
    SELECT
        coin_id,
        hour_utc,
        DATE_TRUNC('day', hour_utc)::DATE AS date_key,
        return_pct
    FROM {{ ref('agg_hourly') }}
    WHERE return_pct IS NOT NULL

),

btc AS (

    SELECT
        hour_utc,
        return_pct AS btc_return
    FROM hourly
    WHERE coin_id = 'bitcoin'

),

-- Grain : (coin, date_key) pour tous les coins sauf bitcoin
coins_days AS (

    SELECT DISTINCT coin_id, date_key
    FROM hourly
    WHERE coin_id != 'bitcoin'

),

corr_calc AS (

    SELECT
        cd.coin_id,
        cd.date_key,
        COUNT(*)                                AS n_obs,
        CORR(h.return_pct, b.btc_return)        AS corr_raw

    FROM coins_days cd
    JOIN hourly h
        ON  cd.coin_id  = h.coin_id
        AND h.date_key BETWEEN cd.date_key - 6 AND cd.date_key
    JOIN btc b
        ON h.hour_utc = b.hour_utc
    GROUP BY cd.coin_id, cd.date_key

)

SELECT
    coin_id,
    date_key,
    n_obs,

    -- NULL si trop peu d'heures communes avec bitcoin ou corrélation indéterminée (série constante -> NaN)
    -- GREATEST/LEAST protège contre les dépassements d'arrondis flottants (> 1.0 ou < -1.0)
    CASE
        WHEN n_obs < {{ var('min_obs_corr') }} THEN NULL
        WHEN corr_raw IS NULL THEN NULL
        WHEN isnan(corr_raw) OR isinf(corr_raw) THEN NULL
        ELSE GREATEST(-1.0, LEAST(1.0, corr_raw))
    END AS corr_with_btc_7d

FROM corr_calc
