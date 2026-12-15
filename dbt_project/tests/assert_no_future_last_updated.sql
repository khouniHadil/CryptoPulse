-- tests/assert_no_future_last_updated.sql
-- ─────────────────────────────────────────────────────────────────────────────
-- Test singulier : aucun last_updated ne doit se trouver dans le futur.
--
-- Tolérance : 5 minutes (couvre les petits décalages d'horloge entre le runner
-- GitHub Actions et l'API CoinGecko, ou les timestamps arrondis par l'API).
--
-- Un résultat non vide = échec (comportement standard des tests singuliers dbt).
-- ─────────────────────────────────────────────────────────────────────────────

SELECT
    coin_id,
    last_updated,
    ingested_at,
    NOW()::TIMESTAMP                                AS current_utc,
    last_updated - NOW()::TIMESTAMP                 AS drift_ahead,
    INTERVAL '5 minutes'                            AS tolerance
FROM {{ ref('stg_markets') }}
WHERE last_updated > NOW()::TIMESTAMP + INTERVAL '5 minutes'
