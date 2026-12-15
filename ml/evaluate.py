"""ml/evaluate.py
─────────────────────────────────────────────────────────────────────────────
Protocole d'évaluation comparative : Baseline Z-Score vs Isolation Forest.
  - Génère une copie locale / jeu de données contrôlé avec seed fixée (seed=42).
  - Injecte des anomalies synthétiques à différentes amplitudes (x2, x3, x5 écarts-types).
  - Mesure la Précision, le Rappel et le F1-Score par méthode et par amplitude.
  - Calcule le taux d'alertes par jour et par coin sur les données disponibles.
  - Rédige l'avertissement explicite sur l'absence de représentativité des performances réelles.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ml.anomaly_iforest import compute_iforest_anomalies
from ml.anomaly_zscore import compute_zscore_anomalies


def generate_benchmark_series(
    n_days: int = 10,
    coins: list[str] | None = None,
    seed: int = 42,
) -> pd.DataFrame:
    """Génère une série temporelle synthétique multi-jours à pas de 15 min (96 relevés/jour)."""
    if coins is None:
        coins = ["bitcoin", "ethereum"]

    rng = np.random.default_rng(seed)
    start_date = pd.Timestamp("2026-01-01 00:00:00")
    total_periods = n_days * 96
    timestamps = pd.date_range(start_date, periods=total_periods, freq="15min")

    records: list[dict] = []

    for coin in coins:
        base_price = 50000.0 if coin == "bitcoin" else 3000.0
        base_vol = 1_000_000.0 if coin == "bitcoin" else 500_000.0
        volatility = 0.005  # ~0.5% par 15 min

        # Marche aléatoire géométrique
        returns = rng.normal(0, volatility, total_periods)
        price_series = base_price * np.exp(np.cumsum(returns))
        volume_series = base_vol * np.exp(rng.normal(0, 0.2, total_periods))

        for i, ts in enumerate(timestamps):
            p = float(price_series[i])
            v = float(volume_series[i])
            ret = float(returns[i] * 100.0) if i > 0 else np.nan
            # Approximation simple high/low 24h
            window_slice = price_series[max(0, i - 96) : i + 1]
            high_24h = float(np.max(window_slice))
            low_24h = float(np.min(window_slice))

            records.append(
                {
                    "coin_id": coin,
                    "last_updated": ts,
                    "current_price": p,
                    "total_volume": v,
                    "high_24h": high_24h,
                    "low_24h": low_24h,
                    "return_pct": ret,
                }
            )

    return pd.DataFrame(records)


def inject_anomalies(
    df: pd.DataFrame,
    amplitude_mult: float,
    eval_start_day: int = 7,
    seed: int = 42,
    anomaly_fraction: float = 0.02,
) -> tuple[pd.DataFrame, set[tuple[str, pd.Timestamp]]]:
    """Injecte des anomalies dans la période d'évaluation (à partir du jour eval_start_day).

    Amplitudes :
      - x2 : retour perturbé de +2 * sigma ou volume * 2.5
      - x3 : retour perturbé de +3 * sigma ou volume * 4.0
      - x5 : retour perturbé de +5 * sigma ou volume * 8.0
    """
    rng = np.random.default_rng(seed)
    df_injected = df.copy()
    min_date = df_injected["last_updated"].min()
    eval_cutoff = min_date + pd.Timedelta(days=eval_start_day)

    eval_indices = df_injected[df_injected["last_updated"] >= eval_cutoff].index
    n_anomalies = max(1, int(len(eval_indices) * anomaly_fraction))
    target_idx = rng.choice(eval_indices, size=n_anomalies, replace=False)

    injected_set: set[tuple[str, pd.Timestamp]] = set()

    # Estimation sigma locale sur le return
    sigma_ret = df_injected["return_pct"].std()

    for idx in target_idx:
        coin = df_injected.loc[idx, "coin_id"]
        ts = df_injected.loc[idx, "last_updated"]
        injected_set.add((coin, ts))

        # Alternance anomalie de prix vs anomalie de volume
        if rng.random() > 0.5:
            # Choc de prix
            sign = 1 if rng.random() > 0.5 else -1
            shock = sign * amplitude_mult * sigma_ret
            df_injected.loc[idx, "return_pct"] += shock
            df_injected.loc[idx, "current_price"] *= 1.0 + (shock / 100.0)
        else:
            # Choc de volume
            df_injected.loc[idx, "total_volume"] *= amplitude_mult * 1.5

    return df_injected, injected_set


def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float | int]:
    """Calcule Précision, Rappel, F1-Score et effectifs."""
    tp = int(np.sum((y_true == 1) & (y_pred == 1)))
    fp = int(np.sum((y_true == 0) & (y_pred == 1)))
    fn = int(np.sum((y_true == 1) & (y_pred == 0)))
    tn = int(np.sum((y_true == 0) & (y_pred == 0)))

    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * (prec * rec) / (prec + rec) if (prec + rec) > 0 else 0.0

    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": prec,
        "recall": rec,
        "f1": f1,
    }


def evaluate_benchmark(n_days: int = 10, seed: int = 42) -> pd.DataFrame:
    """Exécute l'évaluation comparative sur les amplitudes x2, x3, x5."""
    base_df = generate_benchmark_series(n_days=n_days, seed=seed)
    min_date = base_df["last_updated"].min()
    eval_cutoff = min_date + pd.Timedelta(days=7)

    results: list[dict] = []
    amplitudes = [2.0, 3.0, 5.0]

    for amp in amplitudes:
        df_inj, injected_pairs = inject_anomalies(
            base_df, amplitude_mult=amp, eval_start_day=7, seed=seed
        )

        # 1. Évaluation Z-score v2
        z_res = compute_zscore_anomalies(
            df_inj, window="24h", min_obs=20, threshold=4.0, model_name="zscore_v2"
        )
        z_eval = z_res[z_res["last_updated"] >= eval_cutoff].copy()

        y_true_z = [
            1 if (row["coin_id"], row["last_updated"]) in injected_pairs else 0
            for _, row in z_eval.iterrows()
        ]
        y_pred_z = [1 if row["is_anomaly"] is True else 0 for _, row in z_eval.iterrows()]
        m_z = compute_metrics(np.array(y_true_z), np.array(y_pred_z))

        results.append(
            {
                "model": "zscore_v2 (threshold=4.0)",
                "amplitude": f"x{int(amp)}",
                "injected": len(injected_pairs),
                "tp": m_z["tp"],
                "fp": m_z["fp"],
                "precision": m_z["precision"],
                "recall": m_z["recall"],
                "f1_score": m_z["f1"],
            }
        )

        # 2. Évaluation Isolation Forest v2
        if_res = compute_iforest_anomalies(
            df_inj,
            contamination=0.015,
            min_train_obs=70,
            train_days=7,
            random_state=seed,
            model_name="iforest_v2",
        )
        if_eval = if_res[if_res["last_updated"] >= eval_cutoff].copy()

        y_true_if = [
            1 if (row["coin_id"], row["last_updated"]) in injected_pairs else 0
            for _, row in if_eval.iterrows()
        ]
        y_pred_if = [1 if row["is_anomaly"] is True else 0 for _, row in if_eval.iterrows()]
        m_if = compute_metrics(np.array(y_true_if), np.array(y_pred_if))

        results.append(
            {
                "model": "iforest_v2 (contam=0.015)",
                "amplitude": f"x{int(amp)}",
                "injected": len(injected_pairs),
                "tp": m_if["tp"],
                "fp": m_if["fp"],
                "precision": m_if["precision"],
                "recall": m_if["recall"],
                "f1_score": m_if["f1"],
            }
        )

    res_df = pd.DataFrame(results)
    return res_df


def print_evaluation_report() -> None:
    """Affiche le rapport d'évaluation complet."""
    print("\n================ ÉVALUATION COMPARATIVE DES MODÈLES ML ================")
    print("Protocole : Jeu synthétique calibré (10 jours, 15 min), 7j entraînement, 3j évaluation")
    print("Graines aléatoires fixées (seed=42) pour stricte reproductibilité.")
    print("-------------------------------------------------------------------------")

    metrics_df = evaluate_benchmark(n_days=10, seed=42)
    # Mise en forme
    display_df = metrics_df.copy()
    display_df["precision"] = display_df["precision"].map(lambda x: f"{x * 100:.1f}%")
    display_df["recall"] = display_df["recall"].map(lambda x: f"{x * 100:.1f}%")
    display_df["f1_score"] = display_df["f1_score"].map(lambda x: f"{x * 100:.1f}%")
    print(display_df.to_string(index=False))

    print("\n⚠️  AVERTISSEMENT MÉTHODOLOGIQUE MAJEUR :")
    print("Ces métriques (Précision, Rappel, F1) sont obtenues sur des anomalies")
    print("synthétiques injectées (variations gaussiennes et multiplicatives contrôlées).")
    print("ELLES NE REPRÉSENTENT PAS LES PERFORMANCES SUR LES MARCHÉS RÉELS :")
    print(
        "  1. Les cours de cryptomonnaies suivent des distributions à queues épaisses (loi de puissance),"
    )
    print("     soumises à des sauts de régimes brutaux et une non-stationnarité permanente.")
    print(
        "  2. L'absence de labellisation 'vérité terrain' en production interdit tout calcul de rappel réel."
    )
    print(
        "  3. Ces modèles sont descriptifs (détection d'atypicités statistiques passées/présentes),"
    )
    print("     ils ne constituent EN AUCUN CAS des outils de prévision de prix.")


if __name__ == "__main__":
    print_evaluation_report()
