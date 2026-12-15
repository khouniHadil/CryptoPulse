#!/usr/bin/env python3
"""
scripts/gen_gold_test_seed.py
─────────────────────────────────────────────────────────────────────────────
Génère dbt_project/seeds/raw_markets.csv (3 coins, 3 jours à 15 min).

Scénarios couverts :
  1. Trou volontaire  – bitcoin manque 10:45–12:00 UTC le 2025-01-14
     → gap_minutes = 90 entre 10:30 et 12:00 (> max_gap_minutes=45)
     → la ligne 12:00 doit avoir return_pct = NULL dans fact_prices
  2. Prix NULL        – cardano : 5 timestamps sans cotation (NULL)
  3. 3 jours complets – 96 obs/coin/jour → vol_24h computable (≥48 obs)
     vol_7d restera NULL (seulement 3 jours < 7 jours → < 336 obs) ← comportement attendu
  4. Corrélation 7j   – n_obs communs < 84h → corr_with_btc_7d = NULL ← comportement attendu

Le seed remplace raw_markets.csv (données Phase 2 insuffisantes pour tester Gold).
raw_fear_greed.csv couvre déjà 2025-01-11–15, pas de changement nécessaire.
"""

from __future__ import annotations

import csv
import json
import math
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

random.seed(42)

# ── Coins ──────────────────────────────────────────────────────────────────────
COINS: dict[str, dict] = {
    "bitcoin": {
        "symbol": "btc",
        "name": "Bitcoin",
        "base_price": 96_000.0,
        "base_volume": 42_000_000_000.0,
        "market_cap_rank": 1,
        "circulating_supply": 19_800_000.0,
        "ath": 108_000.0,
    },
    "ethereum": {
        "symbol": "eth",
        "name": "Ethereum",
        "base_price": 3_200.0,
        "base_volume": 18_000_000_000.0,
        "market_cap_rank": 2,
        "circulating_supply": 120_500_000.0,
        "ath": 4_878.0,
    },
    "cardano": {
        "symbol": "ada",
        "name": "Cardano",
        "base_price": 0.90,
        "base_volume": 500_000_000.0,
        "market_cap_rank": 8,
        "circulating_supply": 35_000_000_000.0,
        "ath": 3.10,
    },
}

# ── Calendrier ──────────────────────────────────────────────────────────────────
START = datetime(2025, 1, 13, 0, 0, 0, tzinfo=UTC)
END = datetime(2025, 1, 16, 0, 0, 0, tzinfo=UTC)  # exclusif
INTERVAL = timedelta(minutes=15)
SOURCE_URL = "https://api.coingecko.com/api/v3/coins/markets"

# ── Trou bitcoin le 2025-01-14 ─────────────────────────────────────────────────
# Manquent : 10:45, 11:00, 11:15, 11:30, 11:45 UTC
# → gap entre 10:30 et 12:00 = 90 min > 45 min (max_gap_minutes)
BTC_GAP_START = datetime(2025, 1, 14, 10, 45, 0, tzinfo=UTC)
BTC_GAP_END = datetime(2025, 1, 14, 12, 0, 0, tzinfo=UTC)  # exclusif

# ── Prix NULL cardano : 5 timestamps ──────────────────────────────────────────
ADA_NULL_TS: set[datetime] = {
    datetime(2025, 1, 13, 6, 0, 0, tzinfo=UTC),
    datetime(2025, 1, 13, 6, 15, 0, tzinfo=UTC),
    datetime(2025, 1, 14, 15, 30, 0, tzinfo=UTC),
    datetime(2025, 1, 14, 15, 45, 0, tzinfo=UTC),
    datetime(2025, 1, 15, 20, 0, 0, tzinfo=UTC),
}


def _make_raw(coin_id: str, info: dict, price: float, volume: float, is_null: bool) -> str:
    """Sérialise un enregistrement CoinGecko en JSON (format raw_data)."""
    if is_null:
        payload: dict = {
            "symbol": info["symbol"],
            "name": info["name"],
            "current_price": None,
            "market_cap": None,
            "market_cap_rank": None,
            "total_volume": None,
            "high_24h": None,
            "low_24h": None,
            "price_change_percentage_24h": None,
            "circulating_supply": None,
            "ath": None,
        }
    else:
        market_cap = price * info["circulating_supply"]
        payload = {
            "symbol": info["symbol"],
            "name": info["name"],
            "current_price": round(price, 6),
            "market_cap": round(market_cap, 0),
            "market_cap_rank": info["market_cap_rank"],
            "total_volume": round(volume, 0),
            "high_24h": round(price * 1.01, 6),
            "low_24h": round(price * 0.99, 6),
            "price_change_percentage_24h": round(random.uniform(-3.5, 3.5), 2),
            "circulating_supply": info["circulating_supply"],
            "ath": info["ath"],
        }
    return json.dumps(payload)


def generate_rows() -> list[dict]:
    rows: list[dict] = []

    for coin_id, info in COINS.items():
        price = info["base_price"]
        volume = info["base_volume"]

        ts = START
        while ts < END:
            # Trou bitcoin
            if coin_id == "bitcoin" and BTC_GAP_START <= ts < BTC_GAP_END:
                ts += INTERVAL
                continue

            is_null = coin_id == "cardano" and ts in ADA_NULL_TS

            # Marche aléatoire reproductible
            pct = random.gauss(0.0, 0.002)  # σ = 0.2 % par 15 min
            price = max(price * math.exp(pct), 1e-9)
            volume = volume * random.uniform(0.99, 1.01)

            ingested_at = ts + timedelta(seconds=random.randint(60, 90))

            rows.append(
                {
                    "coin_id": coin_id,
                    "last_updated": ts.strftime("%Y-%m-%d %H:%M:%S+00"),
                    "raw_data": _make_raw(coin_id, info, price, volume, is_null),
                    "ingested_at": ingested_at.strftime("%Y-%m-%d %H:%M:%S+00"),
                    "source_url": SOURCE_URL,
                }
            )

            ts += INTERVAL

    return rows


def main() -> None:
    rows = generate_rows()

    out = Path(__file__).resolve().parent.parent / "dbt_project" / "seeds" / "raw_markets.csv"
    with open(out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["coin_id", "last_updated", "raw_data", "ingested_at", "source_url"],
        )
        writer.writeheader()
        writer.writerows(rows)

    # Résumé
    coins = {r["coin_id"] for r in rows}
    print(f"[OK] {len(rows)} lignes ecrites dans {out}")
    for c in sorted(coins):
        n = sum(1 for r in rows if r["coin_id"] == c)
        nulls = sum(
            1 for r in rows if r["coin_id"] == c and '"current_price": null' in r["raw_data"]
        )
        print(f"   {c:12s}: {n:4d} lignes, {nulls} prix NULL")

    # Verification du trou bitcoin
    btc_rows = sorted(
        [r for r in rows if r["coin_id"] == "bitcoin"],
        key=lambda r: r["last_updated"],
    )
    for i in range(1, len(btc_rows)):
        t0 = datetime.fromisoformat(btc_rows[i - 1]["last_updated"].replace("+00", "+00:00"))
        t1 = datetime.fromisoformat(btc_rows[i]["last_updated"].replace("+00", "+00:00"))
        gap = int((t1 - t0).total_seconds() / 60)
        if gap > 45:
            print(
                f"   [GAP] Bitcoin : {btc_rows[i-1]['last_updated']} -> {btc_rows[i]['last_updated']} ({gap} min)"
            )


if __name__ == "__main__":
    main()
