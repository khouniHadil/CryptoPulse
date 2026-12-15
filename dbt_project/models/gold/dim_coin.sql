{{
    config(
        materialized='table',
        schema='gold'
    )
}}

/*
  dim_coin – Phase 3 Gold
  ─────────────────────────────────────────────────────────────────────────────
  Grain : 1 ligne par coin_id (dimension stable).

  MATÉRIALISATION : table
    Volume ~50 lignes max. Rebuild complet < 10 ms. SCD type 1 (écrasement) :
    on garde toujours les valeurs les plus récentes de symbol et name.
    Pas de surrogate key (coin_sk) : coin_id est un identifiant stable fourni
    par CoinGecko (chaîne comme "bitcoin", "ethereum"). Le hash MD5 d'une clé
    déjà stable n'apporte pas de valeur — cela complique les jointures sans
    bénéfice analytique. Documenté dans PROJECT_SPEC.md.

  DONNÉES : valeurs les plus récentes (ORDER BY last_updated DESC).
*/

WITH ranked AS (

    SELECT
        coin_id,
        symbol,
        name,
        ROW_NUMBER() OVER (
            PARTITION BY coin_id
            ORDER BY last_updated DESC
        ) AS rn

    FROM {{ ref('stg_markets') }}
    WHERE coin_id IS NOT NULL

)

SELECT
    coin_id,
    symbol,
    name
FROM ranked
WHERE rn = 1
