"""
ingestion/load.py
=================
Écriture des données brutes dans DuckDB (schéma bronze).

Stratégie d'idempotence :
    INSERT INTO ... ON CONFLICT DO NOTHING

DuckDB ne supporte pas nativement RETURNING pour compter les lignes insérées
lors d'un ON CONFLICT DO NOTHING. On mesure donc le delta :
    rows_before = COUNT(*) avant l'INSERT
    rows_after  = COUNT(*) après l'INSERT
    inserted    = rows_after - rows_before

C'est thread-safe car chaque appel ouvre ou reçoit la même connexion DuckDB
(fichier local = accès mono-process ; MotherDuck = transaction ACID).

Écriture Parquet locale (dev) :
    Activée si PARQUET_ENABLED=true dans l'environnement.
    En production (GitHub Actions), le disque est éphémère : les fichiers Parquet
    seraient perdus à chaque run. MotherDuck est persistant et accessible par dbt
    en CI — c'est donc la seule cible pertinente en production.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from ingestion.settings import BRONZE_DIR, DUCKDB_PATH

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Connection & schema
# ---------------------------------------------------------------------------


def get_connection(path: str | None = None) -> duckdb.DuckDBPyConnection:
    """
    Ouvre une connexion DuckDB.

    path :
        - None ou chemin de fichier local → fichier local (dev)
        - "md:cryptopulse" ou autre préfixe "md:" → MotherDuck (prod)

    Si le préfixe est "md:" et que MOTHERDUCK_TOKEN n'est pas défini,
    une ValueError est levée avec un message explicite.
    """
    target = path or str(DUCKDB_PATH)

    if target.startswith("md:"):
        token = os.getenv("MOTHERDUCK_TOKEN")
        if not token:
            raise ValueError(
                "La cible DuckDB est MotherDuck (md:...) mais MOTHERDUCK_TOKEN "
                "n'est pas défini. Ajoutez-le dans votre .env ou dans les secrets "
                "GitHub Actions."
            )
        logger.info(json.dumps({"event": "db_connect", "target": target, "backend": "motherduck"}))
    else:
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        logger.info(json.dumps({"event": "db_connect", "target": target, "backend": "local"}))

    con = duckdb.connect(target)
    return con


def init_schema(con: duckdb.DuckDBPyConnection) -> None:
    """
    Crée le schéma bronze et les deux tables si elles n'existent pas encore.

    raw_markets :
        PK composite (coin_id, last_updated) → garantit qu'un même relevé
        CoinGecko n'est jamais inséré deux fois, même si on relance le pipeline.

    raw_fear_greed :
        PK fg_timestamp (Unix int) → un seul enregistrement par jour calendaire
        fourni par Alternative.me.
    """
    con.execute("CREATE SCHEMA IF NOT EXISTS bronze")

    con.execute("""
        CREATE TABLE IF NOT EXISTS bronze.raw_markets (
            coin_id      VARCHAR      NOT NULL,
            last_updated TIMESTAMPTZ  NOT NULL,
            raw_data     JSON         NOT NULL,
            ingested_at  TIMESTAMPTZ  NOT NULL,
            source_url   VARCHAR      NOT NULL,
            PRIMARY KEY (coin_id, last_updated)
        )
    """)

    con.execute("""
        CREATE TABLE IF NOT EXISTS bronze.raw_fear_greed (
            fg_timestamp BIGINT       NOT NULL,
            raw_data     JSON         NOT NULL,
            ingested_at  TIMESTAMPTZ  NOT NULL,
            source_url   VARCHAR      NOT NULL,
            PRIMARY KEY (fg_timestamp)
        )
    """)

    logger.info(json.dumps({"event": "schema_ready", "schema": "bronze"}))


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------


def write_markets(
    con: duckdb.DuckDBPyConnection,
    records: list[dict],
    ingested_at: datetime,
    source_url: str,
) -> int:
    """
    Insère les enregistrements CoinGecko dans bronze.raw_markets.

    - Les enregistrements sans last_updated sont rejetés et loggés (warning),
      sans faire échouer le lot.
    - Idempotence : ON CONFLICT DO NOTHING sur (coin_id, last_updated).
    - Retourne le nombre de lignes réellement insérées via RETURNING coin_id :
      seules les lignes effectivement insérées apparaissent dans le résultat,
      ce qui donne un compte exact aussi bien en local que sur MotherDuck.

    Args:
        con         : connexion DuckDB active
        records     : liste brute retournée par fetch_markets()
        ingested_at : timestamp UTC du début d'ingestion
        source_url  : URL appelée (pour traçabilité)

    Returns:
        Nombre de lignes nouvellement insérées.
    """
    valid: list[tuple[str, str, str, str, str]] = []

    for rec in records:
        coin_id = rec.get("id")
        last_updated = rec.get("last_updated")

        if not last_updated:
            logger.warning(json.dumps({"event": "skip_null_last_updated", "coin_id": coin_id}))
            continue

        valid.append(
            (
                coin_id,
                last_updated,  # ISO-8601 → DuckDB parse en TIMESTAMPTZ
                json.dumps(rec),  # paramètre lié, jamais concaténé dans le SQL
                ingested_at.isoformat(),
                source_url,
            )
        )

    if not valid:
        logger.warning(json.dumps({"event": "write_markets_empty", "reason": "no valid records"}))
        return 0

    # Un seul INSERT avec toutes les lignes et RETURNING pour compter exactement
    # les lignes insérées (celles skippées par ON CONFLICT n'apparaissent pas).
    placeholders = ", ".join(["(?, ?, ?, ?, ?)" for _ in valid])
    flat_params = [v for row in valid for v in row]
    result = con.execute(
        f"""
        INSERT INTO bronze.raw_markets (coin_id, last_updated, raw_data, ingested_at, source_url)
        VALUES {placeholders}
        ON CONFLICT DO NOTHING
        RETURNING coin_id
        """,
        flat_params,
    ).fetchall()
    inserted = len(result)

    logger.info(
        json.dumps(
            {
                "event": "write_markets_done",
                "attempted": len(valid),
                "inserted": inserted,
                "skipped": len(valid) - inserted,
            }
        )
    )
    return inserted


def write_fear_greed(
    con: duckdb.DuckDBPyConnection,
    records: list[dict],
    ingested_at: datetime,
    source_url: str,
) -> int:
    """
    Insère les enregistrements Fear & Greed dans bronze.raw_fear_greed.

    - Accepte une liste (limit=7 retourne jusqu'à 7 jours).
    - Idempotence : ON CONFLICT DO NOTHING sur fg_timestamp.
    - Retourne le nombre de lignes réellement insérées via RETURNING fg_timestamp :
      seules les lignes effectivement insérées apparaissent dans le résultat,
      ce qui donne un compte exact aussi bien en local que sur MotherDuck.

    Args:
        con         : connexion DuckDB active
        records     : liste brute retournée par fetch_fear_greed()
        ingested_at : timestamp UTC du début d'ingestion
        source_url  : URL appelée

    Returns:
        Nombre de lignes nouvellement insérées.
    """
    valid: list[tuple[int, str, str, str]] = []

    for rec in records:
        ts_raw = rec.get("timestamp")
        if ts_raw is None:
            logger.warning(json.dumps({"event": "skip_null_fg_timestamp", "record": str(rec)}))
            continue
        try:
            fg_timestamp = int(ts_raw)
        except (ValueError, TypeError):
            logger.warning(json.dumps({"event": "skip_invalid_fg_timestamp", "value": str(ts_raw)}))
            continue

        valid.append(
            (
                fg_timestamp,
                json.dumps(rec),  # paramètre lié, jamais concaténé dans le SQL
                ingested_at.isoformat(),
                source_url,
            )
        )

    if not valid:
        logger.warning(json.dumps({"event": "write_fg_empty", "reason": "no valid records"}))
        return 0

    # Un seul INSERT avec toutes les lignes et RETURNING pour compter exactement
    # les lignes insérées (celles skippées par ON CONFLICT n'apparaissent pas).
    placeholders = ", ".join(["(?, ?, ?, ?)" for _ in valid])
    flat_params = [v for row in valid for v in row]
    result = con.execute(
        f"""
        INSERT INTO bronze.raw_fear_greed (fg_timestamp, raw_data, ingested_at, source_url)
        VALUES {placeholders}
        ON CONFLICT DO NOTHING
        RETURNING fg_timestamp
        """,
        flat_params,
    ).fetchall()
    inserted = len(result)

    logger.info(
        json.dumps(
            {
                "event": "write_fear_greed_done",
                "attempted": len(valid),
                "inserted": inserted,
                "skipped": len(valid) - inserted,
            }
        )
    )
    return inserted


# ---------------------------------------------------------------------------
# Parquet (dev uniquement)
# ---------------------------------------------------------------------------


def write_parquet(records: list[dict], filename: str) -> None:
    """
    Écrit les enregistrements en Parquet local sous data/bronze/<filename>.parquet.

    Activée uniquement si PARQUET_ENABLED=true (variable d'environnement).
    En production (GitHub Actions), le disque est éphémère : ne pas utiliser.

    Args:
        records  : liste de dicts à sérialiser
        filename : nom de fichier sans extension
    """
    if os.getenv("PARQUET_ENABLED", "false").lower() != "true":
        return

    BRONZE_DIR.mkdir(parents=True, exist_ok=True)
    dest = BRONZE_DIR / f"{filename}.parquet"

    # Convertit la liste de dicts en table Arrow (types mixtes gérés par pyarrow)
    table = pa.Table.from_pylist(records)
    pq.write_table(table, dest)
    logger.info(json.dumps({"event": "parquet_written", "path": str(dest), "rows": len(records)}))
