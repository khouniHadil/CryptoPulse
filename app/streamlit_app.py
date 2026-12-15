"""
app/streamlit_app.py
─────────────────────────────────────────────────────────────────────────────
Page d'accueil de l'application CryptoPulse Dashboard.
Comprend :
  - Configuration de la page Streamlit (titre, layout, icône).
  - Bandeau de fraîcheur unifié (Bronze, Gold, ML).
  - KPIs macro du marché (Market Cap globale, Dominance BTC sur le top 50, Volume 24h).
  - 2 ou 3 phrases d'insights factuels générées à partir des données réelles
    (citant source, fenêtre temporelle et taille d'échantillon N).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app.components import render_freshness_banner
from app.db import (
    DatabaseConfigurationError,
    DatabaseConnectionError,
    get_btc_dominance_data,
    get_connection,
    get_sentiment_history,
    get_systemic_events_24h,
    get_top10_market_data,
    get_volatility_table,
)

# Configuration globale de l'application
st.set_page_config(
    page_title="CryptoPulse | Analytics & ML Dashboard",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)


def main() -> None:
    st.title("⚡ CryptoPulse Analytics")
    st.caption(
        "Surveillance en quasi temps réel, métriques de volatilité, corrélations "
        "et détection d'anomalies de marché par apprentissage automatique."
    )

    # 1. Connexion sécurisée en lecture seule
    try:
        conn, is_local_mode = get_connection()
    except DatabaseConfigurationError as e:
        st.error(f"⚠️ **Configuration requise** : {e}")
        st.info(
            "👉 Pour tester l'application en local sur les données synthétiques de test, "
            "définissez la variable d'environnement : `APP_MODE=local`."
        )
        st.stop()
    except DatabaseConnectionError as e:
        st.error(f"❌ **Erreur de connexion** : {e}")
        st.stop()
    except Exception:
        st.error("❌ **Erreur inattendue lors de la connexion.**")
        st.stop()

    # 2. Bandeau d'observabilité de la fraîcheur
    render_freshness_banner(conn, is_local_mode=is_local_mode)

    # 3. KPIs Macro
    dom_data = get_btc_dominance_data(conn)
    top10_df = get_top10_market_data(conn)

    tot_mcap = dom_data.get("total_market_cap", 0.0)
    btc_dom = dom_data.get("btc_dominance_pct")
    tot_vol = float(top10_df["total_volume"].sum()) if not top10_df.empty else 0.0
    tracked_coins = dom_data.get("n_coins", 0)

    st.subheader("📊 Vue d'ensemble Macro")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.metric(
            label="Capitalisation Suivie (Top 50)",
            value=f"${tot_mcap:,.0f}" if tot_mcap > 0 else "Indisponible",
            help=f"Somme des market caps du panier ({tracked_coins} cryptos suivies au dernier relevé).",
        )
    with c2:
        st.metric(
            label="Dominance Bitcoin (panier suivi)",
            value=f"{btc_dom:.2f} %" if btc_dom is not None else "Indisponible",
            help="Formule : (Market Cap BTC / Somme Market Caps des cryptos suivies) * 100.",
        )
    with c3:
        st.metric(
            label="Volume 24 h (Top 10)",
            value=f"${tot_vol:,.0f}" if tot_vol > 0 else "Indisponible",
            help="Volume d'échange cumulé sur 24h des 10 plus grandes cryptomonnaies du panier.",
        )

    st.divider()

    # 4. Insights Clés 100 % Dérivés des Données
    st.subheader("💡 Insights Factuels de Marché")
    st.caption(
        "Chaque phrase cite obligatoirement sa source, sa fenêtre d'observation et la taille d'échantillon N."
    )

    insights: list[str] = []

    # ── Insight 1 : Volatilité ───────────────────────────────────────────────
    try:
        vol_df = get_volatility_table(conn)
        if not vol_df.empty and "vol_24h" in vol_df.columns:
            valid_vol = vol_df.dropna(subset=["vol_24h"])
            if not valid_vol.empty:
                top_vol = valid_vol.iloc[0]
                coin_name = top_vol.get("name") or top_vol.get("coin_id")
                vol_val = float(top_vol["vol_24h"])
                n_obs = int(top_vol.get("n_obs_24h", 0))
                date_key = str(top_vol.get("date_key", ""))
                insights.append(
                    f"📌 **Volatilité la plus élevée** : **{coin_name}** enregistre la plus forte "
                    f"volatilité sur 24 h avec **{vol_val:.2f} %** "
                    f"(Source : `gold.mart_volatility`, fenêtre : 24 h jusqu'à la date `{date_key}`, "
                    f"$N = {n_obs}$ observations)."
                )
    except Exception:
        pass

    # ── Insight 2 : Anomalies & Événement Systémique ─────────────────────────
    try:
        events_df = get_systemic_events_24h(conn)
        if not events_df.empty:
            systemic = events_df[events_df["is_systemic"] == True]  # noqa: E712
            if not systemic.empty:
                first_sys = systemic.iloc[0]
                b_time = str(first_sys.get("bucket_time", ""))
                n_anom = int(first_sys.get("anomalies_count", 0))
                n_tot = int(first_sys.get("total_non_stable_coins", 0))
                model_name = str(first_sys.get("model_name", "zscore_v2"))
                insights.append(
                    f"⚠️ **Choc systémique détecté** : **{n_anom}** cryptos non stables sur **{n_tot}** "
                    f"ont déclenché une alerte simultanée au créneau de `{b_time}` "
                    f"(Source : `gold.mart_anomaly_events`, modèle : `{model_name}`, "
                    f"fenêtre : 15 min glissantes, $N = {n_tot}$ cryptos non stables scorées)."
                )
            else:
                n_buckets = len(events_df)
                insights.append(
                    f"✅ **Stabilité systémique** : aucun choc systémique (seuil $\\ge 30\\%$) n'a été "
                    f"observé sur les dernières 24 heures "
                    f"(Source : `gold.mart_anomaly_events`, fenêtre : 24 dernières heures, "
                    f"$N = {n_buckets}$ créneaux de 15 min analysés)."
                )
    except Exception:
        pass

    # ── Insight 3 : Sentiment de Marché ──────────────────────────────────────
    try:
        sent_df = get_sentiment_history(conn)
        if not sent_df.empty:
            latest_sent = sent_df.iloc[0]
            val_date = str(latest_sent.get("value_date", ""))
            fg_val = int(latest_sent.get("fear_greed_value", 0))
            zone = str(latest_sent.get("value_classification", "Neutral"))
            avg_ret = latest_sent.get("avg_return_pct")
            n_obs = int(latest_sent.get("n_obs", 0))
            ret_str = (
                f"avec un rendement 24 h moyen de **{avg_ret:+.2f} %**" if pd.notna(avg_ret) else ""
            )

            insights.append(
                f"🧭 **Sentiment de marché actuel** : l'indice Fear & Greed est en zone **{zone}** "
                f"({fg_val}/100 au `{val_date}`) {ret_str} "
                f"(Source : `gold.mart_sentiment`, fenêtre : observation journalière du `{val_date}`, "
                f"$N = {n_obs}$ coins analysés)."
            )
    except Exception:
        pass

    if insights:
        for ins in insights:
            st.markdown(f"- {ins}")
    else:
        st.info(
            "ℹ️ Données d'insights insuffisantes ou indisponibles pour générer le récapitulatif."
        )

    st.divider()
    st.markdown(
        "Utilisez le menu latéral pour naviguer entre les pages :  \n"
        "1. **Vue Marché** : Classement Top 10, variations et comparaison Base 100.  \n"
        "2. **Volatilité** : Rangs de volatilité 24 h/7 j et corrélations avec Bitcoin.  \n"
        "3. **Sentiment** : Historique Fear & Greed et rendements par zone.  \n"
        "4. **Anomalies** : Alertes ML dernières 24 h et détection des chocs systémiques."
    )


if __name__ == "__main__":
    main()
