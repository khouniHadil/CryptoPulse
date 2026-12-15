"""
ingestion/extract.py
====================
Extraction brute depuis CoinGecko et Alternative.me.

Aucune transformation métier : les dicts retournés sont les payloads API tels quels.
La gestion des retries (429, 5xx, timeout, connexion) est assurée par tenacity.
Les erreurs 4xx autres que 429 (ex. 400, 404) échouent immédiatement, sans retry.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import requests
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from ingestion.settings import (
    COINGECKO_MARKETS_URL,
    COINGECKO_PER_PAGE,
    COINGECKO_TOP_N,
    COINGECKO_VS_CURRENCY,
    FEAR_GREED_URL,
    MAX_RETRIES,
    REQUEST_TIMEOUT_S,
    RETRY_MAX_WAIT_S,
    RETRY_MIN_WAIT_S,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _RetryableHTTPError(Exception):
    """Levée pour forcer un retry sur les status codes 429 / 5xx."""

    def __init__(self, response: requests.Response) -> None:
        self.response = response
        super().__init__(f"HTTP {response.status_code}: {response.url}")


def _should_retry(exc: BaseException) -> bool:
    """Prédicat tenacity : retry sur timeout, connexion, 429 et 5xx uniquement."""
    if isinstance(exc, requests.exceptions.Timeout | requests.exceptions.ConnectionError):
        return True
    if isinstance(exc, _RetryableHTTPError):
        return True
    return False


def _before_sleep(retry_state: RetryCallState) -> None:
    """Log structuré JSON avant chaque pause de retry."""
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    status_code: int | None = None
    if isinstance(exc, _RetryableHTTPError):
        status_code = exc.response.status_code

    entry: dict[str, Any] = {
        "event": "retry",
        "attempt": retry_state.attempt_number,
        "wait_s": round(retry_state.next_action.sleep, 2) if retry_state.next_action else None,
        "exception": type(exc).__name__ if exc else None,
        "status_code": status_code,
    }
    logger.warning(json.dumps(entry))


def _check_response(response: requests.Response) -> None:
    """
    Vérifie le status code :
    - 429 ou 5xx → _RetryableHTTPError (déclenche un retry)
    - Autres 4xx  → requests.HTTPError (pas de retry, échec immédiat)
    - 2xx         → OK
    """
    code = response.status_code
    if code == 429 or code >= 500:
        raise _RetryableHTTPError(response)
    response.raise_for_status()  # autres 4xx → HTTPError immédiat


def _retry_wait(retry_state: RetryCallState) -> float:
    """
    Calcule le délai d'attente :
    - Respecte l'en-tête Retry-After si présent sur une réponse 429.
    - Sinon, backoff exponentiel borné par [RETRY_MIN_WAIT_S, RETRY_MAX_WAIT_S].
    """
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    if isinstance(exc, _RetryableHTTPError):
        retry_after = exc.response.headers.get("Retry-After")
        if retry_after:
            try:
                return max(float(retry_after), RETRY_MIN_WAIT_S)
            except ValueError:
                pass
    # Backoff exponentiel : 2^(attempt-1) * min, plafonné à max
    exp = wait_exponential(multiplier=RETRY_MIN_WAIT_S, min=RETRY_MIN_WAIT_S, max=RETRY_MAX_WAIT_S)
    return exp(retry_state)


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------


@retry(
    retry=retry_if_exception(_should_retry),
    wait=_retry_wait,
    stop=stop_after_attempt(MAX_RETRIES),
    before_sleep=_before_sleep,
    reraise=True,
)
def fetch_markets() -> list[dict]:
    """
    Appelle CoinGecko /coins/markets et retourne le top-N brut (list[dict]).

    Paramètres fixes :
        vs_currency    = usd
        order          = market_cap_desc
        per_page       = COINGECKO_TOP_N (50)
        page           = 1
        price_change_percentage = 7d
        sparkline      = false

    Raises:
        _RetryableHTTPError : propagée après MAX_RETRIES sur 429/5xx
        requests.HTTPError  : immédiatement sur les autres 4xx
        requests.exceptions.Timeout / ConnectionError : après MAX_RETRIES
    """
    params = {
        "vs_currency": COINGECKO_VS_CURRENCY,
        "order": "market_cap_desc",
        "per_page": min(COINGECKO_TOP_N, COINGECKO_PER_PAGE),
        "page": 1,
        "price_change_percentage": "7d",
        "sparkline": "false",
    }
    logger.info(
        json.dumps({"event": "fetch_start", "source": "coingecko", "url": COINGECKO_MARKETS_URL})
    )
    response = requests.get(COINGECKO_MARKETS_URL, params=params, timeout=REQUEST_TIMEOUT_S)
    _check_response(response)
    data: list[dict] = response.json()
    logger.info(json.dumps({"event": "fetch_ok", "source": "coingecko", "rows": len(data)}))
    return data


@retry(
    retry=retry_if_exception(_should_retry),
    wait=_retry_wait,
    stop=stop_after_attempt(MAX_RETRIES),
    before_sleep=_before_sleep,
    reraise=True,
)
def fetch_fear_greed() -> list[dict]:
    """
    Appelle Alternative.me /fng/ avec limit=7 et retourne la liste brute des
    7 derniers jours (list[dict]).

    Utiliser limit=7 (plutôt que 1) permet de combler d'éventuels jours manqués
    si le pipeline n'a pas tourné ; l'idempotence en base gère les doublons.

    Raises:
        _RetryableHTTPError : propagée après MAX_RETRIES sur 429/5xx
        requests.HTTPError  : immédiatement sur les autres 4xx
        requests.exceptions.Timeout / ConnectionError : après MAX_RETRIES
    """
    params = {"limit": 7, "format": "json"}
    logger.info(json.dumps({"event": "fetch_start", "source": "fear_greed", "url": FEAR_GREED_URL}))
    response = requests.get(FEAR_GREED_URL, params=params, timeout=REQUEST_TIMEOUT_S)
    _check_response(response)
    payload = response.json()
    data: list[dict] = payload.get("data", [])
    logger.info(json.dumps({"event": "fetch_ok", "source": "fear_greed", "rows": len(data)}))
    return data
