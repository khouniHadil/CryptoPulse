"""
app/pages/2_Volatility.py
─────────────────────────────────────────────────────────────────────────────
Page 2 : Volatilité & Corrélations.
Contenu :
  - Bandeau de fraîcheur.
  - Classement par volatilité 24 h (vol_24h) avec graphique Plotly.
  - Évolution temporelle et tableau comparatif vol_24h vs vol_7d.
  - Tableau des corrélations 7 j avec Bitcoin (mart_correlation) :
    Les valeurs NULL sont obligatoirement explicitées avec les seuils réels :
      - vol_7d : min_obs = 336 observations requises.
      - corr_btc : min_obs = 84 observations requises.
      - Jamais affichées à 0 !
"""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from app.components import (
    format_null_correlation,
    format_null_volatility,
    render_freshness_banner,
)
from app.db import (
    get_connection,
    get_correlation_table,
    get_volatility_table,
)

st.set_page_config(
    page_title="Volatilité & Corrélations | CryptoPulse", page_icon="📉", layout="wide"
)


def main() -> None:
    st.title("📉 Volatilité & Corrélations avec Bitcoin")

    try:
        conn, is_local_mode = get_connection()
    except Exception as e:
        st.error(f"Erreur de connexion : {e}")
        st.stop()

    render_freshness_banner(conn, is_local_mode=is_local_mode)

    vol_df = get_volatility_table(conn)
    corr_df = get_correlation_table(conn)

    if vol_df.empty:
        st.warning("Aucune métrique de volatilité disponible.")
        st.stop()

    # 1. Classement Volatilité 24h
    st.subheader("🔥 Classement par Volatilité 24 h (vol_24h)")
    st.caption(
        "Écart-type des rendements sur fenêtre glissante 24h (seuil minimal dbt : 48 relevés). "
        "Les stablecoins et actifs à faible dispersion figurent en bas de classement."
    )

    valid_vol = vol_df.dropna(subset=["vol_24h"]).copy()
    if not valid_vol.empty:
        fig = px.bar(
            valid_vol.head(15),
            x="coin_id",
            y="vol_24h",
            color="vol_24h",
            labels={"coin_id": "Cryptomonnaie", "vol_24h": "Volatilité 24h (%)"},
            title="Top 15 des Cryptomonnaies les plus Volatiles sur 24 heures",
            color_continuous_scale="Reds",
        )
        fig.update_layout(xaxis_tickangle=-45)
        st.plotly_chart(fig, use_container_width=True)

    st.divider()

    # 2. Tableau détaillé Volatilité 24h & 7j
    st.subheader("📋 Métriques de Volatilité (24 h vs 7 j)")
    st.caption(
        "Règle de gouvernance dbt : si l'historique est insuffisant (< 336 relevés pour vol_7d), "
        "la métrique est NULL et libellée de façon transparente (jamais 0 %)."
    )

    disp_vol = vol_df.copy()
    disp_vol["Vol 24h (%)"] = disp_vol.apply(
        lambda r: f"{r['vol_24h']:.2f} %"
        if r["vol_24h"] is not None and not pd.isna(r["vol_24h"])
        else "Données insuffisantes (< 48 obs)",
        axis=1,
    )
    disp_vol["Vol 7d (%)"] = disp_vol.apply(
        lambda r: format_null_volatility(r.get("vol_7d"), r.get("n_obs_7d"), min_obs=336),
        axis=1,
    )
    disp_vol["Obs 24h"] = disp_vol["n_obs_24h"].map(lambda x: f"{int(x)}" if pd.notna(x) else "0")
    disp_vol["Obs 7d"] = disp_vol["n_obs_7d"].map(lambda x: f"{int(x)}" if pd.notna(x) else "0")

    cols_vol = ["coin_id", "name", "Vol 24h (%)", "Obs 24h", "Vol 7d (%)", "Obs 7d"]
    st.dataframe(
        disp_vol[cols_vol].rename(columns={"coin_id": "Coin ID", "name": "Nom"}),
        use_container_width=True,
        hide_index=True,
    )

    st.divider()

    # 3. Corrélations 7j avec Bitcoin
    st.subheader("🔗 Corrélation avec Bitcoin sur 7 jours")
    st.caption(
        "Corrélation de Pearson calculée sur les rendements horaires communs des 7 derniers jours "
        "(seuil minimal dbt : min_obs_corr = 84 heures communes, soit 50 % de la fenêtre de 168 h).  \n"
        "**Gestion des indéterminations (NULL)** :  \n"
        "- *'pas assez de données (X / 84 obs requises)'* : historique trop court.  \n"
        "- *'non défini (série constante / stablecoin)'* : écart-type nul (division 0/0).  \n"
        "- **Aucun 0 trompeur n'est inséré à la place d'un NULL.**"
    )

    if corr_df.empty:
        st.info("Aucune donnée de corrélation disponible.")
    else:
        disp_corr = corr_df.copy()
        disp_corr["Corrélation BTC 7d"] = disp_corr.apply(
            lambda r: format_null_correlation(
                r.get("corr_with_btc_7d"), r.get("n_obs"), min_obs=84
            ),
            axis=1,
        )
        disp_corr["Heures communes (N)"] = disp_corr["n_obs"].map(
            lambda x: f"{int(x)} / 168 h" if pd.notna(x) else "0"
        )

        cols_corr = ["coin_id", "name", "Corrélation BTC 7d", "Heures communes (N)"]
        st.dataframe(
            disp_corr[cols_corr].rename(columns={"coin_id": "Coin ID", "name": "Nom"}),
            use_container_width=True,
            hide_index=True,
        )


if __name__ == "__main__":
    main()
