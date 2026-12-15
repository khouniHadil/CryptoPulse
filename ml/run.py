"""ml/run.py
─────────────────────────────────────────────────────────────────────────────
Point d'entrée principal pour l'exécution des modèles de détection d'anomalies :
  - Calcule zscore_v2 et iforest_v2 sur gold.fact_prices
  - Insertion idempotente dans ml.anomaly_scores sur clé (coin_id, last_updated, model_name)
  - Pas de DELETE de masse ; paramètres liés
  - Cibles local (DuckDB fichier) et prod (MotherDuck)
  - Mode --dry-run (lecture seule) : calcul et affichage sans écriture
  - Sûreté prod : confirmation interactive obligatoire en écriture, --yes réservé aux workflows
  - Token MotherDuck assaini, JAMAIS affiché (même partiellement)
  - Affiche le taux d'alertes par jour et par coin en distinguant 'non scoré' (NULL) de 0 %
  - Option --full-days-only pour focaliser le rapport sur les jours complets (excluant le jour en cours)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

import duckdb  # noqa: E402
import pandas as pd  # noqa: E402

from ml.anomaly_iforest import compute_iforest_anomalies  # noqa: E402
from ml.anomaly_zscore import compute_zscore_anomalies  # noqa: E402
from scripts.dbt_run import load_env  # noqa: E402


def get_connection(
    target: str, yes: bool = False, dry_run: bool = False
) -> duckdb.DuckDBPyConnection:
    """Établit la connexion DuckDB pour la cible demandée (local ou prod)."""
    env_file = repo_root / ".env"
    load_env(env_file)

    if target == "local":
        db_path = os.getenv("DUCKDB_PATH", "data/duckdb/dev.duckdb").strip()
        abs_path = repo_root / db_path if not Path(db_path).is_absolute() else Path(db_path)
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        return duckdb.connect(str(abs_path))

    if target == "prod":
        token = os.getenv("MOTHERDUCK_TOKEN")
        if not token:
            print("❌ Erreur : MOTHERDUCK_TOKEN absent des variables d'environnement.")
            sys.exit(1)

        token = token.strip().strip("'\"").strip()
        if not token:
            print("❌ Erreur : MOTHERDUCK_TOKEN vide après nettoyage.")
            sys.exit(1)

        if not dry_run and not yes:
            print("=" * 70)
            print("⚠️  ATTENTION : ÉCRITURE DANS MOTHERDUCK PROD (md:cryptopulse) ⚠️")
            print("=" * 70)
            try:
                confirm = input("Confirmer l'exécution en PROD ? (tapez 'yes' pour continuer) : ")
            except EOFError:
                print(
                    "❌ Erreur : confirmation interactive impossible sans terminal (utilisez --yes en CI)."
                )
                sys.exit(1)

            if confirm.strip().lower() != "yes":
                print("Annulation par l'utilisateur.")
                sys.exit(0)

        con = duckdb.connect("md:cryptopulse", config={"motherduck_token": token})
        return con

    print(f"❌ Cible inconnue : {target}. Utilisez 'local' ou 'prod'.")
    sys.exit(1)


def run_pipeline(
    target: str = "local",
    dry_run: bool = False,
    yes: bool = False,
    train_days: int = 7,
    min_train_obs: int = 70,
    full_days_only: bool = False,
) -> None:
    """Orchestre le calcul des scores ML et l'écriture idempotente."""
    mode_str = "MODE LECTURE SEULE (DRY-RUN)" if dry_run else "MODE ÉCRITURE"
    print(
        f"\n================ EXÉCUTION ML ANOMALY DETECTION ({target.upper()} - {mode_str}) ================"
    )

    con = get_connection(target=target, yes=yes, dry_run=dry_run)

    # 1. Lecture de fact_prices
    query = """
        SELECT
            coin_id,
            last_updated,
            current_price,
            total_volume,
            high_24h,
            low_24h,
            return_pct
        FROM gold.fact_prices
        ORDER BY coin_id, last_updated
    """
    try:
        fact_df = con.execute(query).df()
    finally:
        con.close()

    if fact_df.empty:
        print("⚠️  Aucune donnée dans gold.fact_prices.")
        return

    print(f"Données chargées depuis gold.fact_prices : {len(fact_df):,} lignes")

    # 2. Modèle 1 : Z-score glissant robuste (zscore_v2)
    print(
        "\n[1/2] Calcul du modèle zscore_v2 (Médiane/MAD, plancher 0.20%, log-ratio volume, seuil 4.0)..."
    )
    zscore_df = compute_zscore_anomalies(
        fact_df,
        window="24h",
        min_obs=20,
        threshold=4.0,
        model_name="zscore_v2",
        ret_floor=0.20,
        vol_floor=0.10,
    )

    # 3. Modèle 2 : Isolation Forest (iforest_v2)
    print(
        f"[2/2] Calcul du modèle iforest_v2 (réentraînement 1x/j sur {train_days}j précédents, features locales stationnaires)..."
    )
    iforest_df = compute_iforest_anomalies(
        fact_df,
        contamination=0.015,
        random_state=42,
        min_train_obs=min_train_obs,
        train_days=train_days,
        model_name="iforest_v2",
    )

    all_scores = pd.concat([zscore_df, iforest_df], ignore_index=True)
    print(f"Total scores calculés : {len(all_scores):,} lignes")

    # 4. Insertion idempotente dans ml.anomaly_scores (reconnexion avec bail frais)
    con = get_connection(target=target, yes=True, dry_run=dry_run)

    try:
        source_view = "staged_scores"
        con.register(source_view, all_scores)

        if not dry_run:
            cnt_before = con.execute("SELECT COUNT(*) FROM ml.anomaly_scores").fetchone()[0]

            con.execute("""
                INSERT INTO ml.anomaly_scores (
                    coin_id, last_updated, zscore_return, zscore_volume, is_anomaly, model_name, scored_at
                )
                SELECT
                    s.coin_id,
                    s.last_updated,
                    s.zscore_return,
                    s.zscore_volume,
                    s.is_anomaly,
                    s.model_name,
                    s.scored_at
                FROM staged_scores s
                WHERE NOT EXISTS (
                    SELECT 1 FROM ml.anomaly_scores t
                    WHERE t.coin_id = s.coin_id
                      AND t.last_updated = s.last_updated
                      AND t.model_name = s.model_name
                )
            """)

            cnt_after = con.execute("SELECT COUNT(*) FROM ml.anomaly_scores").fetchone()[0]
            inserted = cnt_after - cnt_before

            print("\n--- Bilan d'insertion idempotente ---")
            print(f"Lignes dans ml.anomaly_scores avant : {cnt_before:,}")
            print(f"Lignes nouvellement insérées       : {inserted:,}")
            print(f"Total lignes dans la table          : {cnt_after:,}")
            stats_table = "ml.anomaly_scores"
        else:
            print("\n[DRY-RUN] Aucune écriture effectuée. Analyse des scores calculés en mémoire.")
            stats_table = source_view

        # 5. Déterminer les jours complets (exclure le jour en cours)
        # Jours avec >= 90 relevés par coin en moyenne et < jour max en cours
        days_query = f"""
            SELECT
                date_trunc('day', last_updated)::DATE AS date_day,
                COUNT(*) AS total_obs,
                COUNT(DISTINCT coin_id) AS n_coins,
                MAX(date_trunc('day', last_updated)::DATE) OVER () AS max_day
            FROM {stats_table}
            GROUP BY 1
            ORDER BY 1
        """
        days_df = con.execute(days_query).df()
        max_day = days_df["max_day"].max() if not days_df.empty else None

        # Jours complets : date_day < max_day et total_obs / n_coins >= 80
        complete_days = set(
            days_df.loc[
                (days_df["date_day"] < max_day)
                & ((days_df["total_obs"] / days_df["n_coins"]) >= 80),
                "date_day",
            ]
        )

        filter_clause = ""
        if full_days_only:
            if complete_days:
                days_list = ", ".join(f"'{d}'" for d in complete_days)
                filter_clause = f"WHERE date_trunc('day', last_updated)::DATE IN ({days_list})"
            else:
                filter_clause = "WHERE 1 = 0"

        # 6. Affichage du bilan journalier global
        print("\n--- Synthèse journalière par modèle ---")
        daily_query = f"""
            SELECT
                model_name,
                date_trunc('day', last_updated)::DATE AS date_day,
                COUNT(*) AS total_obs,
                COUNT(CASE WHEN is_anomaly IS NOT NULL THEN 1 END) AS n_scored,
                COUNT(CASE WHEN is_anomaly = TRUE THEN 1 END) AS n_anomalies,
                CASE
                    WHEN COUNT(CASE WHEN is_anomaly IS NOT NULL THEN 1 END) = 0 THEN 'non scoré'
                    ELSE ROUND(
                        COUNT(CASE WHEN is_anomaly = TRUE THEN 1 END) * 100.0 /
                        COUNT(CASE WHEN is_anomaly IS NOT NULL THEN 1 END),
                        2
                    )::VARCHAR || '%'
                END AS alert_rate,
                CASE
                    WHEN date_trunc('day', last_updated)::DATE < '{max_day}' AND COUNT(*) / COUNT(DISTINCT coin_id) >= 80 THEN 'COMPLET'
                    ELSE 'PARTIEL / EN COURS'
                END AS status
            FROM {stats_table}
            {filter_clause}
            GROUP BY 1, 2
            ORDER BY model_name, date_day DESC
        """
        daily_df = con.execute(daily_query).df()
        print(daily_df.to_string(index=False))

        # 7. Affichage détaillé par jour et par coin
        print("\n--- Taux d'alertes par jour et par coin (Jours complets) ---")
        stats_query = f"""
            SELECT
                model_name,
                date_trunc('day', last_updated)::DATE AS date_day,
                coin_id,
                COUNT(*) AS total_obs,
                COUNT(CASE WHEN is_anomaly IS NOT NULL THEN 1 END) AS n_scored,
                COUNT(CASE WHEN is_anomaly = TRUE THEN 1 END) AS n_anomalies,
                CASE
                    WHEN COUNT(CASE WHEN is_anomaly IS NOT NULL THEN 1 END) = 0 THEN 'non scoré'
                    ELSE ROUND(
                        COUNT(CASE WHEN is_anomaly = TRUE THEN 1 END) * 100.0 /
                        COUNT(CASE WHEN is_anomaly IS NOT NULL THEN 1 END),
                        2
                    )::VARCHAR || '%'
                END AS alert_rate
            FROM {stats_table}
            WHERE date_trunc('day', last_updated)::DATE IN ({", ".join(f"'{d}'" for d in sorted(complete_days)) if complete_days else "NULL"})
            GROUP BY 1, 2, 3
            ORDER BY model_name, date_day DESC, coin_id
        """
        if complete_days:
            stats_df = con.execute(stats_query).df()
            print(stats_df.to_string(index=False))
        else:
            print("(Aucun jour complet détecté)")

        con.unregister(source_view)

    finally:
        con.close()


def main():
    parser = argparse.ArgumentParser(description="CryptoPulse ML Anomaly Detection Runner (v2)")
    parser.add_argument(
        "--target",
        choices=["local", "prod"],
        default="local",
        help="Cible de la base de données : 'local' (fichier dev.duckdb) ou 'prod' (MotherDuck).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Mode lecture seule : calcule et affiche les taux d'alertes sans insérer en base.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirme automatiquement l'exécution en prod (réservé aux workflows CI/CD).",
    )
    parser.add_argument(
        "--train-days",
        type=int,
        default=7,
        help="Nombre de jours précédents pour l'entraînement d'Isolation Forest (défaut: 7).",
    )
    parser.add_argument(
        "--min-train-obs",
        type=int,
        default=70,
        help="Nombre minimal d'observations d'entraînement requis pour Isolation Forest (défaut: 70).",
    )
    parser.add_argument(
        "--full-days-only",
        action="store_true",
        help="Focaliser le rapport sur les jours complets (exclure le jour en cours).",
    )

    args = parser.parse_args()
    run_pipeline(
        target=args.target,
        dry_run=args.dry_run,
        yes=args.yes,
        train_days=args.train_days,
        min_train_obs=args.min_train_obs,
        full_days_only=args.full_days_only,
    )


if __name__ == "__main__":
    main()
