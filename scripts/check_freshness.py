"""scripts/check_freshness.py
─────────────────────────────────────────────────────────────────────────────
Inspection en lecture seule de la fraîcheur et de la régularité d'ingestion :
  - Affiche l'âge du dernier relevé (ingested_at) dans bronze.raw_markets
  - Affiche le nombre de relevés et de runs par heure sur 24 heures

Usage :
    python scripts/check_freshness.py [--target prod|local] [--hours 24]
"""

from __future__ import annotations

import argparse
import datetime
import os
import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

import duckdb  # noqa: E402

from scripts.dbt_run import load_env  # noqa: E402


def get_connection(target: str) -> tuple[duckdb.DuckDBPyConnection, str]:
    """Retourne une connexion DuckDB en lecture seule et le schéma bronze cible."""
    load_env(repo_root / ".env")

    if target == "prod":
        token = os.environ.get("MOTHERDUCK_TOKEN", "").strip().strip("\"'")
        if not token:
            print("ERREUR : Variable MOTHERDUCK_TOKEN manquante dans .env")
            sys.exit(1)
        con = duckdb.connect("md:cryptopulse", config={"motherduck_token": token})
        return con, "bronze"

    # target == local
    db_path = repo_root / "data" / "duckdb" / "dev.duckdb"
    if not db_path.exists():
        print(f"ERREUR : Fichier DuckDB local introuvable : {db_path}")
        sys.exit(1)
    con = duckdb.connect(str(db_path), read_only=True)
    # En local, les données peuvent résider dans bronze ou test_seeds
    schemas = [
        r[0] for r in con.execute("SELECT schema_name FROM information_schema.schemata").fetchall()
    ]
    schema = "bronze" if "bronze" in schemas else "test_seeds"
    return con, schema


def format_timedelta(td: datetime.timedelta) -> str:
    """Formate un timedelta en représentation lisible (jours, heures, minutes)."""
    total_seconds = int(td.total_seconds())
    if total_seconds < 0:
        return "dans le futur (horloge décalée)"
    days, remainder = divmod(total_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, _ = divmod(remainder, 60)

    parts: list[str] = []
    if days > 0:
        parts.append(f"{days} j")
    if hours > 0 or days > 0:
        parts.append(f"{hours} h")
    parts.append(f"{minutes} min")
    return " ".join(parts)


def check_freshness(target: str = "prod", hours: int = 24) -> None:
    """Exécute l'analyse de fraîcheur et affiche le rapport."""
    con, schema = get_connection(target)
    try:
        table_name = f"{schema}.raw_markets"
        print(f"\n================ SURVEILLANCE FRAÎCHEUR ({target.upper()}) ================")
        print(f"Table cible : {table_name}")

        # 1. Vérification de l'existence de la table et métriques globales
        row = con.execute(f"""
            SELECT
                COUNT(*) AS total_rows,
                MIN(ingested_at) AS first_ingested_at,
                MAX(ingested_at) AS last_ingested_at
            FROM {table_name}
        """).fetchone()

        if not row or row[0] == 0:
            print(f"⚠️  Aucune donnée dans {table_name}.")
            return

        total_rows, first_ingested, last_ingested = row
        print(f"Total relevés en base : {total_rows:,} lignes")
        print(f"Premier relevé        : {first_ingested}")
        print(f"Dernier relevé        : {last_ingested}")

        # Calcul de l'âge du dernier relevé
        now_utc = datetime.datetime.now(datetime.UTC)
        if last_ingested.tzinfo is None:
            last_ingested_utc = last_ingested.replace(tzinfo=datetime.UTC)
        else:
            last_ingested_utc = last_ingested

        age = now_utc - last_ingested_utc
        age_str = format_timedelta(age)

        # Indicateur de santé
        minutes_old = age.total_seconds() / 60.0
        if minutes_old <= 20:
            status_flag = "🟢 OPTIMAL (≤ 20 min)"
        elif minutes_old <= 45:
            status_flag = "🟡 ATTENTION (20-45 min)"
        elif minutes_old <= 90:
            status_flag = "🟠 ALERTE WARN (45-90 min)"
        else:
            status_flag = "🔴 CRITIQUE STALE (> 90 min)"

        print(f"Âge du dernier relevé : {age_str}  [{status_flag}]")

        # 2. Relevés par heure sur les dernières 24h
        print(f"\n--- Répartition horaire sur les dernières {hours} heures glissantes (UTC) ---")
        hourly_query = f"""
            SELECT
                date_trunc('hour', ingested_at) AS hour_utc,
                COUNT(DISTINCT ingested_at) AS n_runs,
                COUNT(*) AS n_records,
                COUNT(DISTINCT coin_id) AS n_coins
            FROM {table_name}
            WHERE ingested_at >= (CURRENT_TIMESTAMP - INTERVAL '{hours}' HOUR)
            GROUP BY 1
            ORDER BY 1 DESC
        """
        hourly_df = con.execute(hourly_query).df()

        if len(hourly_df) == 0:
            print(f"⚠️  Aucun relevé enregistré au cours des dernières {hours} heures réelles.")
            print(
                f"Affichage de la dernière tranche de {hours}h disponible autour de MAX(ingested_at) :"
            )
            fallback_query = f"""
                SELECT
                    date_trunc('hour', ingested_at) AS hour_utc,
                    COUNT(DISTINCT ingested_at) AS n_runs,
                    COUNT(*) AS n_records,
                    COUNT(DISTINCT coin_id) AS n_coins
                FROM {table_name}
                WHERE ingested_at >= (
                    SELECT MAX(ingested_at) - INTERVAL '{hours}' HOUR FROM {table_name}
                )
                GROUP BY 1
                ORDER BY 1 DESC
            """
            hourly_df = con.execute(fallback_query).df()

        if len(hourly_df) > 0:
            # Ajout d'une colonne d'appréciation de la cadence (attendu = ~4 runs/h pour 15 min)
            def evaluate_cadence(runs: int) -> str:
                if runs >= 4:
                    return "✅ 4/4 runs (nominal)"
                elif runs == 3:
                    return "🟡 3/4 runs (1 retard)"
                elif runs in (1, 2):
                    return f"🟠 {runs}/4 runs (sous-cadence)"
                return "🔴 0 run"

            hourly_df["cadence"] = hourly_df["n_runs"].apply(evaluate_cadence)
            print(hourly_df.to_string(index=False))
        else:
            print("Aucune donnée disponible.")

    finally:
        con.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Vérifie la fraîcheur et la régularité d'ingestion."
    )
    parser.add_argument(
        "--target",
        choices=["prod", "local"],
        default="prod",
        help="Cible (prod ou local, défaut: prod)",
    )
    parser.add_argument(
        "--hours", type=int, default=24, help="Nombre d'heures à inspecter (défaut: 24)"
    )
    args = parser.parse_args()

    check_freshness(target=args.target, hours=args.hours)


if __name__ == "__main__":
    main()
