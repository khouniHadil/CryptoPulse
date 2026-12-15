"""
app/pages/4_Anomalies.py
─────────────────────────────────────────────────────────────────────────────
Page 4 : Détection d'Anomalies de Marché (Modèles ML).
Contenu :
  - Bandeau de fraîcheur.
  - Filtres interactifs : Modèle (zscore_v2, iforest_v2) et Coin.
  - Détection et regroupement des événements systémiques (mart_anomaly_events) :
    Si un créneau de 15 min enregistre >= 30 % des coins non stables en alerte simultanée,
    affichage d'UNE SEULE ligne d'alerte systémique avec expander dépliable.
  - Tableau des anomalies individuelles des dernières 24 heures.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app.components import render_freshness_banner
from app.db import (
    get_anomalies_24h,
    get_connection,
    get_systemic_events_24h,
    query_df,
)

st.set_page_config(page_title="Détection d'Anomalies | CryptoPulse", page_icon="🚨", layout="wide")


def main() -> None:
    st.title("🚨 Détection d'Anomalies de Marché (ML)")
    st.caption(
        "Surveillance des mouvements anormaux de rendement et de volume détectés "
        "par les modèles zscore_v2 (statistique robuste) et iforest_v2 (Isolation Forest multi-features)."
    )

    try:
        conn, is_local_mode = get_connection()
    except Exception as e:
        st.error(f"Erreur de connexion : {e}")
        st.stop()

    render_freshness_banner(conn, is_local_mode=is_local_mode)

    # 1. Filtres interactifs
    st.subheader("🔍 Filtres d'Analyse (Dernières 24 Heures)")
    f1, f2 = st.columns(2)

    with f1:
        selected_model = st.selectbox(
            "Modèle de détection :",
            options=["Tous", "zscore_v2", "iforest_v2"],
            index=0,
            help="zscore_v2 : score MAD robuste | iforest_v2 : Isolation Forest (contamination 1.5%)",
        )

    # Récupération de la liste des coins pour le filtre
    coins_query = "SELECT DISTINCT coin_id FROM gold.mart_anomalies ORDER BY coin_id"
    coins_df = query_df(conn, coins_query)
    coin_options = ["Tous"] + (coins_df["coin_id"].tolist() if not coins_df.empty else [])

    with f2:
        selected_coin = st.selectbox(
            "Filtrer par cryptomonnaie :",
            options=coin_options,
            index=0,
        )

    st.divider()

    # 2. Section des Chocs Systémiques (mart_anomaly_events)
    st.subheader("🌐 Événements Systémiques (Créneaux de 15 minutes)")
    st.caption(
        "Règle de gouvernance dbt (`gold.mart_anomaly_events`) :  \n"
        "- Les relevés d'un même batch sont regroupés par créneau de 15 minutes (`time_bucket`).  \n"
        "- Les stablecoins sont exclus de l'analyse (non pertinents pour un choc de marché).  \n"
        "- Dénominateur : cryptos non stables dont le score est non NULL au créneau.  \n"
        "- Si au moins **30 % des coins scorés** sont en alerte simultanée (et au moins 20 coins scorés), "
        "l'incident est classé comme **Choc Systémique** et regroupé en une seule alerte."
    )

    events_df = get_systemic_events_24h(conn, model_name=selected_model)

    if events_df.empty:
        st.info("Aucun relevé disponible sur les 24 dernières heures.")
    else:
        systemic_df = events_df[events_df["is_systemic"] == True]  # noqa: E712

        if systemic_df.empty:
            st.success("✅ **Aucun choc systémique détecté sur les dernières 24 heures.**")
        else:
            st.error(
                f"⚠️ **{len(systemic_df)} créneau(x) en Choc Systémique (alerte >= 30 % des coins) :**"
            )

            # Affichage synthétique avec expander dépliable au lieu de polluer avec N lignes
            for _, event in systemic_df.iterrows():
                b_time = event["bucket_time"]
                m_name = event["model_name"]
                n_anom = int(event["anomalies_count"])
                n_tot = int(event["total_non_stable_coins"])
                ratio = float(event["anomaly_ratio"]) * 100.0

                with st.expander(
                    f"🚨 Choc Systémique – {b_time} UTC | Modèle : {m_name} "
                    f"({n_anom} / {n_tot} coins en alerte – {ratio:.1f} %)"
                ):
                    st.markdown(
                        f"- **Fenêtre temporelle** : de `{event['window_start_utc']}` à `{event['window_end_utc']}`  \n"
                        f"- **Coins en alerte** : `{n_anom}` sur `{n_tot}` non stables scorés  \n"
                        f"- **Taux d'alerte** : `{ratio:.1f} %` (seuil critique : 30 %)"
                    )
                    # Détail des coins alertés à ce créneau
                    detail_sql = """
                    SELECT
                        a.coin_id,
                        a.last_updated,
                        a.zscore_return,
                        a.zscore_volume,
                        a.scored_at
                    FROM gold.mart_anomalies a
                    LEFT JOIN reference.stablecoins s ON a.coin_id = s.coin_id
                    WHERE (s.is_stable IS NULL OR s.is_stable = FALSE)
                      AND a.is_anomaly = TRUE
                      AND time_bucket(INTERVAL '15 minutes', a.last_updated) = ?
                      AND a.model_name = ?
                    ORDER BY ABS(a.zscore_return) DESC NULLS LAST
                    """
                    detail_df = query_df(conn, detail_sql, params=[b_time, m_name])
                    if not detail_df.empty:
                        disp_det = detail_df.copy()
                        disp_det["Z-Score Rendement"] = disp_det["zscore_return"].map(
                            lambda x: f"{x:+.2f}" if pd.notna(x) else "N/A"
                        )
                        disp_det["Z-Score Volume"] = disp_det["zscore_volume"].map(
                            lambda x: f"{x:+.2f}" if pd.notna(x) else "N/A"
                        )
                        st.dataframe(
                            disp_det[
                                ["coin_id", "last_updated", "Z-Score Rendement", "Z-Score Volume"]
                            ].rename(columns={"coin_id": "Crypto", "last_updated": "Relevé UTC"}),
                            use_container_width=True,
                            hide_index=True,
                        )

    st.divider()

    # 3. Tableau des Alertes Individuelles (Dernières 24h)
    st.subheader("📋 Liste des Alertes d'Anomalies Individuelles")
    st.caption("Relevés marqués comme anomalie (`is_anomaly = true`) par les modèles ML.")

    anom_df = get_anomalies_24h(conn, model_name=selected_model, coin_id=selected_coin)

    if anom_df.empty:
        st.info("Aucune anomalie individuelle détectée pour les filtres sélectionnés.")
    else:
        disp_anom = anom_df[anom_df["is_anomaly"] == True].copy()  # noqa: E712
        if disp_anom.empty:
            st.info("Aucune anomalie active (is_anomaly = true) sur la période sélectionnée.")
        else:
            disp_anom["Z-Score Rendement"] = disp_anom["zscore_return"].map(
                lambda x: f"{x:+.2f}" if pd.notna(x) else "N/A"
            )
            disp_anom["Z-Score Volume"] = disp_anom["zscore_volume"].map(
                lambda x: f"{x:+.2f}" if pd.notna(x) else "N/A"
            )

            cols_show = [
                "coin_id",
                "last_updated",
                "model_name",
                "Z-Score Rendement",
                "Z-Score Volume",
            ]
            st.dataframe(
                disp_anom[cols_show].rename(
                    columns={
                        "coin_id": "Crypto",
                        "last_updated": "Horodatage UTC",
                        "model_name": "Modèle",
                    }
                ),
                use_container_width=True,
                hide_index=True,
            )


if __name__ == "__main__":
    main()
