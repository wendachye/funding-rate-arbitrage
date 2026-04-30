from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed

from fra_bot.config.settings import TIMEOUT_SECONDS, _xcfg
from fra_bot.fetchers.public import (
    fetch_binance,
    fetch_bingx,
    fetch_bitget,
    fetch_bybit,
    fetch_gate,
    fetch_kucoin,
    fetch_mexc,
    fetch_okx,
)


# All supported public fetcher functions mapped by exchange name.
# Only exchanges with "enabled": True in EXCHANGE_CONFIG are scanned.
_ALL_FETCH_JOBS = {
    "gate": fetch_gate,
    "kucoin": fetch_kucoin,
    "binance": fetch_binance,
    "bybit": fetch_bybit,
    "mexc": fetch_mexc,
    "bingx": fetch_bingx,
    "okx": fetch_okx,
    "bitget": fetch_bitget,
}
FETCH_JOBS = {
    name: fn for name, fn in _ALL_FETCH_JOBS.items()
    if _xcfg(name.upper(), "enabled")
}


def fetch_all_exchanges() -> tuple[dict, dict]:
    """Fetch enabled exchange funding data in parallel.
    Returns: (results_dict, errors_dict)"""
    results = {}
    errors = {}
    pool = ThreadPoolExecutor(max_workers=10)
    futures = {pool.submit(fn): name for name, fn in FETCH_JOBS.items()}
    try:
        for fut in as_completed(futures, timeout=TIMEOUT_SECONDS * 2):
            name = futures[fut]
            try:
                data, err = fut.result()
            except Exception as e:
                data, err = {}, str(e)
            results[name] = data or {}
            if err:
                errors[name] = err
    except Exception:
        for fut, name in futures.items():
            if name not in results:
                results[name] = {}
                errors[name] = "Timed out"
    finally:
        pool.shutdown(wait=False)
    return results, errors
