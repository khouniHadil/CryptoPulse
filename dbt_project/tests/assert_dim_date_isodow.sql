-- tests/assert_dim_date_isodow.sql
-- ─────────────────────────────────────────────────────────────────────────────
-- Vérifie la cohérence du calendrier dim_date :
--   1. Prouve positivement que 2025-01-15 (mercredi) a day_of_week = 3 et is_weekend = FALSE.
--      En environnement local (seeds 2025), cette date d'ancrage doit obligatoirement exister.
--   2. Vérifie sur l'ensemble de la dimension que :
--      - day_of_week est compris entre 1 et 7 (convention ISO 8601 : 1=lundi … 7=dimanche)
--      - is_weekend = (day_of_week >= 6) (samedi / dimanche)
--
-- Un résultat non vide = échec du test.
-- ─────────────────────────────────────────────────────────────────────────────

WITH check_anchor_date AS (

    -- Si 2025-01-15 est présent (ex: seeds locaux), il DOIT avoir day_of_week = 3 et is_weekend = FALSE
    SELECT
        date_key,
        day_of_week,
        is_weekend,
        '2025-01-15 has invalid day_of_week or is_weekend (expected 3, false)' AS failure_reason
    FROM {{ ref('dim_date') }}
    WHERE date_key = DATE '2025-01-15'
      AND (day_of_week != 3 OR is_weekend != FALSE)

),

check_local_presence AS (

    -- Preuve positive obligatoire pour l'environnement local
    SELECT
        DATE '2025-01-15' AS date_key,
        NULL::INTEGER     AS day_of_week,
        NULL::BOOLEAN     AS is_weekend,
        '2025-01-15 missing from dim_date in local environment' AS failure_reason
    WHERE '{{ target.name }}' = 'local'
      AND (SELECT COUNT(*) FROM {{ ref('dim_date') }} WHERE date_key = DATE '2025-01-15') = 0

),

invalid_dates AS (

    -- Cohérence sur toutes les dates (local et prod)
    SELECT
        date_key,
        day_of_week,
        is_weekend,
        'inconsistent day_of_week or is_weekend definition' AS failure_reason
    FROM {{ ref('dim_date') }}
    WHERE day_of_week NOT BETWEEN 1 AND 7
       OR is_weekend != (day_of_week >= 6)

)

SELECT * FROM check_anchor_date
UNION ALL
SELECT * FROM check_local_presence
UNION ALL
SELECT * FROM invalid_dates
