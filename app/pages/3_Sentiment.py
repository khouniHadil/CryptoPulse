"""
app/pages/3_Sentiment.py
─────────────────────────────────────────────────────────────────────────────
Page 3 : Sentiment de Marché (Fear & Greed Index).
Contenu :
  - Bandeau de fraîcheur.
  - Évolution temporelle de l'indice Fear & Greed.
  - Analyse croisée par zone de sentiment (mart_sentiment) :
    Rendement moyen 24 h, rendement à J+1 et nombre d'observations N.
  - Avertissement méthodologique obligatoire : "corrélation ≠ causalité, échantillon court".
"""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from app.components import render_freshness_banner
from app.db import get_connection, get_sentiment_history

st.set_page_config(page_title="Sentiment de Marché | CryptoPulse", page_icon="🧭", layout="wide")


def main() -> None:
    st.title("🧭 Sentiment de Marché & Indice Fear & Greed")

    try:
        conn, is_local_mode = get_connection()
    except Exception as e:
        st.error(f"Erreur de connexion : {e}")
        st.stop()

    render_freshness_banner(conn, is_local_mode=is_local_mode)

    # Avertissement méthodologique obligatoire
    st.warning(
        "⚠️ **Avertissement méthodologique** :  \n"
        "**Corrélation ≠ Causalité**. L'échantillon historique disponible est court et ne constitue "
        "en aucun cas un indicateur prédictif infaillible des performances futures du marché."
    )

    sent_df = get_sentiment_history(conn)
    if sent_df.empty:
        st.info("Aucune donnée de sentiment disponible.")
        st.stop()

    latest = sent_df.iloc[0]
    c1, c2, c3 = st.columns(3)
    with c1:
        st.metric(
            label="Dernière Valeur Fear & Greed",
            value=f"{int(latest['fear_greed_value'])} / 100",
            delta=f"Zone : {latest['value_classification']}",
        )
    with c2:
        avg_ret = latest.get("avg_return_pct")
        st.metric(
            label="Rendement Moyen du Jour (Panier)",
            value=f"{avg_ret:+.2f} %" if pd.notna(avg_ret) else "N/A",
        )
    with c3:
        st.metric(
            label="Date de la dernière mesure",
            value=str(latest.get("value_date", "")),
        )

    st.divider()

    # 1. Évolution temporelle de l'indice
    st.subheader("📈 Historique de l'Indice Fear & Greed")
    fig_line = px.line(
        sent_df.sort_values("value_date"),
        x="value_date",
        y="fear_greed_value",
        color="value_classification",
        labels={
            "value_date": "Date",
            "fear_greed_value": "Score (0 = Extreme Fear, 100 = Extreme Greed)",
            "value_classification": "Zone",
        },
        title="Évolution du Score Fear & Greed dans le Temps",
    )
    fig_line.add_hrect(
        y0=0, y1=25, line_width=0, fillcolor="red", opacity=0.1, annotation_text="Extreme Fear"
    )
    fig_line.add_hrect(
        y0=25, y1=45, line_width=0, fillcolor="orange", opacity=0.1, annotation_text="Fear"
    )
    fig_line.add_hrect(
        y0=45, y1=55, line_width=0, fillcolor="gray", opacity=0.1, annotation_text="Neutral"
    )
    fig_line.add_hrect(
        y0=55, y1=75, line_width=0, fillcolor="lightgreen", opacity=0.1, annotation_text="Greed"
    )
    fig_line.add_hrect(
        y0=75, y1=100, line_width=0, fillcolor="green", opacity=0.1, annotation_text="Extreme Greed"
    )

    st.plotly_chart(fig_line, use_container_width=True)

    st.divider()

    # 2. Agrégation par zone de sentiment (mart_sentiment)
    st.subheader("🎯 Rendements Moyens par Zone de Sentiment")
    st.caption(
        "Agrégation historique issue de `gold.mart_sentiment` : compare le rendement "
        "moyen intra-journalier et le rendement à J+1 selon l'état d'esprit du marché."
    )

    agg_sent = (
        sent_df.groupby("value_classification")
        .agg(
            n_jours=("value_date", "count"),
            avg_fg_score=("fear_greed_value", "mean"),
            avg_return_day=("avg_return_pct", "mean"),
            avg_return_next_day=("avg_return_pct_next_day", "mean"),
            total_observations_coins=("n_obs", "sum"),
        )
        .reset_index()
    )

    disp_agg = agg_sent.copy()
    disp_agg["Rendement Moyen Jour (%)"] = disp_agg["avg_return_day"].map(
        lambda x: f"{x:+.2f} %" if pd.notna(x) else "N/A"
    )
    disp_agg["Rendement Moyen J+1 (%)"] = disp_agg["avg_return_next_day"].map(
        lambda x: f"{x:+.2f} %" if pd.notna(x) else "N/A"
    )
    disp_agg["Score Moyen"] = disp_agg["avg_fg_score"].map(lambda x: f"{x:.1f} / 100")
    disp_agg["Jours observés (N)"] = disp_agg["n_jours"].map(lambda x: f"{int(x)} j")
    disp_agg["Observations cryptos (N)"] = disp_agg["total_observations_coins"].map(
        lambda x: f"{int(x):,}"
    )

    cols_show = [
        "value_classification",
        "Score Moyen",
        "Rendement Moyen Jour (%)",
        "Rendement Moyen J+1 (%)",
        "Jours observés (N)",
        "Observations cryptos (N)",
    ]

    st.dataframe(
        disp_agg[cols_show].rename(columns={"value_classification": "Zone de Sentiment"}),
        use_container_width=True,
        hide_index=True,
    )


if __name__ == "__main__":
    main()
