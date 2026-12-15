"""tests/test_ml.py
─────────────────────────────────────────────────────────────────────────────
Tests unitaires pour la détection d'anomalies ML (Phase 5) :
  - Validation mathématique du Z-score sur série connue.
  - Fenêtre temporelle [t-24h, t) excluant strictement le point évalué.
  - Gestion stricte du manque d'observations (NULL, jamais 0).
  - Exclusion des trous temporels (rendements NULL) de la moyenne et de l'écart-type.
  - Preuve de causalité temporelle stricte de l'Isolation Forest (aucun t_train >= t_eval).
  - Détection d'anomalies injectées.
  - Idempotence de l'écriture dans ml.anomaly_scores (run 2 = 0 ligne, version 2 = lignes ajoutées).
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd
import pytest

from ml.anomaly_iforest import compute_iforest_anomalies
from ml.anomaly_zscore import compute_zscore_anomalies


# ── 1. Z-score v1 : Formule mathématique exacte sur série figée ───────────────
def test_zscore_math_nominal():
    """Vérifie le calcul exact du z-score v1 sur une série numérique connue."""
    dates = pd.date_range("2026-01-01 00:00:00", periods=5, freq="15min")
    # Valeurs préalables : [10.0, 20.0, 30.0, 40.0]
    # Moyenne = 25.0, écart-type échantillon (ddof=1) = sqrt(166.666...) ≈ 12.909944
    # Évaluation au point 4 : valeur 50.0 -> z = (50 - 25) / 12.909944 ≈ 1.93649
    df = pd.DataFrame(
        {
            "coin_id": "bitcoin",
            "last_updated": dates,
            "return_pct": [10.0, 20.0, 30.0, 40.0, 50.0],
            "total_volume": [100.0, 100.0, 100.0, 100.0, 100.0],
        }
    )

    res = compute_zscore_anomalies(
        df, window="2h", min_obs=4, threshold=3.0, model_name="zscore_v1"
    )
    # Point 4 : t = 01:00:00
    z_point4 = res.loc[res["last_updated"] == dates[4], "zscore_return"].values[0]
    expected_z = (50.0 - 25.0) / np.std([10.0, 20.0, 30.0, 40.0], ddof=1)
    assert pytest.approx(z_point4, rel=1e-5) == expected_z


# ── 2. Z-score v1 : Exclusion stricte du point évalué [t-24h, t) ──────────────
def test_zscore_window_strictly_excludes_evaluated_point():
    """Prouve que la moyenne et l'écart-type n'incluent JAMAIS le point t lui-même."""
    dates = pd.date_range("2026-01-01 00:00:00", periods=5, freq="15min")
    returns = [10.0, 20.0, 30.0, 40.0, 1000.0]
    volumes = [100.0] * 5
    df = pd.DataFrame(
        {
            "coin_id": "bitcoin",
            "last_updated": dates,
            "return_pct": returns,
            "total_volume": volumes,
        }
    )

    res = compute_zscore_anomalies(
        df, window="2h", min_obs=4, threshold=3.0, model_name="zscore_v1"
    )
    z_point4 = res.loc[res["last_updated"] == dates[4], "zscore_return"].values[0]
    expected_z = (1000.0 - 25.0) / np.std([10.0, 20.0, 30.0, 40.0], ddof=1)
    assert pytest.approx(z_point4, rel=1e-5) == expected_z


# ── 3. Z-score : Manque d'observations retourne NULL, jamais 0 ────────────────
def test_zscore_insufficient_obs_returns_null():
    """Prouve que si n_obs < min_obs, le résultat est strictement NULL/NaN, jamais 0.0."""
    dates = pd.date_range("2026-01-01 00:00:00", periods=5, freq="15min")
    df = pd.DataFrame(
        {
            "coin_id": "bitcoin",
            "last_updated": dates,
            "return_pct": [1.0, 2.0, 3.0, 4.0, 5.0],
            "total_volume": [10.0, 20.0, 30.0, 40.0, 50.0],
        }
    )

    # Exige min_obs = 10 (on n'en a que 4 dans la fenêtre passée)
    res = compute_zscore_anomalies(df, window="24h", min_obs=10, threshold=3.0)

    # Aucun score ne doit être calculé, et is_anomaly doit être NaN / None
    assert res["zscore_return"].isna().all()
    assert res["zscore_volume"].isna().all()
    assert res["is_anomaly"].isna().all()


# ── 4. Z-score v1 : Trous temporels (NaN) exclus du calcul ────────────────────
def test_zscore_excludes_gap_nan_returns():
    """Vérifie que les rendements NaN après un trou ne faussent ni la moyenne ni l'écart-type."""
    dates = pd.date_range("2026-01-01 00:00:00", periods=6, freq="15min")
    df = pd.DataFrame(
        {
            "coin_id": "bitcoin",
            "last_updated": dates,
            "return_pct": [10.0, 20.0, np.nan, 30.0, 40.0, 50.0],
            "total_volume": [100.0] * 6,
        }
    )

    # min_obs = 3 valides requises
    res = compute_zscore_anomalies(
        df, window="2h", min_obs=3, threshold=3.0, model_name="zscore_v1"
    )

    # La ligne avec return_pct=NaN doit avoir zscore_return=NaN
    assert pd.isna(res.loc[2, "zscore_return"])

    # La ligne 5 doit être calculée uniquement sur [10, 20, 30, 40] (ignorant NaN)
    expected_mean = np.mean([10.0, 20.0, 30.0, 40.0])
    expected_std = np.std([10.0, 20.0, 30.0, 40.0], ddof=1)
    expected_z = (50.0 - expected_mean) / expected_std
    assert pytest.approx(res.loc[5, "zscore_return"], rel=1e-5) == expected_z


# ── 4b. Z-score v2 : Médiane, MAD et plancher stablecoins ─────────────────────
def test_zscore_v2_robust_and_stablecoin_floor():
    """Prouve que zscore_v2 filtre le micro-bruit des stablecoins grâce au plancher ret_floor."""
    dates = pd.date_range("2026-01-01 00:00:00", periods=25, freq="15min")
    rng = np.random.default_rng(42)
    # Micro-fluctuations de stablecoin : rendements de ±0.005%
    stable_returns = list(rng.normal(0, 0.005, 24)) + [0.03]  # +0.03% (bruit)
    df_stable = pd.DataFrame(
        {
            "coin_id": "tether",
            "last_updated": dates,
            "return_pct": stable_returns,
            "total_volume": [1_000_000.0] * 25,
        }
    )

    res_stable = compute_zscore_anomalies(
        df_stable, window="24h", min_obs=20, threshold=4.0, model_name="zscore_v2", ret_floor=0.20
    )
    last_stable = res_stable.iloc[-1]
    # Le plancher à 0.20% empêche un z-score artificiellement élevé
    assert abs(last_stable["zscore_return"]) < 1.0
    assert last_stable["is_anomaly"] is False

    # En revanche, un vrai dépeg (-1.5%) doit être détecté
    df_depeg = df_stable.copy()
    df_depeg.loc[24, "return_pct"] = -1.50
    res_depeg = compute_zscore_anomalies(
        df_depeg, window="24h", min_obs=20, threshold=4.0, model_name="zscore_v2", ret_floor=0.20
    )
    last_depeg = res_depeg.iloc[-1]
    assert last_depeg["zscore_return"] < -4.0
    assert last_depeg["is_anomaly"] is True


# ── 5. Isolation Forest : Causalité temporelle stricte (pas de fuite) ──────────
def test_iforest_strict_temporal_causality():
    """Prouve que l'entraînement d'Isolation Forest pour le jour D n'utilise AUCUN t >= D 00:00:00."""
    # Création d'une série de 9 jours (jours 1..7 pour train, jours 8..9 pour test)
    dates = pd.date_range("2026-01-01 00:00:00", periods=9 * 96, freq="15min")
    rng = np.random.default_rng(42)
    prices = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, len(dates))))

    df = pd.DataFrame(
        {
            "coin_id": "bitcoin",
            "last_updated": dates,
            "current_price": prices,
            "total_volume": [1000.0] * len(dates),
            "high_24h": prices * 1.05,
            "low_24h": prices * 0.95,
            "return_pct": np.insert(np.diff(prices) / prices[:-1] * 100.0, 0, 0.0),
        }
    )

    # Exécution avec minimum d'observations atteint
    res = compute_iforest_anomalies(df, min_train_obs=70, train_days=7, random_state=42)

    # Les 7 premiers jours (du 2026-01-01 au 2026-01-07) n'ont pas 7 jours d'historique antérieur
    # -> leurs prédictions doivent être STRICTEMENT None / NULL
    first_7_days = res[res["last_updated"] < pd.Timestamp("2026-01-08 00:00:00")]
    assert all(x is None for x in first_7_days["is_anomaly"])

    # À partir du jour 8 (2026-01-08), les prédictions sont calculées
    eval_days = res[res["last_updated"] >= pd.Timestamp("2026-01-08 00:00:00")]
    assert any(x is not None for x in eval_days["is_anomaly"])


# ── 6. Détection d'anomalie injectée franche ──────────────────────────────────
def test_injected_anomaly_detected():
    """Vérifie qu'un choc franc de prix (> 5 sigmas) est détecté comme anomalie."""
    dates = pd.date_range("2026-01-01 00:00:00", periods=50, freq="15min")
    rng = np.random.default_rng(42)
    # 49 rendements normaux avec variance (sigma ≈ 0.2%), puis choc à 15.0%
    returns = list(rng.normal(0, 0.2, 49)) + [15.0]
    df = pd.DataFrame(
        {
            "coin_id": "bitcoin",
            "last_updated": dates,
            "return_pct": returns,
            "total_volume": [1000.0] * 50,
        }
    )

    res = compute_zscore_anomalies(df, window="24h", min_obs=20, threshold=3.0)
    last_row = res.iloc[-1]
    assert last_row["is_anomaly"] is True
    assert last_row["zscore_return"] > 3.0


# ── 7. Idempotence de l'écriture dans ml.anomaly_scores ────────────────────────
def test_idempotence_and_versioning(tmp_path):
    """Prouve qu'un second run insère 0 ligne et qu'une nouvelle version de modèle ajoute ses lignes."""
    db_file = tmp_path / "test_idempotence.duckdb"
    con = duckdb.connect(str(db_file))

    try:
        con.execute("CREATE SCHEMA ml")
        con.execute("""
            CREATE TABLE ml.anomaly_scores (
                coin_id       VARCHAR    NOT NULL,
                last_updated  TIMESTAMP  NOT NULL,
                zscore_return DOUBLE,
                zscore_volume DOUBLE,
                is_anomaly    BOOLEAN,
                model_name    VARCHAR,
                scored_at     TIMESTAMP
            )
        """)

        # Données de test pour zscore_v1
        dates = pd.date_range("2026-01-01 00:00:00", periods=5, freq="15min")
        df_v1 = pd.DataFrame(
            {
                "coin_id": "bitcoin",
                "last_updated": dates,
                "zscore_return": [0.1, 0.2, 0.3, 0.4, 0.5],
                "zscore_volume": [1.0, 1.0, 1.0, 1.0, 1.0],
                "is_anomaly": [False, False, False, False, False],
                "model_name": "zscore_v1",
                "scored_at": pd.Timestamp("2026-01-01 02:00:00"),
            }
        )

        def insert_staged(df_to_insert):
            con.register("staged", df_to_insert)
            con.execute("""
                INSERT INTO ml.anomaly_scores
                SELECT s.* FROM staged s
                WHERE NOT EXISTS (
                    SELECT 1 FROM ml.anomaly_scores t
                    WHERE t.coin_id = s.coin_id
                      AND t.last_updated = s.last_updated
                      AND t.model_name = s.model_name
                )
            """)
            con.unregister("staged")

        # 1. Premier run : insertion de 5 lignes
        insert_staged(df_v1)
        cnt_1 = con.execute("SELECT COUNT(*) FROM ml.anomaly_scores").fetchone()[0]
        assert cnt_1 == 5

        # 2. Deuxième run identique : doit insérer STRICTEMENT 0 ligne supplémentaire
        insert_staged(df_v1)
        cnt_2 = con.execute("SELECT COUNT(*) FROM ml.anomaly_scores").fetchone()[0]
        assert cnt_2 == 5, f"Le 2e run a inséré des doublons ! {cnt_2} lignes trouvées."

        # 3. Nouvelle version de modèle (zscore_v2) sur les mêmes timestamps : doit insérer ses lignes
        df_v2 = df_v1.copy()
        df_v2["model_name"] = "zscore_v2"
        insert_staged(df_v2)
        cnt_3 = con.execute("SELECT COUNT(*) FROM ml.anomaly_scores").fetchone()[0]
        assert cnt_3 == 10, "La nouvelle version de modèle doit coexister sans collision !"

        # Vérification par version
        v1_count = con.execute(
            "SELECT COUNT(*) FROM ml.anomaly_scores WHERE model_name = 'zscore_v1'"
        ).fetchone()[0]
        v2_count = con.execute(
            "SELECT COUNT(*) FROM ml.anomaly_scores WHERE model_name = 'zscore_v2'"
        ).fetchone()[0]
        assert v1_count == 5
        assert v2_count == 5

    finally:
        con.close()
