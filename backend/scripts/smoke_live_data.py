"""Probe public market feeds from Windows without starting the API or opening SQLite."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.providers.market_provider import PublicHttpMarketDataProvider, build_market_provider


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", choices=("000001", "600519"), default="000001")
    parser.add_argument("--http-only", action="store_true", help="Probe the public HTTP fallback directly")
    args = parser.parse_args()
    symbol = args.symbol
    os.environ.setdefault("TQDM_DISABLE", "1")

    with httpx.Client(timeout=5, follow_redirects=True) as client, ThreadPoolExecutor(max_workers=7) as pool:
        provider = PublicHttpMarketDataProvider(client) if args.http_only else build_market_provider(client)
        print(f"Provider: {type(provider).__name__}", flush=True)
        probes = {
            "A-share daily bars": (lambda: provider.get_bars(symbol, 10), lambda rows: rows),
            "Intraday quote": (lambda: provider.get_quote(symbol), lambda quote: [quote]),
            "Market overview": (provider.get_overview, lambda overview: [overview]),
            "Overnight global markets": (provider.get_global, lambda market: market.instruments),
            "Financial news": (lambda: provider.get_news(None, 30), lambda rows: rows),
            "Stock news": (lambda: provider.get_news(symbol, 12), lambda rows: rows),
            "Financial summaries": (lambda: provider.get_financials(symbol), lambda rows: rows),
        }
        futures = {name: (pool.submit(fetch), unpack) for name, (fetch, unpack) in probes.items()}
        passed = 0
        for name, (future, unpack) in futures.items():
            try:
                rows = unpack(future.result())
                if not rows:
                    print(f"WARN {name}: no rows")
                    continue
                sources = ", ".join(sorted({row.source for row in rows}))
                print(f"PASS {name}: {len(rows)} result(s) [{sources}]")
                passed += 1
            except Exception as error:
                print(f"WARN {name}: {type(error).__name__}: {error}")
        print(f"Summary: {passed} PASS, {len(probes) - passed} WARN")


if __name__ == "__main__":
    main()
