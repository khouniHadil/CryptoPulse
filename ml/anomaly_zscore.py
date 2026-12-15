"""ml/anomaly_zscore.py
─────────────────────────────────────────────────────────────────────────────
Détection d'anomalies par Z-score glissant :
  - v1 (zscore_v1, baseline historique) :
      - Moyenne et écart-type sur return_pct et total_volume cumulé 24h.
      - Seuil |z| > 3.0.
  - v2 (zscore_v2, modèle corrigé) :
      - Échelle robuste : Médiane et MAD (Median Absolute Deviation) normalisée (1.4826 * MAD).
      - Plancher d'écart-type sur le rendement (ret_floor=0.20%) : évite les alertes
        artéfactuelles sur les stablecoins (Tether, DAI, USDC) dues à une dispersion quasi nulle,
        tout en préservant la détection d'un vrai dépeg (|r| > 0.8%).
      - Correction de la feature volume : utilise la variation de volume entre deux relevés
        consécutifs (log-ratio instantané) au lieu du volume 24h cumulé persistant.
        Plancher d'échelle vol_floor=0.10.
      - Seuil |z| > 4.0 par défaut (calibré pour cibler ~0.5% à 2% d'alertes en queue de
        distribution leptokurtique).
  - Fenêtre causale [t - 24h, t) excluant strictement le point évalué (closed='left').
  - Si le nombre d'observations valides est < min_obs, le score vaut NULL (None / np.nan).
  - Insertion idempotente sur clé (coin_id, last_updated, model_name).
"""

from __future__ import annotations

import datetime

import numpy as np
import pandas as pd


def calc_mad_from_window(window_vals: np.ndarray) -> float:
    """Calcule la MAD (Median Absolute Deviation) sur un tableau NumPy en ignorant les NaN."""
    valid = window_vals[~np.isnan(window_vals)]
    if len(valid) == 0:
        return np.nan
    med = np.median(valid)
    return float(np.median(np.abs(valid - med)))


def compute_zscore_anomalies(
    df: pd.DataFrame,
    window: str = "24h",
    min_obs: int = 20,
    threshold: float | None = None,
    model_name: str = "zscore_v2",
    ret_floor: float = 0.20,
    vol_floor: float = 0.10,
) -> pd.DataFrame:
    """Calcule le Z-score glissant causal pour chaque coin.

    Paramètres :
        df : DataFrame contenant au minimum ['coin_id', 'last_updated', 'return_pct', 'total_volume'].
        window : Largeur de la fenêtre temporelle glissante (défaut: '24h').
        min_obs : Nombre minimal d'observations requises dans [t-window, t).
        threshold : Seuil |z| d'anomalie. Si None, vaut 3.0 pour v1 et 4.0 pour v2.
        model_name : Version du modèle ('zscore_v2' ou 'zscore_v1').
        ret_floor : Plancher de dispersion en % sur le rendement (v2 uniquement, défaut: 0.20%).
        vol_floor : Plancher de dispersion sur le log-ratio de volume (v2 uniquement, défaut: 0.10).

    Retourne :
        DataFrame avec les colonnes :
        ['coin_id', 'last_updated', 'zscore_return', 'zscore_volume', 'is_anomaly', 'model_name', 'scored_at']
    """
    if threshold is None:
        threshold = 3.0 if model_name == "zscore_v1" else 4.0

    if df.empty:
        return pd.DataFrame(
            columns=[
                "coin_id",
                "last_updated",
                "zscore_return",
                "zscore_volume",
                "is_anomaly",
                "model_name",
                "scored_at",
            ]
        )

    required_cols = {"coin_id", "last_updated", "return_pct", "total_volume"}
    missing = required_cols - set(df.columns)
    if missing:
        raise ValueError(f"Colonnes manquantes dans fact_prices : {missing}")

    work_df = df.copy()
    work_df["last_updated"] = pd.to_datetime(work_df["last_updated"])
    work_df = work_df.sort_values(["coin_id", "last_updated"]).reset_index(drop=True)

    results: list[pd.DataFrame] = []
    now_utc = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)

    for _coin_id, group in work_df.groupby("coin_id", sort=False):
        sub = group.sort_values("last_updated").copy()
        roll = sub.rolling(window, on="last_updated", closed="left")

        if model_name == "zscore_v1":
            # ── V1 : Classique moyenne / écart-type et total_volume cumulé ────
            ret_count = roll["return_pct"].count()
            ret_mean = roll["return_pct"].mean()
            ret_std = roll["return_pct"].std()

            valid_ret = (ret_count >= min_obs) & sub["return_pct"].notna()
            z_ret = pd.Series(np.nan, index=sub.index, dtype=float)
            has_ret_std = valid_ret & (ret_std > 1e-12)
            z_ret[has_ret_std] = (
                sub.loc[has_ret_std, "return_pct"] - ret_mean[has_ret_std]
            ) / ret_std[has_ret_std]
            zero_ret_std = valid_ret & (ret_std <= 1e-12) & (sub["return_pct"] == ret_mean)
            z_ret[zero_ret_std] = 0.0
            diff_ret = sub["return_pct"] - ret_mean
            shock_ret = valid_ret & (ret_std <= 1e-12) & (diff_ret.abs() > 1e-12)
            z_ret[shock_ret] = np.sign(diff_ret[shock_ret]) * 999.0

            vol_count = roll["total_volume"].count()
            vol_mean = roll["total_volume"].mean()
            vol_std = roll["total_volume"].std()

            valid_vol = (vol_count >= min_obs) & sub["total_volume"].notna()
            z_vol = pd.Series(np.nan, index=sub.index, dtype=float)
            has_vol_std = valid_vol & (vol_std > 1e-12)
            z_vol[has_vol_std] = (
                sub.loc[has_vol_std, "total_volume"] - vol_mean[has_vol_std]
            ) / vol_std[has_vol_std]
            zero_vol_std = valid_vol & (vol_std <= 1e-12) & (sub["total_volume"] == vol_mean)
            z_vol[zero_vol_std] = 0.0
            diff_vol = sub["total_volume"] - vol_mean
            shock_vol = valid_vol & (vol_std <= 1e-12) & (diff_vol.abs() > 1e-12)
            z_vol[shock_vol] = np.sign(diff_vol[shock_vol]) * 999.0

        else:
            # ── V2 : Échelle robuste (Médiane + MAD), plancher stablecoins et log-ratio volume ──
            # 1. Rendement robuste
            ret_count = roll["return_pct"].count()
            ret_med = roll["return_pct"].median()
            ret_mad = roll["return_pct"].apply(calc_mad_from_window, raw=True)

            scale_ret = np.maximum(1.4826 * ret_mad, ret_floor)
            valid_ret = (ret_count >= min_obs) & sub["return_pct"].notna()

            z_ret = pd.Series(np.nan, index=sub.index, dtype=float)
            z_ret[valid_ret] = (sub.loc[valid_ret, "return_pct"] - ret_med[valid_ret]) / scale_ret[
                valid_ret
            ]

            # 2. Volume robuste : variation instantanée entre relevés (log-ratio)
            vol_shock = np.log(
                sub["total_volume"] / sub["total_volume"].shift(1).replace(0, np.nan)
            )
            sub["_vol_shock"] = vol_shock
            roll_shock = sub.rolling(window, on="last_updated", closed="left")

            vol_count = roll_shock["_vol_shock"].count()
            vol_med = roll_shock["_vol_shock"].median()
            vol_mad = roll_shock["_vol_shock"].apply(calc_mad_from_window, raw=True)

            scale_vol = np.maximum(1.4826 * vol_mad, vol_floor)
            valid_vol = (vol_count >= min_obs) & sub["_vol_shock"].notna()

            z_vol = pd.Series(np.nan, index=sub.index, dtype=float)
            z_vol[valid_vol] = (sub.loc[valid_vol, "_vol_shock"] - vol_med[valid_vol]) / scale_vol[
                valid_vol
            ]

        # Décision d'anomalie
        has_score = z_ret.notna() | z_vol.notna()
        anom_ret = z_ret.abs() > threshold
        anom_vol = z_vol.abs() > threshold

        is_anom = pd.Series(None, index=sub.index, dtype=object)
        is_anom[has_score] = (anom_ret[has_score] | anom_vol[has_score]).astype(bool)

        out_sub = pd.DataFrame(
            {
                "coin_id": sub["coin_id"],
                "last_updated": sub["last_updated"],
                "zscore_return": z_ret,
                "zscore_volume": z_vol,
                "is_anomaly": is_anom,
                "model_name": model_name,
                "scored_at": now_utc,
            }
        )
        results.append(out_sub)

    return pd.concat(results, ignore_index=True)
