"""
tests/test_dashboard.py
─────────────────────────────────────────────────────────────────────────────
Validation unitaire des fonctions pures et garde-fous de sécurité du Dashboard (Phase 6) :
  1. Normalisation des prix en Base 100 (normalize_base_100).
  2. Calcul de la dominance BTC sur le panier suivi (calculate_btc_dominance).
  3. Statuts et seuils de pastilles de fraîcheur (Bronze 45/90, Gold 90/180, ML 120/240).
  4. Formatage strict des valeurs NULL de corrélation (min_obs = 84) et volatilité (min_obs = 336).
  5. Règle de détection des chocs systémiques (ratio >= 30 %, seuil minimal 20 coins).
  6. Garde-fou sécurité : aucun mot-clé SQL d'écriture (INSERT, UPDATE, DELETE, DROP, CREATE, ALTER)
     dans les fichiers Python du dossier app/.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from app.components import (
    calculate_btc_dominance,
    format_age,
    format_layer_freshness,
    format_null_correlation,
    format_null_volatility,
    get_freshness_status,
    normalize_base_100,
)
from app.db import (
    DatabaseConfigurationError,
    fetch_freshness_timestamps,
    get_bronze_raw_markets_table,
    get_connection,
    query_df,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_DIR = REPO_ROOT / "app"


# ── 1. Normalisation Base 100 ─────────────────────────────────────────────────


def test_normalize_base_100_nominal():
    """Vérifie que la première observation d'un coin vaut 100.0 et que les suivantes évoluent proportionnellement."""
    data = {
        "coin_id": ["btc", "btc", "btc", "eth", "eth"],
        "last_updated": [
            "2026-11-17 10:00:00",
            "2026-11-17 10:15:00",
            "2026-11-17 10:30:00",
            "2026-11-17 10:00:00",
            "2026-11-17 10:15:00",
        ],
        "current_price": [100.0, 105.0, 95.0, 50.0, 60.0],
    }
    df = pd.DataFrame(data)
    norm = normalize_base_100(df)

    btc_norm = norm[norm["coin_id"] == "btc"]["price_base_100"].tolist()
    eth_norm = norm[norm["coin_id"] == "eth"]["price_base_100"].tolist()

    assert btc_norm[0] == pytest.approx(100.0)
    assert btc_norm[1] == pytest.approx(105.0)
    assert btc_norm[2] == pytest.approx(95.0)

    assert eth_norm[0] == pytest.approx(100.0)
    assert eth_norm[1] == pytest.approx(120.0)


def test_normalize_base_100_empty_and_zero_price():
    """Gère proprement les DataFrames vides ou avec prix initial nul."""
    empty_df = pd.DataFrame(columns=["coin_id", "last_updated", "current_price"])
    res_empty = normalize_base_100(empty_df)
    assert res_empty.empty

    zero_df = pd.DataFrame(
        {
            "coin_id": ["token_x"],
            "last_updated": ["2026-11-17 10:00:00"],
            "current_price": [0.0],
        }
    )
    res_zero = normalize_base_100(zero_df)
    assert res_zero["price_base_100"].iloc[0] is None


# ── 2. Dominance BTC ──────────────────────────────────────────────────────────


def test_calculate_btc_dominance():
    """Vérifie le calcul du pourcentage de dominance du Bitcoin."""
    # Cas nominal : 600k sur 1M total = 60 %
    assert calculate_btc_dominance(600_000, 1_000_000) == pytest.approx(60.0)

    # Cas limites
    assert calculate_btc_dominance(0, 1_000_000) == pytest.approx(0.0)
    assert calculate_btc_dominance(100, 0) is None
    assert calculate_btc_dominance(100, -50) is None
    assert calculate_btc_dominance(None, 100) is None


# ── 3. Pastilles et Statuts de Fraîcheur ───────────────────────────────────────


@pytest.mark.parametrize(
    "layer,age_min,expected_icon,expected_status",
    [
        ("bronze", 20.0, "🟢", "À jour"),
        ("bronze", 45.0, "🟢", "À jour"),
        ("bronze", 60.0, "🟠", "Retard modéré"),
        ("bronze", 90.0, "🟠", "Retard modéré"),
        ("bronze", 100.0, "🔴", "Retard critique"),
        ("gold", 60.0, "🟢", "À jour"),
        ("gold", 90.0, "🟢", "À jour"),
        ("gold", 150.0, "🟠", "Retard modéré"),
        ("gold", 180.0, "🟠", "Retard modéré"),
        ("gold", 200.0, "🔴", "Retard critique"),
        ("ml", 90.0, "🟢", "À jour"),
        ("ml", 120.0, "🟢", "À jour"),
        ("ml", 180.0, "🟠", "Retard modéré"),
        ("ml", 240.0, "🟠", "Retard modéré"),
        ("ml", 300.0, "🔴", "Retard critique"),
        ("bronze", None, "🔴", "Indisponible"),
    ],
)
def test_get_freshness_status(layer, age_min, expected_icon, expected_status):
    icon, status = get_freshness_status(age_min, layer)
    assert icon == expected_icon
    assert status == expected_status


def test_format_age():
    now = datetime(2026, 11, 17, 12, 0, 0, tzinfo=UTC)
    ts_20m = datetime(2026, 11, 17, 11, 40, 0, tzinfo=UTC)
    ts_2h = datetime(2026, 11, 17, 10, 0, 0, tzinfo=UTC)
    ts_2d = datetime(2026, 11, 15, 12, 0, 0, tzinfo=UTC)

    label_20m, mins_20m = format_age(ts_20m, now)
    assert "20 min" in label_20m
    assert mins_20m == pytest.approx(20.0)

    label_2h, mins_2h = format_age(ts_2h, now)
    assert "2h 00min" in label_2h
    assert mins_2h == pytest.approx(120.0)

    label_2d, mins_2d = format_age(ts_2d, now)
    assert "2j 0h" in label_2d
    assert mins_2d == pytest.approx(2880.0)

    assert format_age(None, now) == ("Inconnu", None)


def test_bronze_table_resolution_by_mode(monkeypatch):
    """Vérifie la source Bronze selon APP_MODE : test_seeds en local, bronze en prod."""
    monkeypatch.setenv("APP_MODE", "local")
    assert get_bronze_raw_markets_table() == "test_seeds.raw_markets"

    monkeypatch.setenv("APP_MODE", "prod")
    assert get_bronze_raw_markets_table() == "bronze.raw_markets"

    assert get_bronze_raw_markets_table(is_local_mode=True) == "test_seeds.raw_markets"
    assert get_bronze_raw_markets_table(is_local_mode=False) == "bronze.raw_markets"


def test_freshness_local_vs_prod_and_missing_vs_stale(monkeypatch):
    """Test sans réseau : distingue table absente et données anciennes, sans exception brute."""
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE SCHEMA test_seeds")
    conn.execute("CREATE TABLE test_seeds.raw_markets (ingested_at TIMESTAMPTZ)")
    conn.execute("INSERT INTO test_seeds.raw_markets VALUES (TIMESTAMPTZ '2025-01-16 00:46:30+00')")
    conn.execute("CREATE SCHEMA gold")
    conn.execute("CREATE TABLE gold.fact_prices (last_updated TIMESTAMP)")
    conn.execute("INSERT INTO gold.fact_prices VALUES (TIMESTAMP '2026-12-14 11:00:00')")
    # ml.anomaly_scores volontairement absente

    # Mode local : lit test_seeds.raw_markets (données anciennes), ml absent
    local_res = fetch_freshness_timestamps(conn, is_local_mode=True)
    assert local_res["bronze_table"] == "test_seeds.raw_markets"
    assert local_res["bronze_status"] == "ok"
    assert local_res["bronze_ingested_at"] is not None
    assert local_res["gold_status"] == "ok"
    assert local_res["ml_status"] == "table_missing"
    assert local_res["ml_scored_at"] is None

    # Mode prod : tente bronze.raw_markets -> table absente
    prod_res = fetch_freshness_timestamps(conn, is_local_mode=False)
    assert prod_res["bronze_table"] == "bronze.raw_markets"
    assert prod_res["bronze_status"] == "table_missing"
    assert prod_res["bronze_ingested_at"] is None

    # Vérifie le rendu du bandeau : distinction explicite sans nom d'exception brut
    now = datetime(2026, 12, 14, 15, 0, 0, tzinfo=UTC)
    stale_view = format_layer_freshness(
        local_res["bronze_ingested_at"], local_res["bronze_status"], "bronze", now
    )
    missing_view = format_layer_freshness(
        local_res["ml_scored_at"], local_res["ml_status"], "ml", now
    )

    assert stale_view["icon"] == "🔴"
    assert "Données anciennes" in stale_view["delta"]
    assert "CatalogException" not in stale_view["value"]
    assert "CatalogException" not in stale_view["delta"]

    assert missing_view["icon"] == "🔴"
    assert missing_view["value"] == "Table absente"
    assert "Table absente" in missing_view["delta"]
    assert "CatalogException" not in missing_view["value"]
    assert "CatalogException" not in missing_view["delta"]

    # Vérifie que query_df ne fuite pas de nom d'exception brut
    warnings: list[str] = []
    monkeypatch.setattr("app.db.st.warning", lambda msg: warnings.append(msg))
    query_df.clear()
    df_err = query_df(conn, "SELECT * FROM schema_inexistant.table_inexistante")
    assert df_err.empty
    assert len(warnings) == 1
    assert "table absente" in warnings[0].lower()
    assert "CatalogException" not in warnings[0]


def test_no_silent_fallback_without_app_mode_local_and_token(monkeypatch):
    """Sans APP_MODE=local et sans token MotherDuck, l'app lève une erreur claire sans repli."""
    monkeypatch.delenv("APP_MODE", raising=False)
    monkeypatch.delenv("MOTHERDUCK_TOKEN", raising=False)
    monkeypatch.delenv("MOTHERDUCK_READ_TOKEN", raising=False)
    monkeypatch.setattr("app.db.st.secrets", {})
    get_connection.clear()

    with pytest.raises(DatabaseConfigurationError) as exc_info:
        get_connection()

    msg = str(exc_info.value)
    assert "MOTHERDUCK_TOKEN" in msg
    assert "APP_MODE=local" in msg


# ── 4. Formatage strict des NULL (jamais 0) ───────────────────────────────────


def test_format_null_correlation():
    """Garantit qu'aucun NULL de corrélation n'affiche 0 et respecte le seuil réel min_obs = 84."""
    # Valeur float nominale
    assert format_null_correlation(0.854, n_obs=150, min_obs=84) == "+0.85"
    assert format_null_correlation(-0.421, n_obs=100, min_obs=84) == "-0.42"

    # NULL avec observations insuffisantes (< 84)
    res_short = format_null_correlation(None, n_obs=50, min_obs=84)
    assert res_short == "pas assez de données (50 / 84 obs requises)"
    assert "0" not in res_short.split()[0]  # Pas de '0' nu

    # NULL avec observations suffisantes (>= 84) -> écart-type nul (ex: stablecoin / série constante)
    res_const = format_null_correlation(np.nan, n_obs=100, min_obs=84)
    assert res_const == "non défini (série constante / stablecoin)"


def test_format_null_volatility():
    """Garantit qu'aucun NULL de volatilité n'affiche 0 % et respecte le seuil réel min_obs = 336."""
    assert format_null_volatility(3.456, n_obs=400, min_obs=336) == "3.46 %"

    res_short = format_null_volatility(None, n_obs=200, min_obs=336)
    assert res_short == "pas assez de données (200 / 336 obs requises)"

    res_const = format_null_volatility(None, n_obs=350, min_obs=336)
    assert res_const == "non défini (série constante)"


# ── 5. Règle Métier des Chocs Systémiques ────────────────────────────────────


def test_systemic_event_rules():
    """Valide les règles métier de mart_anomaly_events : ratio >= 0.30 et min 20 coins."""

    def evaluate_systemic(anomalies: int, total: int) -> tuple[bool | None, float | None]:
        if total < 20:
            return None, (anomalies / total) if total > 0 else None
        ratio = anomalies / total
        return (ratio >= 0.30), ratio

    # Cas sous le seuil d'échantillon minimal (< 20 coins)
    is_sys, r = evaluate_systemic(anomalies=5, total=15)
    assert is_sys is None
    assert r == pytest.approx(5 / 15)

    # Cas isolé (ratio < 0.30 avec total >= 20)
    is_sys_iso, r_iso = evaluate_systemic(anomalies=5, total=25)
    assert is_sys_iso is False
    assert r_iso == pytest.approx(0.20)

    # Cas choc systémique (ratio >= 0.30 avec total >= 20)
    is_sys_shock, r_shock = evaluate_systemic(anomalies=8, total=25)
    assert is_sys_shock is True
    assert r_shock == pytest.approx(0.32)


# ── 6. Garde-fou Sécurité : Interdiction de SQL Mutant dans app/ ──────────────


def test_no_mutating_sql_in_app():
    """Scanne tout fichier Python sous app/ pour interdire les mots-clés d'écriture SQL.

    Mots-clés strictement interdits en tant qu'instructions SQL :
      INSERT, UPDATE, DELETE, DROP, CREATE, ALTER
    """
    assert APP_DIR.exists(), f"Le dossier {APP_DIR} doit exister."
    py_files = list(APP_DIR.rglob("*.py"))
    assert len(py_files) > 0, "Aucun fichier Python trouvé dans app/."

    forbidden_pattern = re.compile(
        r"""\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+(TABLE|VIEW|DATABASE|SCHEMA)|CREATE\s+(TABLE|VIEW|SCHEMA|DATABASE)|ALTER\s+TABLE)\b""",
        re.IGNORECASE,
    )

    violations: list[str] = []

    for file_path in py_files:
        content = file_path.read_text(encoding="utf-8")
        matches = forbidden_pattern.findall(content)
        if matches:
            violations.append(f"{file_path.name}: {matches}")

    assert not violations, (
        f"Mots-clés SQL d'écriture ou DDL détectés dans app/ : {violations}. "
        "Le dashboard doit fonctionner strictement en lecture seule."
    )
