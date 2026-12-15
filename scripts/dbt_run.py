#!/usr/bin/env python3
"""
scripts/dbt_run.py
──────────────────────────────────────────────────────────────────────────────
Wrapper dbt portable (Windows / macOS / Linux) :
  - Charge .env (sans écraser les variables d'environnement parentes)
  - Nettoie et strip le token MOTHERDUCK_TOKEN (supprime quotes et espaces)
  - Masque le MOTHERDUCK_TOKEN dans les logs
  - Demande confirmation interactive avant toute action modificatrice sur prod
  - Injecte --vars '{"bronze_schema": "test_seeds"}' pour la cible local
  - Configure LOCAL_DUCKDB_PATH vers le chemin absolu data/duckdb/dev.duckdb
  - Appelle dbt via dbtRunner (dbt.cli.main) depuis le dossier dbt_project/

Usage (depuis la racine du dépôt) :
  python scripts/dbt_run.py seed --target local
  python scripts/dbt_run.py build --target local
  python scripts/dbt_run.py ls --target prod
  python scripts/dbt_run.py build --target prod

Le Makefile n'est qu'un alias vers ces commandes (compatible Windows).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


# ── Chargement et nettoyage .env ──────────────────────────────────────────────
def load_env(path: Path) -> None:
    """Parse .env et injecte dans os.environ (strip quotes, espacements et CRLF)."""
    if not path.exists():
        return
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, val = line.partition("=")
            if not sep:
                continue
            k = key.strip()
            v = val.strip().strip("\"'").strip()
            os.environ.setdefault(k, v)

    # Nettoyage explicite des tokens sensibles
    if "MOTHERDUCK_TOKEN" in os.environ:
        os.environ["MOTHERDUCK_TOKEN"] = os.environ["MOTHERDUCK_TOKEN"].strip().strip("\"'").strip()


# ── Détection de la cible ──────────────────────────────────────────────────────
def get_target(args: list[str]) -> str:
    for i, a in enumerate(args):
        if a == "--target" and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--target="):
            return a.split("=", 1)[1]
    return "local"


# ── Masquage du token dans les logs ───────────────────────────────────────────
def masked_token(token: str) -> str:
    if len(token) > 8:
        return token[:4] + "****" + token[-4:]
    return "****"


# ── Point d'entrée ─────────────────────────────────────────────────────────────
def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    load_env(repo_root / ".env")

    cli_args: list[str] = list(sys.argv[1:])

    if not cli_args:
        print("Usage: python scripts/dbt_run.py <dbt command> [dbt options]")
        sys.exit(1)

    target = get_target(cli_args)

    # ── Configuration chemin local DuckDB ─────────────────────────────────────
    if target == "local":
        db_path = repo_root / "data" / "duckdb" / "dev.duckdb"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        os.environ["LOCAL_DUCKDB_PATH"] = str(db_path)

        # Injection --vars pour cible local (résolution vers test_seeds)
        has_vars = any(a == "--vars" or a.startswith("--vars=") for a in cli_args)
        if not has_vars:
            cli_args = cli_args + ["--vars", '{"bronze_schema": "test_seeds"}']

    # ── Confirmation prod ─────────────────────────────────────────────────────
    if target == "prod":
        token = os.environ.get("MOTHERDUCK_TOKEN", "")
        print(f"\n[PROD] MotherDuck token détecté : {masked_token(token)}")
        is_mutating = any(cmd in cli_args for cmd in ("build", "run", "seed", "snapshot"))
        if is_mutating:
            if "--yes" in cli_args or "-y" in cli_args:
                cli_args = [a for a in cli_args if a not in ("--yes", "-y")]
            elif sys.stdin.isatty():
                print("[PROD] Action modificatrice demandée sur MotherDuck.")
                print("[PROD] Appuie sur Entree pour continuer, Ctrl-C pour annuler.\n")
                try:
                    input()
                except KeyboardInterrupt:
                    print("\nAnnulé.")
                    sys.exit(0)
            else:
                print("[PROD] Exécution non-interactive détectée sur la cible prod.")

    # ── --profiles-dir (résolu depuis dbt_project/) ───────────────────────────
    has_profiles = any(a == "--profiles-dir" or a.startswith("--profiles-dir=") for a in cli_args)
    if not has_profiles:
        cli_args = cli_args + ["--profiles-dir", "."]

    # ── Exécution dbt ─────────────────────────────────────────────────────────
    from dbt.cli.main import dbtRunner  # noqa: PLC0415

    dbt_dir = repo_root / "dbt_project"
    os.chdir(dbt_dir)

    runner = dbtRunner()
    result = runner.invoke(cli_args)

    sys.exit(0 if result.success else 1)


if __name__ == "__main__":
    main()
