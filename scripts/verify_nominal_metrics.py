"""
scripts/verify_nominal_metrics.py
─────────────────────────────────────────────────────────────────────────────
Exerce le cas nominal de vol_7d et corr_with_btc_7d en abaissant temporairement
les seuils via variables dbt (--vars), et vérifie la corrélation contre
un calcul indépendant pandas / numpy.
"""

from __future__ import annotations

import os
from pathlib import Path

import duckdb
import numpy as np
from dbt.cli.main import dbtRunner


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    dbt_dir = repo_root / "dbt_project"
    db_path = repo_root / "data" / "duckdb" / "dev.duckdb"
    os.environ["LOCAL_DUCKDB_PATH"] = str(db_path)

    # 1. dbt build avec seuils abaissés pour exercer les fenêtres multi-jours
    runner = dbtRunner()
    res = runner.invoke(
        [
            "build",
            "--select",
            "mart_volatility mart_correlation",
            "--target",
            "local",
            "--project-dir",
            str(dbt_dir),
            "--profiles-dir",
            str(dbt_dir),
            "--vars",
            '{"min_obs_vol_7d": 50, "min_obs_corr": 20, "bronze_schema": "test_seeds"}',
        ]
    )
    assert res.success, f"dbt build a échoué: {res.exception}"

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        print("=== Lignes NON-NULL de mart_volatility (seuil vol_7d abaissé à 50) ===")
        df_vol = con.execute("""
            SELECT coin_id, date_key, vol_24h, n_obs_24h, vol_7d, n_obs_7d, rank_vol_7d
            FROM gold.mart_volatility
            WHERE vol_7d IS NOT NULL
            ORDER BY date_key, rank_vol_7d
        """).df()
        print(df_vol.to_string(index=False))

        print("\n=== Lignes NON-NULL de mart_correlation (seuil corr abaissé à 20) ===")
        df_corr = con.execute("""
            SELECT coin_id, date_key, corr_with_btc_7d, n_obs
            FROM gold.mart_correlation
            WHERE corr_with_btc_7d IS NOT NULL
            ORDER BY date_key, coin_id
        """).df()
        print(df_corr.to_string(index=False))

        # 2. Vérification indépendante avec pandas et numpy sur Ethereum au 2025-01-14
        target_coin = "ethereum"
        target_date_str = "2025-01-14"

        df_hourly = con.execute(
            """
            SELECT
                h.hour_utc,
                h.return_pct AS coin_return,
                b.return_pct AS btc_return
            FROM gold.agg_hourly h
            JOIN gold.agg_hourly b
                ON h.hour_utc = b.hour_utc
               AND b.coin_id = 'bitcoin'
            WHERE h.coin_id = ?
              AND CAST(h.hour_utc AS DATE) BETWEEN DATE '2025-01-14' - INTERVAL 6 DAY AND DATE '2025-01-14'
              AND h.return_pct IS NOT NULL
              AND b.return_pct IS NOT NULL
            ORDER BY h.hour_utc
        """,
            [target_coin],
        ).df()

        df_corr["date_key_str"] = df_corr["date_key"].astype(str)
        matched = df_corr[
            (df_corr["coin_id"] == target_coin) & (df_corr["date_key_str"] == target_date_str)
        ]
        dbt_corr = matched["corr_with_btc_7d"].iloc[0]

        pandas_corr = df_hourly["coin_return"].corr(df_hourly["btc_return"])
        numpy_corr = np.corrcoef(df_hourly["coin_return"], df_hourly["btc_return"])[0, 1]

        print(
            f"\n=== Vérification mathématique indépendante ({target_coin} au {target_date_str}) ==="
        )
        print(f"Heures communes analysées  : {len(df_hourly)}")
        print(f"Corrélation dbt (DuckDB)   : {dbt_corr:.10f}")
        print(f"Corrélation pandas (.corr) : {pandas_corr:.10f}")
        print(f"Corrélation numpy (corrcoef): {numpy_corr:.10f}")
        diff = abs(dbt_corr - pandas_corr)
        print(f"Écart absolu dbt vs pandas : {diff:.2e}")
        assert diff < 1e-9, f"Écart de corrélation trop élevé: {diff}"
        print("=> Validation mathématique réussie (écart < 1e-9).")

    finally:
        con.close()
        # Rétablissement des seuils par défaut
        runner.invoke(
            [
                "build",
                "--select",
                "mart_volatility mart_correlation",
                "--target",
                "local",
                "--project-dir",
                str(dbt_dir),
                "--profiles-dir",
                str(dbt_dir),
                "--vars",
                '{"bronze_schema": "test_seeds"}',
            ]
        )


if __name__ == "__main__":
    main()
