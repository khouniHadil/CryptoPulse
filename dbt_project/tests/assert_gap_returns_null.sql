-- tests/assert_gap_returns_null.sql
-- ─────────────────────────────────────────────────────────────────────────────
-- Prouve POSITIVEMENT le traitement des discontinuités temporelles (trous) :
--   1. Prouve positivement qu'au moins une ligne après un trou temporel
--      (gap_minutes > max_gap_minutes) existe dans fact_prices.
--      Si aucune discontinuité n'est trouvée, le test échoue (test non probant).
--   2. Pour toute ligne après un tel trou, return_pct DOIT être NULL.
--      Si return_pct est non-NULL, le test échoue.
--
-- Un résultat non vide = échec du test.
-- ─────────────────────────────────────────────────────────────────────────────

WITH gap_rows AS (

    SELECT
        price_sk,
        coin_id,
        last_updated,
        prev_last_updated,
        gap_minutes,
        return_pct
    FROM {{ ref('fact_prices') }}
    WHERE gap_minutes > {{ var('max_gap_minutes') }}

),

-- Échec 1 : ligne après un trou mais return_pct non NULL
invalid_returns AS (

    SELECT
        price_sk,
        coin_id,
        last_updated,
        prev_last_updated,
        gap_minutes,
        return_pct,
        'gap row has non-null return_pct' AS failure_reason
    FROM gap_rows
    WHERE return_pct IS NOT NULL

),

-- Échec 2 : absence totale de ligne après un trou (preuve positive exigée en local)
missing_gap_row AS (

    SELECT
        'NO_GAP_FOUND'                                                  AS price_sk,
        'bitcoin'                                                       AS coin_id,
        NULL::TIMESTAMP                                                 AS last_updated,
        NULL::TIMESTAMP                                                 AS prev_last_updated,
        NULL::INTEGER                                                   AS gap_minutes,
        NULL::DOUBLE                                                    AS return_pct,
        'no row with gap_minutes > max_gap_minutes exists in fact_prices' AS failure_reason
    WHERE '{{ target.name }}' = 'local'
      AND (SELECT COUNT(*) FROM gap_rows) = 0

)

SELECT * FROM invalid_returns
UNION ALL
SELECT * FROM missing_gap_row

