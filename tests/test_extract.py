"""
tests/test_extract.py
=====================
Tests unitaires pour ingestion/extract.py.

Toutes les requêtes HTTP sont mockées : aucun appel réseau réel.
Tenacity utilise time.sleep en interne pour les délais entre retries ;
on le patche à no-op pour que les tests soient instantanés tout en
conservant la logique de retry réelle.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
import requests

from ingestion.extract import _RetryableHTTPError, _should_retry, fetch_fear_greed, fetch_markets

# Patch time.sleep pour tous les tests de ce module (tenacity l'utilise en interne)
pytestmark = pytest.mark.usefixtures("no_sleep")


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """Neutralise time.sleep pour accélérer les tests tenacity."""
    monkeypatch.setattr("time.sleep", lambda _: None)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_response(status: int, body: object, headers: dict | None = None) -> MagicMock:
    """Crée un mock requests.Response."""
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status
    resp.url = "https://mock.example.com"
    resp.headers = headers or {}
    resp.json.return_value = body
    if status >= 400:
        http_err = requests.HTTPError(response=resp)
        resp.raise_for_status.side_effect = http_err
    else:
        resp.raise_for_status.return_value = None
    return resp


def _markets_payload(n: int = 2) -> list[dict]:
    """Génère un payload CoinGecko minimal."""
    return [
        {
            "id": f"coin{i}",
            "symbol": f"C{i}",
            "name": f"Coin {i}",
            "current_price": 100.0 + i,
            "last_updated": "2024-01-01T12:00:00.000Z",
        }
        for i in range(n)
    ]


def _fg_payload(n: int = 2) -> dict:
    """Génère un payload Fear & Greed minimal."""
    return {
        "data": [
            {"value": "50", "value_classification": "Neutral", "timestamp": str(1700000000 + i)}
            for i in range(n)
        ]
    }


# ---------------------------------------------------------------------------
# fetch_markets
# ---------------------------------------------------------------------------


class TestFetchMarkets:
    """Tests pour fetch_markets()."""

    def test_ok_returns_list(self):
        """200 → retourne une liste de dicts bruts."""
        payload = _markets_payload(50)
        mock_resp = _make_response(200, payload)

        with patch("ingestion.extract.requests.get", return_value=mock_resp) as mock_get:
            result = fetch_markets()

        assert isinstance(result, list)
        assert len(result) == 50
        assert result[0]["id"] == "coin0"
        mock_get.assert_called_once()

    def test_429_then_ok(self):
        """429 suivi d'un 200 → 1 retry, retourne le résultat."""
        payload = _markets_payload(3)
        resp_429 = _make_response(429, {}, headers={"Retry-After": "0"})
        resp_200 = _make_response(200, payload)

        with patch("ingestion.extract.requests.get", side_effect=[resp_429, resp_200]):
            result = fetch_markets()

        assert len(result) == 3

    def test_500_repeated_raises(self):
        """5 × 500 → lève une exception après MAX_RETRIES."""
        resp_500 = _make_response(500, {})

        with patch("ingestion.extract.requests.get", return_value=resp_500):
            with pytest.raises(_RetryableHTTPError):
                fetch_markets()

    def test_404_fails_immediately(self):
        """404 → pas de retry, lève requests.HTTPError immédiatement."""
        resp_404 = _make_response(404, {})

        call_count = 0

        def mock_get(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return resp_404

        with patch("ingestion.extract.requests.get", side_effect=mock_get):
            with pytest.raises(requests.HTTPError):
                fetch_markets()

        # 404 ne doit pas être retenté
        assert call_count == 1

    def test_400_fails_immediately(self):
        """400 → pas de retry, lève requests.HTTPError immédiatement."""
        resp_400 = _make_response(400, {})

        call_count = 0

        def mock_get(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return resp_400

        with patch("ingestion.extract.requests.get", side_effect=mock_get):
            with pytest.raises(requests.HTTPError):
                fetch_markets()

        assert call_count == 1


# ---------------------------------------------------------------------------
# fetch_fear_greed
# ---------------------------------------------------------------------------


class TestFetchFearGreed:
    """Tests pour fetch_fear_greed()."""

    def test_ok_returns_list(self):
        """200 → retourne une liste de dicts bruts."""
        payload = _fg_payload(7)
        mock_resp = _make_response(200, payload)

        with patch("ingestion.extract.requests.get", return_value=mock_resp):
            result = fetch_fear_greed()

        assert isinstance(result, list)
        assert len(result) == 7

    def test_500_repeated_raises(self):
        """5 × 500 → lève une exception après MAX_RETRIES."""
        resp_500 = _make_response(500, {})

        with patch("ingestion.extract.requests.get", return_value=resp_500):
            with pytest.raises(_RetryableHTTPError):
                fetch_fear_greed()

    def test_404_fails_immediately(self):
        """404 → pas de retry."""
        resp_404 = _make_response(404, {})
        call_count = 0

        def mock_get(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return resp_404

        with patch("ingestion.extract.requests.get", side_effect=mock_get):
            with pytest.raises(requests.HTTPError):
                fetch_fear_greed()

        assert call_count == 1


# ---------------------------------------------------------------------------
# _should_retry
# ---------------------------------------------------------------------------


class TestShouldRetry:
    """Vérifie le prédicat de retry."""

    def test_timeout_is_retryable(self):
        assert _should_retry(requests.exceptions.Timeout()) is True

    def test_connection_error_is_retryable(self):
        assert _should_retry(requests.exceptions.ConnectionError()) is True

    def test_retryable_http_error_is_retryable(self):
        resp = _make_response(429, {})
        assert _should_retry(_RetryableHTTPError(resp)) is True

    def test_http_error_not_retryable(self):
        resp = _make_response(404, {})
        assert _should_retry(requests.HTTPError(response=resp)) is False

    def test_value_error_not_retryable(self):
        assert _should_retry(ValueError("boom")) is False
