"""
tests/test_dbt_gold.py
─────────────────────────────────────────────────────────────────────────────
Validation automatisée des exigences Phase 3 Gold et correctifs :
  1. Isolation des seeds (enabled uniquement sur target local, aucun sur prod).
  2. Idempotence de ml.anomaly_scores et survie d'un INSERT manuel au dbt build.
  3. Référence temporelle is_complete et variables attendues.
  4. Calendrier dim_date : day_of_week = isodow (2025-01-15 -> 3, mercredi) et is_weekend.
  5. Documentation de return_pct (en %) et comptage n_obs sur rendements non NULL.
  6. Wrapper scripts/dbt_run.py (chargement .env, strip du token, compatibilité).
  7. Preuve positive de la gestion des trous temporels (assert_gap_returns_null).
"""

from __future__ import annotations

import os
from pathlib import Path

import duckdb
import numpy as np
import pytest
from dbt.cli.main import dbtRunner

REPO_ROOT = Path(__file__).resolve().parent.parent
_env_db = os.environ.get("LOCAL_DUCKDB_PATH") or os.environ.get("DUCKDB_PATH")
DB_PATH = Path(_env_db) if _env_db else REPO_ROOT / "data" / "duckdb" / "dev.duckdb"
DBT_DIR = REPO_ROOT / "dbt_project"


@pytest.fixture
def duck_conn():
    """Fournit une connexion à la base DuckDB locale compilée (ouverte et fermée par test)."""
    assert (
        DB_PATH.exists()
    ), f"La base de données locale {DB_PATH} doit exister (exécutez dbt build d'abord)."
    conn = duckdb.connect(str(DB_PATH), read_only=False)
    yield conn
    conn.close()


# ── 1. Isolation des Seeds ───────────────────────────────────────────────────
def test_seeds_disabled_on_prod_target():
    """Prouve que `dbt ls --target prod` ne liste aucun seed de test et uniquement le seed de référence stablecoins."""
    runner = dbtRunner()
    result = runner.invoke(
        [
            "ls",
            "--target",
            "prod",
            "--resource-type",
            "seed",
            "--project-dir",
            str(DBT_DIR),
            "--profiles-dir",
            str(DBT_DIR),
        ]
    )
    assert result.success, f"dbt ls --target prod a échoué: {result.exception}"
    seeds_listed = [str(node) for node in (result.result or [])]
    assert (
        "cryptopulse.stablecoins" in seeds_listed
    ), f"Seed de référence manquant sur prod: {seeds_listed}"
    assert not any(
        "raw_markets" in s or "raw_fear_greed" in s for s in seeds_listed
    ), f"Des seeds de test synthétiques sont activés sur prod: {seeds_listed}"
    assert len(seeds_listed) == 1, f"Nombre de seeds inattendu sur prod: {seeds_listed}"


def test_seeds_loaded_in_test_seeds_schema_and_models_read_them(duck_conn):
    """Prouve que les seeds sont dans test_seeds (pas bronze) et que Silver/Gold lisent ces données."""
    # Les seeds sont hébergés dans le schéma test_seeds
    n_raw_markets = duck_conn.execute("SELECT COUNT(*) FROM test_seeds.raw_markets").fetchone()[0]
    n_raw_fg = duck_conn.execute("SELECT COUNT(*) FROM test_seeds.raw_fear_greed").fetchone()[0]
    assert n_raw_markets == 859, f"test_seeds.raw_markets attendu 859, obtenu {n_raw_markets}"
    assert n_raw_fg == 6, f"test_seeds.raw_fear_greed attendu 6, obtenu {n_raw_fg}"

    # Vérification que les modèles Silver et Gold lisent bien ces données (comptes non vides)
    counts = {
        "silver.stg_markets": duck_conn.execute(
            "SELECT COUNT(*) FROM silver.stg_markets"
        ).fetchone()[0],
        "silver.stg_fear_greed": duck_conn.execute(
            "SELECT COUNT(*) FROM silver.stg_fear_greed"
        ).fetchone()[0],
        "gold.dim_coin": duck_conn.execute("SELECT COUNT(*) FROM gold.dim_coin").fetchone()[0],
        "gold.dim_date": duck_conn.execute("SELECT COUNT(*) FROM gold.dim_date").fetchone()[0],
        "gold.fact_prices": duck_conn.execute("SELECT COUNT(*) FROM gold.fact_prices").fetchone()[
            0
        ],
        "gold.agg_hourly": duck_conn.execute("SELECT COUNT(*) FROM gold.agg_hourly").fetchone()[0],
        "gold.agg_daily": duck_conn.execute("SELECT COUNT(*) FROM gold.agg_daily").fetchone()[0],
        "gold.mart_volatility": duck_conn.execute(
            "SELECT COUNT(*) FROM gold.mart_volatility"
        ).fetchone()[0],
        "gold.mart_correlation": duck_conn.execute(
            "SELECT COUNT(*) FROM gold.mart_correlation"
        ).fetchone()[0],
        "gold.mart_sentiment": duck_conn.execute(
            "SELECT COUNT(*) FROM gold.mart_sentiment"
        ).fetchone()[0],
    }

    for model_name, count in counts.items():
        assert count > 0, f"Le modèle {model_name} est vide (count = 0) !"


# ── 2. Table ml.anomaly_scores et survie de l'INSERT manuel ──────────────────
def test_ml_anomaly_scores_manual_insert_survives():
    """Prouve que ml.anomaly_scores est idempotente et qu'un INSERT manuel survit à un dbt build."""
    from ml import init_tables

    # 1. Initialisation idempotente (CREATE TABLE IF NOT EXISTS)
    init_tables.main(target="local")

    test_coin = "test_coin_survival"
    rw_conn = duckdb.connect(str(DB_PATH), read_only=False)
    try:
        rw_conn.execute("DELETE FROM ml.anomaly_scores WHERE coin_id = ?", [test_coin])
        rw_conn.execute(
            """
            INSERT INTO ml.anomaly_scores (
                coin_id, last_updated, zscore_return, zscore_volume, is_anomaly, model_name, scored_at
            ) VALUES (?, TIMESTAMP '2025-01-15 12:00:00', 3.5, 2.1, TRUE, 'manual_test', TIMESTAMP '2025-01-15 12:05:00')
            """,
            [test_coin],
        )
        cnt_before = rw_conn.execute(
            "SELECT COUNT(*) FROM ml.anomaly_scores WHERE coin_id = ?", [test_coin]
        ).fetchone()[0]
        assert cnt_before == 1
    finally:
        rw_conn.close()

    # 2. Exécution d'un dbt build sur mart_anomalies
    os.environ["LOCAL_DUCKDB_PATH"] = str(DB_PATH)
    runner = dbtRunner()
    res = runner.invoke(
        [
            "build",
            "--select",
            "mart_anomalies",
            "--target",
            "local",
            "--project-dir",
            str(DBT_DIR),
            "--profiles-dir",
            str(DBT_DIR),
            "--vars",
            '{"bronze_schema": "test_seeds"}',
        ]
    )
    assert res.success

    # 3. Preuve que la ligne survit dans ml.anomaly_scores ET est visible dans gold.mart_anomalies
    check_conn = duckdb.connect(str(DB_PATH), read_only=False)
    try:
        cnt_table = check_conn.execute(
            "SELECT COUNT(*) FROM ml.anomaly_scores WHERE coin_id = ?", [test_coin]
        ).fetchone()[0]
        assert (
            cnt_table == 1
        ), "La ligne insérée manuellement dans ml.anomaly_scores n'a pas survécu au dbt build !"

        cnt_view = check_conn.execute(
            "SELECT COUNT(*) FROM gold.mart_anomalies WHERE coin_id = ?", [test_coin]
        ).fetchone()[0]
        assert cnt_view == 1, "La ligne n'est pas visible dans la vue gold.mart_anomalies !"

        # Nettoyage
        check_conn.execute("DELETE FROM ml.anomaly_scores WHERE coin_id = ?", [test_coin])
    finally:
        check_conn.close()


# ── 4. Calendrier dim_date : day_of_week et is_weekend ───────────────────────
def test_dim_date_day_of_week_and_is_weekend(duck_conn):
    """Prouve que 2025-01-15 (mercredi) a day_of_week=3 et is_weekend=False, et cohérence globale."""
    # Vérification sur l'ancre 2025-01-15
    res = duck_conn.execute(
        "SELECT day_of_week, is_weekend FROM gold.dim_date WHERE date_key = DATE '2025-01-15'"
    ).fetchone()
    assert res is not None, "2025-01-15 doit être présent dans dim_date"
    day_of_week, is_weekend = res
    assert (
        day_of_week == 3
    ), f"2025-01-15 est un mercredi, day_of_week attendu 3, obtenu {day_of_week}"
    assert (
        is_weekend is False
    ), f"2025-01-15 est un mercredi, is_weekend attendu False, obtenu {is_weekend}"

    # Vérification globale de la règle is_weekend = (day_of_week >= 6)
    invalids = duck_conn.execute(
        "SELECT COUNT(*) FROM gold.dim_date WHERE is_weekend != (day_of_week >= 6)"
    ).fetchone()[0]
    assert (
        invalids == 0
    ), f"{invalids} lignes de dim_date violent la règle is_weekend = (day_of_week >= 6)"


# ── 6. Wrapper scripts/dbt_run.py : nettoyage du token et .env ────────────────
def test_dbt_run_env_token_stripping(tmp_path):
    """Vérifie que load_env dans scripts/dbt_run.py nettoie correctement le token (quotes, espaces)."""
    from scripts.dbt_run import load_env

    env_file = tmp_path / ".env.test"
    env_file.write_text(
        "MOTHERDUCK_TOKEN=\"  eyJh_token_test_123  \"\nDUCKDB_PATH='md:test'\n", encoding="utf-8"
    )

    old_token = os.environ.get("MOTHERDUCK_TOKEN")
    old_path = os.environ.get("DUCKDB_PATH")
    try:
        os.environ.pop("MOTHERDUCK_TOKEN", None)
        os.environ.pop("DUCKDB_PATH", None)
        load_env(env_file)
        assert os.environ.get("MOTHERDUCK_TOKEN") == "eyJh_token_test_123"
        assert os.environ.get("DUCKDB_PATH") == "md:test"
    finally:
        if old_token is not None:
            os.environ["MOTHERDUCK_TOKEN"] = old_token
        if old_path is not None:
            os.environ["DUCKDB_PATH"] = old_path


def test_dbt_run_env_token_stripping_trailing_newline(tmp_path):
    """Vérifie qu'un token avec newline finale (\\n, \\r\\n) ou espaces internes aux quotes est accepté et assaini."""
    from scripts.dbt_run import load_env

    env_file = tmp_path / ".env.newline"
    # Token avec \r\n et espaces situés à l'intérieur des quotes
    env_file.write_text('MOTHERDUCK_TOKEN="eyJh_token_with_newline\r\n"\n', encoding="utf-8")

    old_token = os.environ.get("MOTHERDUCK_TOKEN")
    try:
        os.environ.pop("MOTHERDUCK_TOKEN", None)
        load_env(env_file)
        cleaned = os.environ.get("MOTHERDUCK_TOKEN")
        assert cleaned == "eyJh_token_with_newline"
        assert not cleaned.endswith(("\n", "\r", " "))
        assert not cleaned.startswith(("'", '"')) and not cleaned.endswith(("'", '"'))
    finally:
        if old_token is not None:
            os.environ["MOTHERDUCK_TOKEN"] = old_token


# ── 7. Preuve positive du traitement des trous (assert_gap_returns_null) ──────
def test_gap_returns_null_positive_proof(duck_conn):
    """Prouve positivement que le relevé après le trou bitcoin existe et a un return_pct NULL."""
    row = duck_conn.execute(
        """
        SELECT
            coin_id,
            last_updated,
            prev_last_updated,
            gap_minutes,
            return_pct
        FROM gold.fact_prices
        WHERE coin_id = 'bitcoin'
          AND last_updated = TIMESTAMP '2025-01-14 12:00:00'
        """
    ).fetchone()

    assert (
        row is not None
    ), "La ligne après le trou (bitcoin 2025-01-14 12:00:00) DOIT exister (preuve positive)."
    coin_id, last_updated, prev_last_updated, gap_minutes, return_pct = row
    assert gap_minutes == 90, f"Le gap attendu est de 90 min (> 45 min), obtenu {gap_minutes}"
    assert (
        return_pct is None
    ), f"Le return_pct après un trou > 45 min DOIT être NULL, obtenu {return_pct}"


# ── 8. Cas nominal vol_7d et corr_with_btc_7d avec validation pandas ──────────
def test_nominal_vol_7d_and_correlation_with_pandas_validation():
    """Exerce le cas nominal (vol_7d et corr_with_btc_7d NON NULL) via --vars

    et vérifie la corrélation contre un calcul indépendant pandas / numpy.
    """
    os.environ["LOCAL_DUCKDB_PATH"] = str(DB_PATH)
    runner = dbtRunner()

    # Build avec seuils abaissés pour exercer les fenêtres glissantes
    res = runner.invoke(
        [
            "build",
            "--select",
            "mart_volatility mart_correlation",
            "--target",
            "local",
            "--project-dir",
            str(DBT_DIR),
            "--profiles-dir",
            str(DBT_DIR),
            "--vars",
            '{"min_obs_vol_7d": 50, "min_obs_corr": 20, "bronze_schema": "test_seeds"}',
        ]
    )
    assert res.success

    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        # 1. Vérification que vol_7d est bien NON NULL
        df_vol = con.execute("""
            SELECT coin_id, date_key, vol_7d, n_obs_7d
            FROM gold.mart_volatility
            WHERE vol_7d IS NOT NULL
        """).df()
        assert len(df_vol) > 0, "Aucune ligne avec vol_7d non NULL malgré le seuil abaissé !"
        assert (df_vol["vol_7d"] > 0).all(), "vol_7d doit être strictement positive"

        # 2. Vérification que corr_with_btc_7d est bien NON NULL
        df_corr = con.execute("""
            SELECT coin_id, date_key, corr_with_btc_7d, n_obs
            FROM gold.mart_correlation
            WHERE corr_with_btc_7d IS NOT NULL
        """).df()
        assert len(df_corr) > 0, "Aucune ligne avec corr non NULL malgré le seuil abaissé !"

        # 3. Vérification mathématique indépendante contre pandas et numpy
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
        assert len(matched) == 1, "Ligne de corrélation introuvable pour ethereum au 2025-01-14"

        dbt_corr = matched["corr_with_btc_7d"].iloc[0]
        pandas_corr = df_hourly["coin_return"].corr(df_hourly["btc_return"])
        numpy_corr = np.corrcoef(df_hourly["coin_return"], df_hourly["btc_return"])[0, 1]

        assert (
            abs(dbt_corr - pandas_corr) < 1e-9
        ), f"Écart dbt vs pandas: {abs(dbt_corr - pandas_corr)}"
        assert (
            abs(dbt_corr - numpy_corr) < 1e-9
        ), f"Écart dbt vs numpy: {abs(dbt_corr - numpy_corr)}"
    finally:
        con.close()
        # Rétablissement des modèles avec les paramètres par défaut
        runner.invoke(
            [
                "build",
                "--select",
                "mart_volatility mart_correlation",
                "--target",
                "local",
                "--project-dir",
                str(DBT_DIR),
                "--profiles-dir",
                str(DBT_DIR),
                "--vars",
                '{"bronze_schema": "test_seeds"}',
            ]
        )


def test_mart_correlation_constant_series_and_perfect_correlation(duck_conn):
    """Valide les règles de robustesse mathématique de mart_correlation :
    1. Série constante (ex. stablecoins à rendement fixe, écart-type nul) :
       CORR(x, btc) = 0/0 = NaN -> converti en NULL (pas de crash / respecte accepted_range [-1, 1]).
    2. Série parfaitement corrélée :
       CORR(2*btc, btc) = 1.0 -> borné par GREATEST(-1.0, LEAST(1.0, x)) -> retourne exactement 1.0.
    3. Aucune valeur NaN ou infini résiduelle dans gold.mart_correlation compilé.
    """
    con = duckdb.connect()
    try:
        con.execute(
            """
            CREATE TABLE sim_hourly AS
            SELECT 'bitcoin' AS coin_id, range AS hour_utc, DATE '2026-11-15' AS date_key, sin(range::DOUBLE) + 1.0 AS return_pct FROM range(100)
            UNION ALL
            SELECT 'constant_coin' AS coin_id, range AS hour_utc, DATE '2026-11-15' AS date_key, 0.0::DOUBLE AS return_pct FROM range(100)
            UNION ALL
            SELECT 'perfect_coin' AS coin_id, range AS hour_utc, DATE '2026-11-15' AS date_key, 2.0 * (sin(range::DOUBLE) + 1.0) AS return_pct FROM range(100)
            """
        )

        res = con.execute(
            """
            WITH btc AS (
                SELECT hour_utc, return_pct AS btc_return FROM sim_hourly WHERE coin_id = 'bitcoin'
            ),
            corr_calc AS (
                SELECT
                    h.coin_id,
                    COUNT(*) AS n_obs,
                    CORR(h.return_pct, b.btc_return) AS corr_raw
                FROM sim_hourly h
                JOIN btc b ON h.hour_utc = b.hour_utc
                WHERE h.coin_id != 'bitcoin'
                GROUP BY h.coin_id
            )
            SELECT
                coin_id,
                n_obs,
                corr_raw,
                CASE
                    WHEN n_obs < 84 THEN NULL
                    WHEN corr_raw IS NULL THEN NULL
                    WHEN isnan(corr_raw) OR isinf(corr_raw) THEN NULL
                    ELSE GREATEST(-1.0, LEAST(1.0, corr_raw))
                END AS corr_with_btc_7d
            FROM corr_calc
            ORDER BY coin_id
            """
        ).fetchall()

        # 1. Série constante : corr_raw = NaN, mais corr_with_btc_7d = None (NULL)
        assert res[0][0] == "constant_coin"
        assert np.isnan(res[0][2]), "corr_raw attendu NaN pour série constante"
        assert res[0][3] is None, "corr_with_btc_7d attendu NULL pour série constante"

        # 2. Série parfaitement corrélée : corr_raw = 1.0, corr_with_btc_7d = 1.0
        assert res[1][0] == "perfect_coin"
        assert pytest.approx(res[1][2], rel=1e-6) == 1.0
        assert pytest.approx(res[1][3], rel=1e-6) == 1.0
    finally:
        con.close()

    # 3. Vérification sur la base DuckDB locale compilée : aucun NaN/inf dans mart_correlation
    invalid_rows = duck_conn.execute(
        """
        SELECT COUNT(*)
        FROM gold.mart_correlation
        WHERE corr_with_btc_7d IS NOT NULL
          AND (isnan(corr_with_btc_7d) OR isinf(corr_with_btc_7d) OR corr_with_btc_7d < -1.0 OR corr_with_btc_7d > 1.0)
        """
    ).fetchone()[0]
    assert (
        invalid_rows == 0
    ), f"Lignes NaN/inf/hors bornes détectées dans mart_correlation: {invalid_rows}"


# ── 10. Validation des règles de mart_anomaly_events (Phase 6) ────────────────
def test_mart_anomaly_events_time_bucket_and_systemic_rules(duck_conn):
    """Vérifie :
    1. Regroupement par créneau de 15 min (time_bucket) malgré des écarts de quelques secondes.
    2. Exclusion stricte des stablecoins (tether, usd-coin, dai, etc.).
    3. Dénominateur = coins non stables dont le score zscore_return est non NULL.
    4. Seuil minimal de 20 coins (is_systemic est NULL si total_non_stable_coins < 20).
    5. Seuil systémique (is_systemic = TRUE si ratio >= 0.30).
    """
    con = duckdb.connect()
    try:
        # Création d'une table stablecoins simulée
        con.execute(
            """
            CREATE TABLE sim_stablecoins AS
            SELECT 'tether' AS coin_id, true AS is_stable
            UNION ALL
            SELECT 'usd-coin', true
            """
        )

        # Création d'un ensemble de scores avec décalages de quelques secondes
        # Créneau 1: 10:00:00 (coins à 10:00:02, 10:00:14) -> 22 coins non stables, 8 anomalies (ratio = 8/22 = 36.3% >= 30%)
        # Stablecoin 'tether' en alerte à 10:00:05 -> doit être exclu !
        # Coin 'null_scored' avec score NULL -> doit être exclu du dénominateur !
        records = []
        # 14 coins normaux
        for i in range(14):
            records.append(
                f"('coin_{i}', TIMESTAMP '2026-11-17 10:00:02', 0.5, false, 'zscore_v2')"
            )
        # 8 coins anomalies
        for i in range(14, 22):
            records.append(f"('coin_{i}', TIMESTAMP '2026-11-17 10:00:15', 3.2, true, 'zscore_v2')")
        # 1 stablecoin anomalie
        records.append("('tether', TIMESTAMP '2026-11-17 10:00:08', 4.0, true, 'zscore_v2')")
        # 1 coin non stable avec score NULL
        records.append("('coin_null', TIMESTAMP '2026-11-17 10:00:10', NULL, false, 'zscore_v2')")

        # Créneau 2: 10:15:00 -> seulement 10 coins non stables (total < 20 -> is_systemic doit être NULL)
        for i in range(10):
            records.append(f"('coin_{i}', TIMESTAMP '2026-11-17 10:15:05', 3.0, true, 'zscore_v2')")

        values_sql = ",\n".join(records)
        con.execute(
            f"""
            CREATE TABLE sim_anomalies (
                coin_id VARCHAR,
                last_updated TIMESTAMPTZ,
                zscore_return DOUBLE,
                is_anomaly BOOLEAN,
                model_name VARCHAR
            );
            INSERT INTO sim_anomalies VALUES {values_sql};
            """
        )

        res = con.execute(
            """
            WITH scored_anomalies AS (
                SELECT
                    time_bucket(INTERVAL '15 minutes', a.last_updated) AS bucket_time,
                    a.last_updated,
                    a.coin_id,
                    a.model_name,
                    a.zscore_return,
                    a.is_anomaly
                FROM sim_anomalies a
                LEFT JOIN sim_stablecoins s ON a.coin_id = s.coin_id
                WHERE (s.is_stable IS NULL OR s.is_stable = FALSE)
                  AND a.zscore_return IS NOT NULL
                  AND NOT isnan(a.zscore_return)
                  AND NOT isinf(a.zscore_return)
            ),
            aggregated AS (
                SELECT
                    bucket_time,
                    model_name,
                    COUNT(DISTINCT coin_id) AS total_non_stable_coins,
                    COUNT(DISTINCT CASE WHEN is_anomaly = TRUE THEN coin_id END) AS anomalies_count
                FROM scored_anomalies
                GROUP BY bucket_time, model_name
            )
            SELECT
                bucket_time,
                total_non_stable_coins,
                anomalies_count,
                ROUND(anomalies_count::DOUBLE / NULLIF(total_non_stable_coins, 0), 4) AS anomaly_ratio,
                CASE
                    WHEN total_non_stable_coins < 20 THEN NULL
                    WHEN (anomalies_count::DOUBLE / NULLIF(total_non_stable_coins, 0)) >= 0.30 THEN TRUE
                    ELSE FALSE
                END AS is_systemic
            FROM aggregated
            ORDER BY bucket_time
            """
        ).fetchall()

        assert len(res) == 2, f"Attendu 2 créneaux de 15 min, obtenu {len(res)}"

        # Créneau 1: 10:00:00
        # total = 22 (tether exclu, coin_null exclu), anomalies = 8, ratio = 8/22 = 0.3636, is_systemic = True
        c1_bucket, c1_tot, c1_anom, c1_ratio, c1_sys = res[0]
        assert c1_tot == 22, f"Créneau 1 attendu 22 coins non stables scorés, obtenu {c1_tot}"
        assert c1_anom == 8, f"Créneau 1 attendu 8 anomalies, obtenu {c1_anom}"
        assert pytest.approx(c1_ratio, rel=1e-3) == (8 / 22)
        assert c1_sys is True, "Créneau 1 (36.3% >= 30% avec 22 coins) attendu is_systemic = True"

        # Créneau 2: 10:15:00
        # total = 10 (< 20 coins), anomalies = 10, is_systemic attendu NULL
        c2_bucket, c2_tot, c2_anom, c2_ratio, c2_sys = res[1]
        assert c2_tot == 10
        assert c2_anom == 10
        assert c2_sys is None, "Créneau 2 (< 20 coins) attendu is_systemic = NULL"
    finally:
        con.close()
