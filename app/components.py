"""
app/components.py
─────────────────────────────────────────────────────────────────────────────
Composants d'affichage et fonctions pures réutilisables du Dashboard Streamlit.
Fonctions pures :
  - normalize_base_100 : normalisation des séries de prix (base 100 à t0).
  - calculate_btc_dominance : calcul du ratio de dominance BTC sur le panier.
  - get_freshness_status : attribution des seuils de pastilles (Bronze, Gold, ML).
  - format_null_correlation : libellé explicite des corrélations indéfinies / NULL.
  - format_null_volatility : libellé explicite des volatilités indéfinies / NULL.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd
import streamlit as st

from app.db import get_freshness_timestamps

# ── Fonctions pures (testables unitairement sans réseau) ────────────────────


def normalize_base_100(
    df: pd.DataFrame,
    coin_col: str = "coin_id",
    time_col: str = "last_updated",
    price_col: str = "current_price",
) -> pd.DataFrame:
    """Normalise l'historique de prix en Base 100 par coin (Prix(t) / Prix(t0) * 100)."""
    if df.empty or price_col not in df.columns or coin_col not in df.columns:
        return df.copy()

    res = df.copy()
    res[time_col] = pd.to_datetime(res[time_col], utc=True)
    res = res.sort_values([coin_col, time_col])

    first_prices = res.groupby(coin_col)[price_col].transform("first")
    valid_mask = (first_prices > 0) & pd.notna(first_prices)
    res["price_base_100"] = None
    res.loc[valid_mask, "price_base_100"] = (
        res.loc[valid_mask, price_col] / first_prices[valid_mask]
    ) * 100.0
    return res


def calculate_btc_dominance(btc_market_cap: float, total_market_cap: float) -> float | None:
    """Calcule le pourcentage de dominance BTC au sein du panier des cryptos suivies."""
    if total_market_cap is None or total_market_cap <= 0 or btc_market_cap is None:
        return None
    return (btc_market_cap / total_market_cap) * 100.0


def get_freshness_status(age_minutes: float | None, layer: str) -> tuple[str, str]:
    """Détermine la pastille et le statut selon l'âge et la couche d'architecture.

    Seuils justifiés :
      - bronze : cadence 15 min -> vert < 45 min, orange 45-90 min, rouge > 90 min.
      - gold   : cadence horaire dbt (best-effort GitHub) -> vert < 90 min, orange 90-180 min, rouge > 180 min.
      - ml     : scoring périodique / post-dbt -> vert < 120 min, orange 120-240 min, rouge > 240 min.
    """
    if age_minutes is None:
        return "🔴", "Indisponible"

    layer = layer.lower()
    if layer == "bronze":
        if age_minutes <= 45.0:
            return "🟢", "À jour"
        if age_minutes <= 90.0:
            return "🟠", "Retard modéré"
        return "🔴", "Retard critique"

    if layer == "gold":
        if age_minutes <= 90.0:
            return "🟢", "À jour"
        if age_minutes <= 180.0:
            return "🟠", "Retard modéré"
        return "🔴", "Retard critique"

    if layer == "ml":
        if age_minutes <= 120.0:
            return "🟢", "À jour"
        if age_minutes <= 240.0:
            return "🟠", "Retard modéré"
        return "🔴", "Retard critique"

    return "⚪", "Inconnu"


def format_age(ts: datetime | None, now: datetime | None = None) -> tuple[str, float | None]:
    """Formate un âge relatif en minutes / heures et retourne l'écart en minutes."""
    if ts is None:
        return "Inconnu", None

    ref_now = now or datetime.now(UTC)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)

    diff = ref_now - ts
    minutes = max(0.0, diff.total_seconds() / 60.0)

    if minutes < 60:
        label = f"il y a {int(minutes)} min"
    elif minutes < 1440:
        hours = int(minutes // 60)
        rem_min = int(minutes % 60)
        label = f"il y a {hours}h {rem_min:02d}min"
    else:
        days = int(minutes // 1440)
        rem_hours = int((minutes % 1440) // 60)
        label = f"il y a {days}j {rem_hours}h"

    return label, minutes


def format_null_correlation(val: Any, n_obs: int | None, min_obs: int = 84) -> str:
    """Formate une valeur de corrélation ou son motif d'indétermination si NULL (jamais 0)."""
    if val is None or pd.isna(val):
        if n_obs is not None and n_obs < min_obs:
            return f"pas assez de données ({n_obs} / {min_obs} obs requises)"
        return "non défini (série constante / stablecoin)"
    return f"{float(val):+.2f}"


def format_null_volatility(val: Any, n_obs: int | None, min_obs: int = 336) -> str:
    """Formate une valeur de volatilité 7j ou son motif d'indétermination si NULL (jamais 0)."""
    if val is None or pd.isna(val):
        if n_obs is not None and n_obs < min_obs:
            return f"pas assez de données ({n_obs} / {min_obs} obs requises)"
        return "non défini (série constante)"
    return f"{float(val):.2f} %"


def format_layer_freshness(
    ts: datetime | None,
    db_status: str | None,
    layer: str,
    now: datetime | None = None,
) -> dict[str, str]:
    """Formate l'affichage d'une couche en distinguant table absente, vide et données anciennes."""
    if db_status == "table_missing":
        return {
            "icon": "🔴",
            "value": "Table absente",
            "delta": "Statut : Table absente",
        }
    if db_status == "empty":
        return {
            "icon": "🔴",
            "value": "Aucune donnée",
            "delta": "Statut : Table vide",
        }
    if db_status == "error":
        return {
            "icon": "🔴",
            "value": "Indisponible",
            "delta": "Statut : Indisponible",
        }

    age_label, age_min = format_age(ts, now)
    icon, freshness_status = get_freshness_status(age_min, layer)
    if freshness_status == "Retard critique":
        delta_label = "Statut : Données anciennes (retard critique)"
    elif freshness_status == "Retard modéré":
        delta_label = "Statut : Données anciennes (retard modéré)"
    else:
        delta_label = f"Statut : {freshness_status}"

    return {
        "icon": icon,
        "value": age_label,
        "delta": delta_label,
    }


# ── Composants d'interface Streamlit ─────────────────────────────────────────


def render_freshness_banner(conn: Any, is_local_mode: bool = False) -> None:
    """Affiche le bandeau d'observabilité en haut de chaque page du dashboard."""
    if is_local_mode:
        st.error(
            "🚨 **MODE LOCAL ACTIF : DONNÉES DE TEST SYNTHÉTIQUES (fixtures 2025)**  \n"
            "Ce dashboard lit la base locale `dev.duckdb`. Les métriques présentées sont "
            "fictives et réservées au développement local."
        )

    ts_dict = get_freshness_timestamps(conn, is_local_mode=is_local_mode)
    now_utc = datetime.now(UTC)

    bronze_table = ts_dict.get("bronze_table") or (
        "test_seeds.raw_markets" if is_local_mode else "bronze.raw_markets"
    )
    b_info = format_layer_freshness(
        ts_dict.get("bronze_ingested_at"), ts_dict.get("bronze_status"), "bronze", now_utc
    )
    g_info = format_layer_freshness(
        ts_dict.get("gold_last_updated"), ts_dict.get("gold_status"), "gold", now_utc
    )
    m_info = format_layer_freshness(
        ts_dict.get("ml_scored_at"), ts_dict.get("ml_status"), "ml", now_utc
    )

    with st.container():
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric(
                label=f"{b_info['icon']} Ingestion Bronze (CoinGecko)",
                value=b_info["value"],
                delta=b_info["delta"],
                help=(
                    f"Dernier relevé brut ingéré dans {bronze_table}.\n"
                    "Fréquence cible : 15 minutes.\n"
                    "Seuils : 🟢 <45m | 🟠 45-90m | 🔴 >90m."
                ),
            )
            if ts_dict.get("bronze_ingested_at"):
                st.caption(f"UTC : {ts_dict['bronze_ingested_at'].strftime('%Y-%m-%d %H:%M')}")

        with col2:
            st.metric(
                label=f"{g_info['icon']} Modèles Gold (dbt)",
                value=g_info["value"],
                delta=g_info["delta"],
                help=(
                    "Dernier relevé transformé dans gold.fact_prices (proxy du run dbt).\n"
                    "Fréquence cible : horaire (best-effort GitHub Actions).\n"
                    "Seuils : 🟢 <90m | 🟠 90-180m | 🔴 >180m."
                ),
            )
            if ts_dict.get("gold_last_updated"):
                st.caption(f"UTC : {ts_dict['gold_last_updated'].strftime('%Y-%m-%d %H:%M')}")

        with col3:
            st.metric(
                label=f"{m_info['icon']} Détection Anomalies (ML)",
                value=m_info["value"],
                delta=m_info["delta"],
                help=(
                    "Dernier calcul dans ml.anomaly_scores (zscore_v2 & iforest_v2).\n"
                    "Fréquence cible : post-dbt.\n"
                    "Seuils : 🟢 <120m | 🟠 120-240m | 🔴 >240m."
                ),
            )
            if ts_dict.get("ml_scored_at"):
                st.caption(f"UTC : {ts_dict['ml_scored_at'].strftime('%Y-%m-%d %H:%M')}")

    st.divider()
