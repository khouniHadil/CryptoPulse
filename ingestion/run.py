"""
ingestion/run.py
================
Point d'entrée Bronze : python -m ingestion.run

Comportement :
    - Traite chaque source indépendamment : si CoinGecko échoue, Fear & Greed
      est quand même chargé, et vice-versa.
    - Sort avec code 0 si les deux sources ont réussi, code 1 sinon.
    - Valide MOTHERDUCK_TOKEN si la cible est md:...
"""

from __future__ import annotations

import json
import logging
import logging.config
import sys
from datetime import UTC, datetime

from ingestion.extract import fetch_fear_greed, fetch_markets
from ingestion.load import (
    get_connection,
    init_schema,
    write_fear_greed,
    write_markets,
    write_parquet,
)
from ingestion.settings import COINGECKO_MARKETS_URL, FEAR_GREED_URL, LOG_LEVEL

# ---------------------------------------------------------------------------
# Logging structuré JSON
# ---------------------------------------------------------------------------


def _setup_logging() -> None:
    level = getattr(logging, LOG_LEVEL.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(message)s",  # on émet déjà du JSON dans chaque logger
        stream=sys.stdout,
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    """
    Orchestre l'ingestion Bronze.

    Returns:
        0 si toutes les sources ont réussi, 1 si au moins une a échoué.
    """
    _setup_logging()
    logger = logging.getLogger(__name__)

    ingested_at = datetime.now(tz=UTC)
    logger.info(json.dumps({"event": "run_start", "ingested_at": ingested_at.isoformat()}))

    # Ouvre la connexion une seule fois (partagée entre les deux sources)
    try:
        con = get_connection()
        init_schema(con)
    except Exception as exc:
        logger.error(json.dumps({"event": "db_init_failed", "error": str(exc)}))
        return 1

    errors: list[str] = []

    # ── CoinGecko ────────────────────────────────────────────────────────────
    try:
        markets = fetch_markets()
        n_markets = write_markets(con, markets, ingested_at, COINGECKO_MARKETS_URL)
        write_parquet(markets, "raw_markets")
        logger.info(
            json.dumps({"event": "source_ok", "source": "coingecko", "inserted": n_markets})
        )
    except Exception as exc:
        logger.error(
            json.dumps({"event": "source_failed", "source": "coingecko", "error": str(exc)})
        )
        errors.append("coingecko")

    # ── Fear & Greed ─────────────────────────────────────────────────────────
    try:
        fg_records = fetch_fear_greed()
        n_fg = write_fear_greed(con, fg_records, ingested_at, FEAR_GREED_URL)
        write_parquet(fg_records, "raw_fear_greed")
        logger.info(json.dumps({"event": "source_ok", "source": "fear_greed", "inserted": n_fg}))
    except Exception as exc:
        logger.error(
            json.dumps({"event": "source_failed", "source": "fear_greed", "error": str(exc)})
        )
        errors.append("fear_greed")

    con.close()

    if errors:
        logger.error(json.dumps({"event": "run_failed", "failed_sources": errors}))
        return 1

    logger.info(json.dumps({"event": "run_ok", "ingested_at": ingested_at.isoformat()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
