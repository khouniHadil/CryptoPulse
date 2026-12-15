"""
Paramètres centralisés pour l'ingestion.

Toutes les constantes sont regroupées ici pour éviter les "magic strings"
dispersés dans le code. Les valeurs sensibles (token) viennent du .env via
python-dotenv, chargé au démarrage du processus.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# Charge .env si présent (no-op en CI où les vars sont dans GitHub Secrets)
load_dotenv()

# ── Chemins ──────────────────────────────────────────────────────────────────
ROOT_DIR: Path = Path(__file__).parent.parent
DATA_DIR: Path = ROOT_DIR / "data"
BRONZE_DIR: Path = DATA_DIR / "bronze"
DUCKDB_PATH: Path = Path(os.getenv("DUCKDB_PATH", str(DATA_DIR / "duckdb" / "cryptopulse.duckdb")))

# ── API CoinGecko ─────────────────────────────────────────────────────────────
COINGECKO_BASE_URL: str = "https://api.coingecko.com/api/v3"
COINGECKO_MARKETS_URL: str = f"{COINGECKO_BASE_URL}/coins/markets"
COINGECKO_VS_CURRENCY: str = "usd"
COINGECKO_TOP_N: int = 50  # top 50 par market cap
COINGECKO_PER_PAGE: int = 250  # max autorisé par l'API
COINGECKO_PRICE_CHANGE_DAYS: str = "7d"  # variation sur 7 jours

# ── API Alternative.me ────────────────────────────────────────────────────────
FEAR_GREED_URL: str = "https://api.alternative.me/fng/"

# ── HTTP ──────────────────────────────────────────────────────────────────────
REQUEST_TIMEOUT_S: int = 30  # timeout par requête en secondes
MAX_RETRIES: int = 5  # nombre max de tentatives (tenacity)
RETRY_MIN_WAIT_S: int = 2  # attente min avant retry
RETRY_MAX_WAIT_S: int = 60  # attente max avant retry (backoff exponentiel)

# ── MotherDuck ────────────────────────────────────────────────────────────────
MOTHERDUCK_TOKEN: str | None = os.getenv("MOTHERDUCK_TOKEN")

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
