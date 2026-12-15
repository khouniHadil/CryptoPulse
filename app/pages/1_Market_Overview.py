"""
app/pages/1_Market_Overview.py
─────────────────────────────────────────────────────────────────────────────
Page 1 : Vue Marché.
Contenu :
  - Bandeau de fraîcheur.
  - Dominance Bitcoin parmi les 50 cryptomonnaies suivies avec formule explicite.
  - Tableau interactif Top 10 par capitalisation (prix, volume, market cap, variations).
  - Graphiques Plotly : courbes de prix normalisées en Base 100 (24h et 7j).
"""

from __future__ import annotations

import plotly.express as px
import streamlit as st

from app.components import (
    normalize_base_100,
    render_freshness_banner,
)
from app.db import (
    get_btc_dominance_data,
    get_connection,
    get_price_history_for_coins,
    get_top10_market_data,
)

st.set_page_config(page_title="Vue Marché | CryptoPulse", page_icon="📈", layout="wide")


def main() -> None:
    st.title("📈 Vue Marché & Top Capitalisations")

    try:
        conn, is_local_mode = get_connection()
    except Exception as e:
        st.error(f"Erreur de connexion : {e}")
        st.stop()

    render_freshness_banner(conn, is_local_mode=is_local_mode)

    # 1. Dominance BTC parmi le panier des cryptos suivies
    dom_data = get_btc_dominance_data(conn)
    btc_dom = dom_data.get("btc_dominance_pct")
    btc_mcap = dom_data.get("btc_market_cap", 0.0)
    tot_mcap = dom_data.get("total_market_cap", 0.0)
    n_coins = dom_data.get("n_coins", 0)

    st.subheader("🪙 Dominance Bitcoin (Panier Suivi)")
    st.caption(
        "Mesure la part relative de Bitcoin parmi les 50 plus grosses cryptomonnaies "
        "suivies par CryptoPulse (et non la dominance mondiale globale incluant l'ensemble des tokens existants)."
    )

    c1, c2 = st.columns([1, 2])
    with c1:
        st.metric(
            label="Dominance BTC (parmi les 50 suivies)",
            value=f"{btc_dom:.2f} %" if btc_dom is not None else "N/A",
            help="Formule : (Market Cap Bitcoin / Somme des Market Caps du panier) * 100",
        )
    with c2:
        with st.expander("ℹ️ Formule de calcul détaillée"):
            st.latex(
                r"\text{Dominance BTC}_{\text{CryptoPulse}} = "
                r"\frac{\text{MarketCap}_{\text{BTC}}}{\sum_{i=1}^{50} \text{MarketCap}_i} \times 100"
            )
            st.markdown(
                f"- **Market Cap Bitcoin** : `${btc_mcap:,.0f}`  \n"
                f"- **Capitalisation totale du panier ({n_coins} coins)** : `${tot_mcap:,.0f}`"
            )

    st.divider()

    # 2. Tableau Top 10 par Capitalisation
    st.subheader("🏆 Top 10 Cryptomonnaies par Capitalisation")
    top10_df = get_top10_market_data(conn)

    if top10_df.empty:
        st.warning("Aucune donnée de marché disponible.")
    else:
        disp_df = top10_df.copy()
        disp_df["Prix ($)"] = disp_df["current_price"].map(
            lambda x: f"${x:,.2f}" if x >= 1 else f"${x:,.4f}"
        )
        disp_df["Market Cap ($)"] = disp_df["market_cap"].map(lambda x: f"${x:,.0f}")
        disp_df["Volume 24h ($)"] = disp_df["total_volume"].map(lambda x: f"${x:,.0f}")
        disp_df["Variation 24h (%)"] = disp_df["price_change_pct_24h"].map(
            lambda x: f"{x:+.2f} %" if x is not None else "N/A"
        )

        show_cols = [
            "name",
            "symbol",
            "Prix ($)",
            "Variation 24h (%)",
            "Market Cap ($)",
            "Volume 24h ($)",
        ]
        st.dataframe(
            disp_df[show_cols].rename(columns={"name": "Nom", "symbol": "Symbole"}),
            use_container_width=True,
            hide_index=True,
        )

    st.divider()

    # 3. Courbes de Prix Normalisées en Base 100
    st.subheader("📊 Courbes de Prix Normalisées (Base 100)")
    st.caption(
        "Permet de comparer directement la dynamique relative de plusieurs actifs : "
        "toutes les séries débutent à 100 à $t_0$ ($P_t / P_0 \\times 100$)."
    )

    available_coins = (
        top10_df["coin_id"].tolist() if not top10_df.empty else ["bitcoin", "ethereum", "solana"]
    )
    default_selected = [c for c in ["bitcoin", "ethereum", "solana"] if c in available_coins]
    if not default_selected and available_coins:
        default_selected = available_coins[:3]

    selected_coins = st.multiselect(
        "Sélectionnez les actifs à comparer :",
        options=available_coins,
        default=default_selected,
    )

    timeframe = st.radio(
        "Fenêtre d'analyse :",
        options=["24 heures", "7 jours"],
        horizontal=True,
    )
    hours = 24 if timeframe == "24 heures" else 168

    if selected_coins:
        hist_df = get_price_history_for_coins(conn, selected_coins, hours_lookback=hours)
        if hist_df.empty:
            st.warning("Historique de prix insuffisant pour la sélection.")
        else:
            norm_df = normalize_base_100(hist_df)
            fig = px.line(
                norm_df,
                x="last_updated",
                y="price_base_100",
                color="coin_id",
                labels={
                    "last_updated": "Date et Heure (UTC)",
                    "price_base_100": "Prix Relatif (Base 100 à t0)",
                    "coin_id": "Actif",
                },
                title=f"Performance Relative normalisée ({timeframe})",
            )
            fig.update_layout(
                hovermode="x unified",
                xaxis_title="Horodatage UTC",
                yaxis_title="Base 100",
                legend_title="Cryptomonnaie",
            )
            st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("Sélectionnez au moins une cryptomonnaie pour afficher le graphique.")


if __name__ == "__main__":
    main()
