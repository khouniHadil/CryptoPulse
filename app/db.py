"""
app/db.py
─────────────────────────────────────────────────────────────────────────────
Gestionnaire d'accès aux données DuckDB / MotherDuck en LECTURE SEULE.
Sécurité & Contraintes :
  - Token MotherDuck lu via st.secrets ou os.environ, nettoyé (.strip()).
  - Jamais de token dans les logs, le code ni les exceptions.
  - Connexion stricte en lecture seule (read_only=True).
  - Pas de repli silencieux : dev.duckdb accessible uniquement si APP_MODE=local.
  - Mise en cache : st.cache_resource pour la connexion, st.cache_data pour les requêtes.
  - Aucun SELECT * sur fact_prices (projections ciblées et agrégations côté SQL).
  - Aucune instruction d'écriture (INSERT, UPDATE, DELETE, DROP, CREATE, ALTER).
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import streamlit as st


class DatabaseConfigurationError(Exception):
    """Exception levée en cas d'absence de configuration ou de token."""

    pass


class DatabaseConnectionError(Exception):
    """Exception levée en cas d'échec de connexion sans trace brute."""

    pass


def _resolve_token() -> str:
    """Récupère et nettoie le token MotherDuck sans jamais le journaliser."""
    token = ""
    # 1. Vérification dans st.secrets (Streamlit Community Cloud)
    try:
        if "MOTHERDUCK_TOKEN" in st.secrets:
            token = str(st.secrets["MOTHERDUCK_TOKEN"])
        elif "MOTHERDUCK_READ_TOKEN" in st.secrets:
            token = str(st.secrets["MOTHERDUCK_READ_TOKEN"])
    except Exception:
        pass

    # 2. Vérification dans l'environnement
    if not token:
        token = os.environ.get("MOTHERDUCK_TOKEN") or os.environ.get("MOTHERDUCK_READ_TOKEN") or ""

    return token.strip()


@st.cache_resource(show_spinner=False)
def get_connection() -> tuple[duckdb.DuckDBPyConnection, bool]:
    """Établit la connexion DuckDB unique (cache_resource) en lecture seule.

    Retourne :
        (connexion_duckdb, is_local_mode: bool)
    """
    app_mode = os.environ.get("APP_MODE", "").lower().strip()
    is_local = app_mode == "local"

    if is_local:
        # Repli local explicite uniquement si APP_MODE=local
        repo_root = Path(__file__).resolve().parent.parent
        local_path = repo_root / "data" / "duckdb" / "dev.duckdb"
        if not local_path.exists():
            raise DatabaseConfigurationError(
                f"Mode local activé (APP_MODE=local), mais le fichier {local_path} est introuvable. "
                "Exécutez 'dbt build --target local' pour initialiser la base locale."
            )
        try:
            conn = duckdb.connect(str(local_path), read_only=True)
            return conn, True
        except Exception as e:
            raise DatabaseConnectionError(
                "Impossible d'ouvrir la base DuckDB locale en lecture seule."
            ) from e

    # Mode Production / Cloud MotherDuck
    token = _resolve_token()
    if not token:
        raise DatabaseConfigurationError(
            "Le token MotherDuck n'est pas configuré. "
            "Renseignez 'MOTHERDUCK_TOKEN' dans .streamlit/secrets.toml ou en variable d'environnement. "
            "Pour tester le dashboard en local sur les données de test, lancez avec la variable APP_MODE=local."
        )

    try:
        # Connexion MotherDuck sécurisée en lecture seule
        conn = duckdb.connect(
            "md:cryptopulse?read_only=true",
            config={"motherduck_token": token},
            read_only=True,
        )
        return conn, False
    except Exception as e:
        raise DatabaseConnectionError(
            "Échec de la connexion à MotherDuck. "
            "Veuillez vérifier votre connexion internet et la validité du token configuré."
        ) from e


@st.cache_data(ttl=300, show_spinner=False)
def query_df(
    _conn: duckdb.DuckDBPyConnection, sql: str, params: list[Any] | None = None
) -> pd.DataFrame:
    """Exécute une requête SQL SELECT paramétrée et retourne un DataFrame Pandas mis en cache."""
    try:
        if params:
            return _conn.execute(sql, params).df()
        return _conn.execute(sql).df()
    except duckdb.CatalogException:
        # Message d'erreur propre sans trace brute ni nom d'exception
        st.warning("Données temporairement indisponibles : table absente.")
        return pd.DataFrame()
    except Exception:
        # Message d'erreur propre sans trace brute ni identifiant
        st.warning("Données temporairement indisponibles.")
        return pd.DataFrame()


# ── Fonctions d'extraction métier ciblées (projections SQL sans SELECT *) ────


def get_bronze_raw_markets_table(is_local_mode: bool | None = None) -> str:
    """Retourne la table Bronze source selon le mode (test_seeds en local, bronze en prod)."""
    if is_local_mode is None:
        is_local_mode = os.environ.get("APP_MODE", "").lower().strip() == "local"
    return "test_seeds.raw_markets" if is_local_mode else "bronze.raw_markets"


def _fetch_layer_freshness(
    conn: duckdb.DuckDBPyConnection, table_name: str, ts_column: str
) -> tuple[str, datetime | None]:
    """Lit le timestamp max d'une table et distingue table absente, vide ou erreur."""
    try:
        df = conn.execute(f"SELECT MAX({ts_column}) AS max_ts FROM {table_name}").df()
    except duckdb.CatalogException:
        return "table_missing", None
    except Exception:
        return "error", None

    if df.empty or pd.isna(df["max_ts"].iloc[0]):
        return "empty", None

    ts = pd.to_datetime(df["max_ts"].iloc[0], utc=True).to_pydatetime()
    return "ok", ts


def fetch_freshness_timestamps(
    conn: duckdb.DuckDBPyConnection, is_local_mode: bool | None = None
) -> dict[str, Any]:
    """Récupère les timestamps les plus récents et l'état de chaque couche (sans cache)."""
    if is_local_mode is None:
        is_local_mode = os.environ.get("APP_MODE", "").lower().strip() == "local"

    bronze_table = get_bronze_raw_markets_table(is_local_mode=is_local_mode)
    b_status, b_ts = _fetch_layer_freshness(conn, bronze_table, "ingested_at")
    g_status, g_ts = _fetch_layer_freshness(conn, "gold.fact_prices", "last_updated")
    m_status, m_ts = _fetch_layer_freshness(conn, "ml.anomaly_scores", "scored_at")

    return {
        "bronze_ingested_at": b_ts,
        "bronze_status": b_status,
        "bronze_table": bronze_table,
        "gold_last_updated": g_ts,
        "gold_status": g_status,
        "ml_scored_at": m_ts,
        "ml_status": m_status,
    }


@st.cache_data(ttl=300, show_spinner=False)
def _get_freshness_timestamps_cached(
    _conn: duckdb.DuckDBPyConnection, is_local_mode: bool
) -> dict[str, Any]:
    return fetch_freshness_timestamps(_conn, is_local_mode=is_local_mode)


def get_freshness_timestamps(
    _conn: duckdb.DuckDBPyConnection, is_local_mode: bool | None = None
) -> dict[str, Any]:
    """Récupère les timestamps de fraîcheur mis en cache selon le mode local ou prod."""
    if is_local_mode is None:
        is_local_mode = os.environ.get("APP_MODE", "").lower().strip() == "local"
    return _get_freshness_timestamps_cached(_conn, is_local_mode=is_local_mode)


@st.cache_data(ttl=300, show_spinner=False)
def get_top10_market_data(_conn: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Récupère le Top 10 par capitalisation au dernier relevé avec variations 24h."""
    sql = """
    WITH latest_snap AS (
        SELECT MAX(last_updated) AS max_lu FROM gold.fact_prices
    ),
    latest_prices AS (
        SELECT
            f.coin_id,
            COALESCE(c.symbol, f.coin_id) AS symbol,
            COALESCE(c.name, f.coin_id) AS name,
            f.current_price,
            f.market_cap,
            f.total_volume,
            f.price_change_pct_24h,
            f.last_updated
        FROM gold.fact_prices f
        JOIN latest_snap s ON f.last_updated = s.max_lu
        LEFT JOIN gold.dim_coin c ON f.coin_id = c.coin_id
    )
    SELECT
        coin_id,
        symbol,
        name,
        current_price,
        market_cap,
        total_volume,
        price_change_pct_24h,
        last_updated
    FROM latest_prices
    ORDER BY market_cap DESC NULLS LAST
    LIMIT 10
    """
    return query_df(_conn, sql)


@st.cache_data(ttl=300, show_spinner=False)
def get_btc_dominance_data(_conn: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Calcule la dominance de Bitcoin parmi le panier des 50 cryptos suivies au dernier relevé."""
    sql = """
    WITH latest_snap AS (
        SELECT MAX(last_updated) AS max_lu FROM gold.fact_prices
    ),
    cohort AS (
        SELECT
            f.coin_id,
            f.market_cap
        FROM gold.fact_prices f
        JOIN latest_snap s ON f.last_updated = s.max_lu
        WHERE f.market_cap IS NOT NULL AND f.market_cap > 0
    )
    SELECT
        SUM(CASE WHEN coin_id = 'bitcoin' THEN market_cap ELSE 0 END) AS btc_market_cap,
        SUM(market_cap) AS total_tracked_market_cap,
        COUNT(DISTINCT coin_id) AS n_coins
    FROM cohort
    """
    df = query_df(_conn, sql)
    if df.empty or df["total_tracked_market_cap"].iloc[0] in (None, 0):
        return {
            "btc_dominance_pct": None,
            "btc_market_cap": 0.0,
            "total_market_cap": 0.0,
            "n_coins": 0,
        }

    btc_cap = float(df["btc_market_cap"].iloc[0] or 0.0)
    tot_cap = float(df["total_tracked_market_cap"].iloc[0] or 0.0)
    n_coins = int(df["n_coins"].iloc[0] or 0)
    dom = (btc_cap / tot_cap * 100.0) if tot_cap > 0 else None
    return {
        "btc_dominance_pct": dom,
        "btc_market_cap": btc_cap,
        "total_market_cap": tot_cap,
        "n_coins": n_coins,
    }


@st.cache_data(ttl=300, show_spinner=False)
def get_price_history_for_coins(
    _conn: duckdb.DuckDBPyConnection, coin_ids: list[str], hours_lookback: int = 168
) -> pd.DataFrame:
    """Récupère l'historique de prix restreint aux coins sélectionnés sur une fenêtre glissante."""
    if not coin_ids:
        return pd.DataFrame()

    placeholders = ", ".join(["?"] * len(coin_ids))
    sql = f"""
    WITH max_time AS (
        SELECT MAX(last_updated) AS max_lu FROM gold.fact_prices
    )
    SELECT
        f.coin_id,
        f.last_updated,
        f.current_price
    FROM gold.fact_prices f
    CROSS JOIN max_time m
    WHERE f.coin_id IN ({placeholders})
      AND f.last_updated >= m.max_lu - INTERVAL '{int(hours_lookback)} hours'
    ORDER BY f.last_updated ASC
    """
    return query_df(_conn, sql, params=coin_ids)


@st.cache_data(ttl=300, show_spinner=False)
def get_volatility_table(_conn: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Récupère les métriques de volatilité les plus récentes par coin."""
    sql = """
    WITH max_date AS (
        SELECT MAX(date_key) AS max_dk FROM gold.mart_volatility
    )
    SELECT
        v.coin_id,
        COALESCE(c.name, v.coin_id) AS name,
        COALESCE(c.symbol, v.coin_id) AS symbol,
        v.date_key,
        v.vol_24h,
        v.vol_7d,
        v.n_obs_24h,
        v.n_obs_7d,
        v.rank_vol_24h,
        v.rank_vol_7d
    FROM gold.mart_volatility v
    JOIN max_date m ON v.date_key = m.max_dk
    LEFT JOIN gold.dim_coin c ON v.coin_id = c.coin_id
    ORDER BY v.vol_24h DESC NULLS LAST
    """
    return query_df(_conn, sql)


@st.cache_data(ttl=300, show_spinner=False)
def get_correlation_table(_conn: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Récupère les corrélations 7j avec Bitcoin les plus récentes."""
    sql = """
    WITH max_date AS (
        SELECT MAX(date_key) AS max_dk FROM gold.mart_correlation
    )
    SELECT
        r.coin_id,
        COALESCE(c.name, r.coin_id) AS name,
        COALESCE(c.symbol, r.coin_id) AS symbol,
        r.date_key,
        r.corr_with_btc_7d,
        r.n_obs
    FROM gold.mart_correlation r
    JOIN max_date m ON r.date_key = m.max_dk
    LEFT JOIN gold.dim_coin c ON r.coin_id = c.coin_id
    ORDER BY r.corr_with_btc_7d DESC NULLS LAST
    """
    return query_df(_conn, sql)


@st.cache_data(ttl=300, show_spinner=False)
def get_sentiment_history(_conn: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Récupère l'historique quotidien de l'indice Fear & Greed et ses rendements moyens."""
    sql = """
    SELECT
        value_date,
        fear_greed_value,
        value_classification,
        avg_return_pct,
        avg_return_pct_next_day,
        n_obs
    FROM gold.mart_sentiment
    ORDER BY value_date DESC
    """
    return query_df(_conn, sql)


@st.cache_data(ttl=300, show_spinner=False)
def get_anomalies_24h(
    _conn: duckdb.DuckDBPyConnection, model_name: str | None = None, coin_id: str | None = None
) -> pd.DataFrame:
    """Récupère les anomalies ML des dernières 24 heures."""
    conditions = ["a.last_updated >= m.max_lu - INTERVAL '24 hours'"]
    params: list[Any] = []

    if model_name and model_name != "Tous":
        conditions.append("a.model_name = ?")
        params.append(model_name)

    if coin_id and coin_id != "Tous":
        conditions.append("a.coin_id = ?")
        params.append(coin_id)

    where_clause = " AND ".join(conditions)

    sql = f"""
    WITH max_time AS (
        SELECT MAX(last_updated) AS max_lu FROM gold.mart_anomalies
    )
    SELECT
        a.coin_id,
        a.last_updated,
        a.zscore_return,
        a.zscore_volume,
        a.is_anomaly,
        a.model_name,
        a.scored_at
    FROM gold.mart_anomalies a
    CROSS JOIN max_time m
    WHERE {where_clause}
    ORDER BY a.last_updated DESC, ABS(a.zscore_return) DESC NULLS LAST
    LIMIT 200
    """
    return query_df(_conn, sql, params=params if params else None)


@st.cache_data(ttl=300, show_spinner=False)
def get_systemic_events_24h(
    _conn: duckdb.DuckDBPyConnection, model_name: str | None = None
) -> pd.DataFrame:
    """Récupère les événements agrégés par créneau de 15 minutes sur les dernières 24h."""
    conditions = ["e.bucket_time >= m.max_bt - INTERVAL '24 hours'"]
    params: list[Any] = []

    if model_name and model_name != "Tous":
        conditions.append("e.model_name = ?")
        params.append(model_name)

    where_clause = " AND ".join(conditions)

    sql = f"""
    WITH max_bucket AS (
        SELECT MAX(bucket_time) AS max_bt FROM gold.mart_anomaly_events
    )
    SELECT
        e.bucket_time,
        e.model_name,
        e.window_start_utc,
        e.window_end_utc,
        e.total_non_stable_coins,
        e.anomalies_count,
        e.anomaly_ratio,
        e.is_systemic,
        e.event_label,
        e.scored_at
    FROM gold.mart_anomaly_events e
    CROSS JOIN max_bucket m
    WHERE {where_clause}
    ORDER BY e.bucket_time DESC
    """
    return query_df(_conn, sql, params=params if params else None)
