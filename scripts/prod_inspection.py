"""
scripts/prod_inspection.py
─────────────────────────────────────────────────────────────────────────────
Inspecte MotherDuck (prod) avant / après le dbt build :
  - Comptage bronze.raw_markets (avant / après)
  - Vérification COUNT(*) fact_prices == silver.stg_markets
  - Vérification réconciliation SUM(n_records) agg_daily == COUNT(*) fact_prices
  - Vérification de l'absence du schéma test_seeds en prod
  - Extraction de 5 lignes réelles de chaque mart
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

import duckdb  # noqa: E402

from scripts.dbt_run import load_env  # noqa: E402


def get_prod_connection():
    repo_root = Path(__file__).resolve().parent.parent
    load_env(repo_root / ".env")
    token = os.environ.get("MOTHERDUCK_TOKEN", "").strip().strip("\"'")
    assert token, "MOTHERDUCK_TOKEN manquant"
    return duckdb.connect("md:cryptopulse", config={"motherduck_token": token})


def count_bronze() -> int:
    con = get_prod_connection()
    try:
        cnt = con.execute("SELECT COUNT(*) FROM bronze.raw_markets").fetchone()[0]
        return cnt
    finally:
        con.close()


def run_full_inspection(cnt_bronze_before: int | None = None):
    con = get_prod_connection()
    try:
        print("================ MOTHERDUCK PROD INSPECTION ================")

        # 1. bronze.raw_markets avant vs après
        cnt_bronze_after = con.execute("SELECT COUNT(*) FROM bronze.raw_markets").fetchone()[0]
        print(f"COUNT(bronze.raw_markets) AVANT build : {cnt_bronze_before}")
        print(f"COUNT(bronze.raw_markets) APRÈS build : {cnt_bronze_after}")
        if cnt_bronze_before is not None:
            assert (
                cnt_bronze_before == cnt_bronze_after
            ), "ERREUR : bronze.raw_markets a été modifiée par le build !"
            print("=> Validé : la table bronze.raw_markets est STRICTEMENT INTACTE.")

        # 2. COUNT(*) fact_prices vs silver.stg_markets
        cnt_fact = con.execute("SELECT COUNT(*) FROM gold.fact_prices").fetchone()[0]
        cnt_silver = con.execute("SELECT COUNT(*) FROM silver.stg_markets").fetchone()[0]
        print(f"\nCOUNT(gold.fact_prices)   : {cnt_fact}")
        print(f"COUNT(silver.stg_markets) : {cnt_silver}")
        assert (
            cnt_fact == cnt_silver
        ), f"Incohérence : fact_prices ({cnt_fact}) != stg_markets ({cnt_silver})"
        print("=> Validé : COUNT(*) fact_prices == COUNT(*) silver.stg_markets.")

        # 3. Réconciliation SUM(n_records) agg_daily vs COUNT(*) fact_prices
        sum_agg_daily = con.execute("SELECT SUM(n_records) FROM gold.agg_daily").fetchone()[0]
        print(f"\nSUM(n_records) gold.agg_daily : {sum_agg_daily}")
        print(f"COUNT(*) gold.fact_prices     : {cnt_fact}")
        assert (
            sum_agg_daily == cnt_fact
        ), f"Incohérence réconciliation : {sum_agg_daily} != {cnt_fact}"
        print("=> Validé : Réconciliation exacte SUM(agg_daily.n_records) == COUNT(fact_prices).")

        # 4. Vérification qu'aucun schéma test_seeds n'existe en prod
        schemas = [
            r[0]
            for r in con.execute("SELECT schema_name FROM information_schema.schemata").fetchall()
        ]
        print(f"\nSchémas présents sur MotherDuck : {schemas}")
        assert "test_seeds" not in schemas, "ERREUR : le schéma test_seeds a été créé sur prod !"
        print("=> Validé : AUCUN schéma test_seeds n'a été créé sur MotherDuck.")

        # 5. 5 lignes de chaque mart
        marts = [
            (
                "gold.mart_volatility",
                "SELECT coin_id, date_key, vol_24h, n_obs_24h, vol_7d, n_obs_7d, rank_vol_24h FROM gold.mart_volatility ORDER BY date_key DESC, rank_vol_24h LIMIT 5",
            ),
            (
                "gold.mart_correlation",
                "SELECT coin_id, date_key, corr_with_btc_7d, n_obs FROM gold.mart_correlation ORDER BY date_key DESC, coin_id LIMIT 5",
            ),
            (
                "gold.mart_sentiment",
                "SELECT value_date, fear_greed_value, value_classification, avg_return_pct, avg_return_pct_next_day, n_obs FROM gold.mart_sentiment ORDER BY value_date DESC LIMIT 5",
            ),
            (
                "gold.mart_anomalies",
                "SELECT coin_id, last_updated, zscore_return, zscore_volume, is_anomaly, model_name, scored_at FROM gold.mart_anomalies LIMIT 5",
            ),
        ]

        for mart_name, sql in marts:
            print(f"\n--- 5 lignes réelles de {mart_name} ---")
            df = con.execute(sql).df()
            if len(df) == 0:
                print("(0 ligne - table/vue vide au stade actuel)")
            else:
                print(df.to_string(index=False))

    finally:
        con.close()


if __name__ == "__main__":
    import sys

    if "--before" in sys.argv:
        print(f"COUNT_BEFORE={count_bronze()}")
    else:
        before_val = None
        if "--after" in sys.argv:
            idx = sys.argv.index("--after")
            if idx + 1 < len(sys.argv):
                before_val = int(sys.argv[idx + 1])
        run_full_inspection(cnt_bronze_before=before_val)
