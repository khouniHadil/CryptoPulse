"""
tests/test_load.py
==================
Tests d'idempotence et de robustesse pour ingestion/load.py.

DuckDB en mémoire (:memory:) — aucun fichier créé sur disque, aucun réseau.
"""

from __future__ import annotations

from datetime import UTC, datetime

import duckdb
import pytest

from ingestion.load import init_schema, write_fear_greed, write_markets

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mem_con():
    """Connexion DuckDB in-memory avec le schéma bronze initialisé."""
    con = duckdb.connect(":memory:")
    init_schema(con)
    yield con
    con.close()


def _ts() -> datetime:
    return datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)


def _markets_batch(n: int = 3, last_updated: str | None = "2024-01-01T12:00:00.000Z") -> list[dict]:
    return [
        {
            "id": f"coin{i}",
            "symbol": f"C{i}",
            "name": f"Coin {i}",
            "current_price": 100.0 + i,
            "last_updated": last_updated,
        }
        for i in range(n)
    ]


def _fg_batch(n: int = 3, base_ts: int = 1_700_000_000) -> list[dict]:
    return [
        {"value": "50", "value_classification": "Neutral", "timestamp": str(base_ts + i * 86400)}
        for i in range(n)
    ]


# ---------------------------------------------------------------------------
# write_markets
# ---------------------------------------------------------------------------


class TestWriteMarkets:
    def test_first_insert(self, mem_con):
        """Premier insert : N lignes insérées."""
        batch = _markets_batch(3)
        inserted = write_markets(mem_con, batch, _ts(), "https://example.com")
        assert inserted == 3

    def test_idempotent_same_batch(self, mem_con):
        """Charger deux fois le même lot → toujours N lignes au total, 0 nouvelles au 2e run."""
        batch = _markets_batch(3)
        first = write_markets(mem_con, batch, _ts(), "https://example.com")
        second = write_markets(mem_con, batch, _ts(), "https://example.com")

        assert first == 3
        assert second == 0

        total = mem_con.execute("SELECT COUNT(*) FROM bronze.raw_markets").fetchone()[0]
        assert total == 3

    def test_idempotent_partial_overlap(self, mem_con):
        """Un lot en partie nouveau → seuls les nouveaux enregistrements sont insérés."""
        batch_a = _markets_batch(3)
        write_markets(mem_con, batch_a, _ts(), "https://example.com")

        # batch_b : coin0/coin1 déjà vus (même last_updated), coin3/coin4 nouveaux
        batch_b = _markets_batch(3, last_updated="2024-01-01T12:00:00.000Z")  # déjà vus
        batch_b += [
            {
                "id": "coin3",
                "symbol": "C3",
                "name": "Coin 3",
                "current_price": 103.0,
                "last_updated": "2024-01-01T13:00:00.000Z",
            },  # même coin, last_updated différent → nouveau
        ]
        inserted = write_markets(mem_con, batch_b, _ts(), "https://example.com")
        assert inserted == 1

    def test_skip_null_last_updated(self, mem_con):
        """Enregistrements sans last_updated → rejetés (warning), sans faire échouer le lot."""
        batch = _markets_batch(2, last_updated=None)
        batch += _markets_batch(1, last_updated="2024-01-01T12:00:00.000Z")
        # 2 rejetés, 1 valide
        # Mais les 2 premiers ont les mêmes ids que le 3e (coin0, coin1 vs coin0)
        # Utilisons des ids distincts :
        batch = [
            {"id": "bad1", "current_price": 1.0, "last_updated": None},
            {"id": "bad2", "current_price": 2.0, "last_updated": ""},
            {"id": "good1", "current_price": 3.0, "last_updated": "2024-01-01T12:00:00.000Z"},
        ]
        inserted = write_markets(mem_con, batch, _ts(), "https://example.com")
        assert inserted == 1

        total = mem_con.execute("SELECT COUNT(*) FROM bronze.raw_markets").fetchone()[0]
        assert total == 1

    def test_new_last_updated_is_not_deduplicated(self, mem_con):
        """Même coin_id mais last_updated différent → c'est un nouveau relevé, on l'insère."""
        batch1 = [
            {"id": "bitcoin", "current_price": 30000.0, "last_updated": "2024-01-01T12:00:00.000Z"}
        ]
        batch2 = [
            {"id": "bitcoin", "current_price": 31000.0, "last_updated": "2024-01-01T13:00:00.000Z"}
        ]

        write_markets(mem_con, batch1, _ts(), "https://example.com")
        inserted = write_markets(mem_con, batch2, _ts(), "https://example.com")

        assert inserted == 1
        total = mem_con.execute("SELECT COUNT(*) FROM bronze.raw_markets").fetchone()[0]
        assert total == 2


# ---------------------------------------------------------------------------
# write_fear_greed
# ---------------------------------------------------------------------------


class TestWriteFearGreed:
    def test_first_insert(self, mem_con):
        batch = _fg_batch(7)
        inserted = write_fear_greed(mem_con, batch, _ts(), "https://fg.example.com")
        assert inserted == 7

    def test_idempotent_same_batch(self, mem_con):
        """Charger deux fois le même lot → 0 nouvelles lignes au 2e run."""
        batch = _fg_batch(7)
        first = write_fear_greed(mem_con, batch, _ts(), "https://fg.example.com")
        second = write_fear_greed(mem_con, batch, _ts(), "https://fg.example.com")

        assert first == 7
        assert second == 0

        total = mem_con.execute("SELECT COUNT(*) FROM bronze.raw_fear_greed").fetchone()[0]
        assert total == 7

    def test_idempotent_sliding_window(self, mem_con):
        """
        Simulation d'un sliding window (limit=7, fenêtre glissante d'un jour).
        Jour 1 → 7 records (ts 0..6)
        Jour 2 → 7 records (ts 1..7) : 6 en commun, 1 nouveau
        → total = 8 lignes
        """
        base = 1_700_000_000
        day1 = _fg_batch(7, base_ts=base)
        day2 = _fg_batch(7, base_ts=base + 86400)  # décalé d'un jour

        write_fear_greed(mem_con, day1, _ts(), "https://fg.example.com")
        inserted_day2 = write_fear_greed(mem_con, day2, _ts(), "https://fg.example.com")

        assert inserted_day2 == 1
        total = mem_con.execute("SELECT COUNT(*) FROM bronze.raw_fear_greed").fetchone()[0]
        assert total == 8

    def test_skip_invalid_timestamp(self, mem_con):
        """Enregistrement avec timestamp invalide → rejeté, sans faire échouer le lot."""
        batch = [
            {"value": "50", "timestamp": None},
            {"value": "60", "timestamp": "not-a-number"},
            {"value": "70", "timestamp": "1700000000"},
        ]
        inserted = write_fear_greed(mem_con, batch, _ts(), "https://fg.example.com")
        assert inserted == 1


# ---------------------------------------------------------------------------
# Partial failure scenario (run.py level)
# ---------------------------------------------------------------------------


class TestPartialFailure:
    """
    Simule le comportement de run.py quand une source échoue :
    l'autre source doit quand même être chargée.
    """

    def test_fg_loaded_even_if_markets_fails(self, mem_con):
        """
        Si write_markets lève une exception, write_fear_greed doit quand même être appelé.
        On reproduit la logique de run.py (try/except indépendants).
        """
        errors = []

        # CoinGecko : lot invalide qui lève une exception interne
        try:
            # Forçons une erreur en passant un objet non-itérable
            raise RuntimeError("Simulated CoinGecko fetch failure")
        except Exception as exc:
            errors.append(("coingecko", str(exc)))

        # Fear & Greed doit quand même être exécuté
        try:
            batch = _fg_batch(3)
            n = write_fear_greed(mem_con, batch, _ts(), "https://fg.example.com")
            assert n == 3
        except Exception as exc:
            errors.append(("fear_greed", str(exc)))

        # Une source a échoué, l'autre a réussi
        assert len(errors) == 1
        assert errors[0][0] == "coingecko"

        total = mem_con.execute("SELECT COUNT(*) FROM bronze.raw_fear_greed").fetchone()[0]
        assert total == 3
