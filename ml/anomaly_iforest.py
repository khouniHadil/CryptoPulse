"""ml/anomaly_iforest.py
─────────────────────────────────────────────────────────────────────────────
Détection d'anomalies par Isolation Forest (scikit-learn) :
  - v1 (iforest_v1, baseline historique) :
      - Features : return_pct, spread_1h_pct, spread_24h_pct, volume_zscore (cumulé 24h).
      - Contamination = 0.02.
  - v2 (iforest_v2, modèle corrigé) :
      - Features stationnaires : return_pct, spread_1h_pct, vol_log_ratio (variation instantanée
        de volume entre deux relevés, ln(V_t / V_{t-1})).
      - Exclusion de spread_24h_pct et du volume cumulé 24h qui créent des biais de persistance
        macro et gonflent artificiellement le taux d'alertes hors échantillon lors des chocs.
      - Contamination = 0.015 (calibré pour ~2% d'alertes hors échantillon sur jours complets).
  - Entraînement par coin : évite de biaiser les anomalies vers les altcoins plus volatils.
  - Réentraînement 1x par jour : entraîné sur les 7 jours précédents [D - 7j, D 00:00:00).
  - Appliqué aux relevés du jour D sans aucune fuite temporelle (t_train < D <= t_eval).
  - Minimum d'observations d'entraînement requis (min_train_obs, défaut: 70).
    Si insuffisant, is_anomaly = NULL.
  - random_state fixé (défaut: 42).
"""

from __future__ import annotations

import datetime

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from ml.anomaly_zscore import calc_mad_from_window


def extract_features(df: pd.DataFrame, model_name: str = "iforest_v2") -> pd.DataFrame:
    """Calcule les features nécessaires à l'Isolation Forest pour chaque coin.

    Features v2 :
      - return_pct : rendement close-to-close (%)
      - vol_log_ratio : variation de volume entre deux relevés ln(V_t / V_{t-1})
      - spread_1h_pct : amplitude 1h basée sur nos relevés
      - zscore_return_calc : z-score robuste du rendement (pour enrichir la sortie)
      - zscore_volume_calc : z-score robuste du volume (pour enrichir la sortie)
    """
    work = df.copy()
    work["last_updated"] = pd.to_datetime(work["last_updated"])
    work = work.sort_values(["coin_id", "last_updated"]).reset_index(drop=True)

    pieces: list[pd.DataFrame] = []

    for _, group in work.groupby("coin_id", sort=False):
        sub = group.sort_values("last_updated").copy()

        # 1. Amplitude 1h sur nos propres relevés [t - 1h, t]
        roll_1h = sub.rolling("1h", on="last_updated", closed="both")
        max_1h = roll_1h["current_price"].max()
        min_1h = roll_1h["current_price"].min()
        valid_price = sub["current_price"].notna() & (sub["current_price"] > 0)
        spread_1h = pd.Series(np.nan, index=sub.index, dtype=float)
        spread_1h[valid_price] = (
            (max_1h[valid_price] - min_1h[valid_price]) / sub.loc[valid_price, "current_price"]
        ) * 100.0
        sub["spread_1h_pct"] = spread_1h

        # 2. Amplitude 24h CoinGecko (utilisée en v1)
        spread_24h = pd.Series(np.nan, index=sub.index, dtype=float)
        valid_24h = (
            valid_price
            & sub["high_24h"].notna()
            & sub["low_24h"].notna()
            & (sub["high_24h"] >= sub["low_24h"])
        )
        spread_24h[valid_24h] = (
            (sub.loc[valid_24h, "high_24h"] - sub.loc[valid_24h, "low_24h"])
            / sub.loc[valid_24h, "current_price"]
        ) * 100.0
        sub["spread_24h_pct"] = spread_24h

        # 3. Variation de volume instantanée (log-ratio) pour v2
        vol_ratio = np.log(sub["total_volume"] / sub["total_volume"].shift(1).replace(0, np.nan))
        sub["vol_log_ratio"] = vol_ratio

        # 4. Z-scores pour sortie / enrichissement
        roll_24h = sub.rolling("24h", on="last_updated", closed="left")

        if model_name == "iforest_v1":
            # v1 historique : total_volume cumulé
            vol_count = roll_24h["total_volume"].count()
            vol_mean = roll_24h["total_volume"].mean()
            vol_std = roll_24h["total_volume"].std()
            valid_vol = (vol_count >= 10) & sub["total_volume"].notna()
            vol_z = pd.Series(np.nan, index=sub.index, dtype=float)
            has_v_std = valid_vol & (vol_std > 1e-12)
            vol_z[has_v_std] = (sub.loc[has_v_std, "total_volume"] - vol_mean[has_v_std]) / vol_std[
                has_v_std
            ]
            zero_v_std = valid_vol & (vol_std <= 1e-12) & (sub["total_volume"] == vol_mean)
            vol_z[zero_v_std] = 0.0
            sub["volume_zscore"] = vol_z

            ret_count = roll_24h["return_pct"].count()
            ret_mean = roll_24h["return_pct"].mean()
            ret_std = roll_24h["return_pct"].std()
            valid_ret = (ret_count >= 10) & sub["return_pct"].notna()
            ret_z = pd.Series(np.nan, index=sub.index, dtype=float)
            has_r_std = valid_ret & (ret_std > 1e-12)
            ret_z[has_r_std] = (sub.loc[has_r_std, "return_pct"] - ret_mean[has_r_std]) / ret_std[
                has_r_std
            ]
            zero_r_std = valid_ret & (ret_std <= 1e-12) & (sub["return_pct"] == ret_mean)
            ret_z[zero_r_std] = 0.0
            sub["zscore_return_calc"] = ret_z
        else:
            # v2 robuste : Médiane & MAD avec planchers
            ret_count = roll_24h["return_pct"].count()
            ret_med = roll_24h["return_pct"].median()
            ret_mad = roll_24h["return_pct"].apply(calc_mad_from_window, raw=True)
            scale_r = np.maximum(1.4826 * ret_mad, 0.20)
            valid_ret = (ret_count >= 10) & sub["return_pct"].notna()
            ret_z = pd.Series(np.nan, index=sub.index, dtype=float)
            ret_z[valid_ret] = (sub.loc[valid_ret, "return_pct"] - ret_med[valid_ret]) / scale_r[
                valid_ret
            ]
            sub["zscore_return_calc"] = ret_z

            roll_shock = sub.rolling("24h", on="last_updated", closed="left")
            vol_count = roll_shock["vol_log_ratio"].count()
            vol_med = roll_shock["vol_log_ratio"].median()
            vol_mad = roll_shock["vol_log_ratio"].apply(calc_mad_from_window, raw=True)
            scale_v = np.maximum(1.4826 * vol_mad, 0.10)
            valid_vol = (vol_count >= 10) & sub["vol_log_ratio"].notna()
            vol_z = pd.Series(np.nan, index=sub.index, dtype=float)
            vol_z[valid_vol] = (sub.loc[valid_vol, "vol_log_ratio"] - vol_med[valid_vol]) / scale_v[
                valid_vol
            ]
            sub["volume_zscore"] = vol_z

        pieces.append(sub)

    return pd.concat(pieces, ignore_index=True) if pieces else pd.DataFrame()


def compute_iforest_anomalies(
    df: pd.DataFrame,
    contamination: float | None = None,
    random_state: int = 42,
    min_train_obs: int = 70,
    train_days: int = 7,
    model_name: str = "iforest_v2",
) -> pd.DataFrame:
    """Entraîne un Isolation Forest par coin et par jour, sans fuite temporelle.

    Pour chaque jour D à évaluer :
      - Fenêtre d'entraînement : [D - train_days, D 00:00:00) strictement antérieure.
      - Si nombre d'observations valides < min_train_obs : prédiction NULL.
      - Application du modèle sur les observations du jour D.
    """
    if contamination is None:
        contamination = 0.02 if model_name == "iforest_v1" else 0.015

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

    featured = extract_features(df, model_name=model_name)
    featured["date"] = featured["last_updated"].dt.floor("D")

    if model_name == "iforest_v1":
        feature_cols = ["return_pct", "spread_1h_pct", "spread_24h_pct", "volume_zscore"]
    else:
        # v2 : features locales stationnaires sans persistance macro 24h
        feature_cols = ["return_pct", "spread_1h_pct", "vol_log_ratio"]

    now_utc = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    out_records: list[dict] = []

    for coin_id, coin_group in featured.groupby("coin_id", sort=False):
        unique_days = sorted(coin_group["date"].unique())

        for eval_day in unique_days:
            eval_day_start = eval_day
            eval_day_end = eval_day + pd.Timedelta(days=1)

            eval_mask = (coin_group["last_updated"] >= eval_day_start) & (
                coin_group["last_updated"] < eval_day_end
            )
            eval_rows = coin_group.loc[eval_mask]
            if eval_rows.empty:
                continue

            train_start = eval_day_start - pd.Timedelta(days=train_days)
            train_mask = (coin_group["last_updated"] >= train_start) & (
                coin_group["last_updated"] < eval_day_start
            )
            train_rows = coin_group.loc[train_mask]
            clean_train = train_rows.dropna(subset=feature_cols)

            earliest_ts = coin_group["last_updated"].min()
            has_full_history = (eval_day_start - earliest_ts).total_seconds() >= (
                train_days * 86400
            )

            if (not has_full_history) or (len(clean_train) < min_train_obs):
                for _, row in eval_rows.iterrows():
                    out_records.append(
                        {
                            "coin_id": coin_id,
                            "last_updated": row["last_updated"],
                            "zscore_return": row["zscore_return_calc"],
                            "zscore_volume": row["volume_zscore"],
                            "is_anomaly": None,
                            "model_name": model_name,
                            "scored_at": now_utc,
                        }
                    )
                continue

            model = IsolationForest(
                contamination=contamination,
                random_state=random_state,
                n_estimators=100,
            )
            model.fit(clean_train[feature_cols].values)

            for _, row in eval_rows.iterrows():
                row_features = row[feature_cols]
                if row_features.isna().any():
                    is_anom = None
                else:
                    pred = model.predict([row_features.values])[0]
                    is_anom = bool(pred == -1)

                out_records.append(
                    {
                        "coin_id": coin_id,
                        "last_updated": row["last_updated"],
                        "zscore_return": row["zscore_return_calc"],
                        "zscore_volume": row["volume_zscore"],
                        "is_anomaly": is_anom,
                        "model_name": model_name,
                        "scored_at": now_utc,
                    }
                )

    if not out_records:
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

    out_df = pd.DataFrame(out_records)
    out_df = out_df.sort_values(["coin_id", "last_updated"]).reset_index(drop=True)
    return out_df
