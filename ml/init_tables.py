#!/usr/bin/env python3
"""
ml/init_tables.py
──────────────────────────────────────────────────────────────────────────────
Cree (ou ignore si existante) la table ml.anomaly_scores de maniere idempotente.
A executer AVANT dbt en local, CI et prod.

Idempotence : CREATE TABLE IF NOT EXISTS garantit qu'un second appel ne fait rien.
Preuve anti-suppression dbt : mart_anomalies est une VIEW sur ml.anomaly_scores.
Un `dbt build` recrée uniquement la vue (DDL SELECT), pas la table source.
Les lignes inserees manuellement ou par le script Phase 5 survivent donc a tout build.

Usage :
  python ml/init_tables.py                     # local (DUCKDB_PATH ou dev.duckdb)
  python ml/init_tables.py --target prod       # MotherDuck (MOTHERDUCK_TOKEN requis)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def load_env(path: Path) -> None:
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
            os.environ.setdefault(key.strip(), val.strip().strip("\"'").strip())

    if "MOTHERDUCK_TOKEN" in os.environ:
        os.environ["MOTHERDUCK_TOKEN"] = os.environ["MOTHERDUCK_TOKEN"].strip().strip("\"'").strip()


def get_connection(target: str):
    """Retourne une connexion DuckDB selon la cible."""
    import duckdb  # noqa: PLC0415

    if target == "prod":
        token = os.environ.get("MOTHERDUCK_TOKEN", "").strip().strip("\"'")
        if not token:
            print("[ERROR] MOTHERDUCK_TOKEN manquant pour la cible prod.")
            sys.exit(1)
        return duckdb.connect("md:cryptopulse", config={"motherduck_token": token})

    # Local : DUCKDB_PATH ou chemin par defaut
    path_str = os.environ.get("DUCKDB_PATH", "")
    if path_str and not path_str.startswith("md:"):
        db_path = Path(path_str)
    else:
        db_path = Path(__file__).resolve().parent.parent / "data" / "duckdb" / "dev.duckdb"

    db_path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(db_path))


# ── DDL ────────────────────────────────────────────────────────────────────────
DDL_SCHEMA = "CREATE SCHEMA IF NOT EXISTS ml"

DDL_ANOMALY_SCORES = """
CREATE TABLE IF NOT EXISTS ml.anomaly_scores (
    coin_id       VARCHAR    NOT NULL,
    last_updated  TIMESTAMP  NOT NULL,
    zscore_return DOUBLE,
    zscore_volume DOUBLE,
    is_anomaly    BOOLEAN,
    model_name    VARCHAR,
    scored_at     TIMESTAMP
)
"""


def main(target: str = "local") -> None:
    repo_root = Path(__file__).resolve().parent.parent
    load_env(repo_root / ".env")

    con = get_connection(target)
    try:
        con.execute(DDL_SCHEMA)
        con.execute(DDL_ANOMALY_SCORES)
        count = con.execute("SELECT COUNT(*) FROM ml.anomaly_scores").fetchone()[0]
        print(f"[OK] ml.anomaly_scores prete ({count} lignes existantes) — cible: {target}")
    finally:
        con.close()


if __name__ == "__main__":
    tgt = (
        "prod"
        if "--target" in sys.argv and sys.argv[sys.argv.index("--target") + 1] == "prod"
        else "local"
    )
    main(target=tgt)
