{{
    config(
        materialized='view',
        schema='gold'
    )
}}

/*
  mart_anomalies – Phase 3 Gold
  ─────────────────────────────────────────────────────────────────────────────
  Vue sur ml.anomaly_scores (table gérée hors dbt par ml/init_tables.py).

  POURQUOI UNE VIEW ET PAS UNE TABLE ?
    La table ml.anomaly_scores est créée et alimentée par le script Phase 5
    (ml/anomaly_detection.py). dbt ne doit jamais la recréer ni la vider.
    Une VIEW SELECT garantit :
      - dbt build recrée uniquement la vue (CREATE OR REPLACE VIEW), pas la table.
      - Les lignes insérées par Phase 5 survivent à tout `dbt build`.
    Preuve : `CREATE OR REPLACE VIEW` ne contient aucun DDL sur la table source.

  IDEMPOTENCE :
    ml/init_tables.py utilise CREATE TABLE IF NOT EXISTS → appel répété = no-op.
    dbt build recrée la VIEW → appel répété = identique.
    Un INSERT manuel dans ml.anomaly_scores survit à tout dbt build.

  SCHÉMA CIBLE :
    coin_id, last_updated, zscore_return, zscore_volume, is_anomaly,
    model_name, scored_at.
    Alimenté en Phase 5. Vide jusqu'à cette phase.

  LINEAGE :
    ml.anomaly_scores → mart_anomalies (view)
    La source 'ml' est déclarée dans sources.yml pour que dbt docs génère
    le lineage complet.
*/

SELECT
    coin_id,
    last_updated,
    zscore_return,
    zscore_volume,
    is_anomaly,
    model_name,
    scored_at
FROM {{ source('ml', 'anomaly_scores') }}
