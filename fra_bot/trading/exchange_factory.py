from __future__ import annotations

import logging

import ccxt

from fra_bot.config.settings import EXCHANGE_KEYS, TRADEABLE_EXCHANGES

log = logging.getLogger("FRA_MultiExchange")


# Registry of CCXT instances for each trading exchange
_exchange_instances = {}  # exchange_name -> ccxt instance


def _to_ccxt_symbol(symbol: str, exchange_name: str) -> str:
    """Convert BTCUSDT to exchange-specific CCXT format."""
    base = symbol.replace("USDT", "")
    ex = exchange_name.upper()
    if ex == "BINANCE":
        return f"{base}/USDT:USDT"
    elif ex == "BITGET":
        return f"{base}/USDT:USDT"
    elif ex == "BYBIT":
        return f"{base}/USDT:USDT"
    elif ex == "OKX":
        return f"{base}/USDT:USDT"
    elif ex == "GATE":
        return f"{base}/USDT:USDT"
    elif ex == "KUCOIN":
        return f"{base}/USDT:USDT"
    elif ex == "MEXC":
        return f"{base}/USDT:USDT"
    elif ex == "BINGX":
        return f"{base}/USDT:USDT"
    return f"{base}/USDT:USDT"


def create_exchange_instance(exchange_name: str):
    """Create a CCXT futures exchange instance for a given exchange."""
    ex = exchange_name.upper()
    cfg = EXCHANGE_KEYS.get(ex)
    if not cfg:
        log.error(f"[CCXT] No API keys for {ex}")
        return None
    try:
        if ex == "BINANCE":
            inst = ccxt.binance({
                "apiKey": cfg["api_key"],
                "secret": cfg["api_secret"],
                "options": {"defaultType": "future"},
                "enableRateLimit": True,
            })
        elif ex == "BITGET":
            inst = ccxt.bitget({
                "apiKey": cfg["api_key"],
                "secret": cfg["api_secret"],
                "password": cfg.get("passphrase", ""),
                "options": {
                    "defaultType": "swap",
                    "defaultSubType": "linear",
                },
                "enableRateLimit": True,
            })
        elif ex == "BYBIT":
            inst = ccxt.bybit({
                "apiKey": cfg["api_key"],
                "secret": cfg["api_secret"],
                "options": {"defaultType": "linear"},
                "enableRateLimit": True,
            })
        elif ex == "OKX":
            inst = ccxt.okx({
                "apiKey": cfg["api_key"],
                "secret": cfg["api_secret"],
                "password": cfg.get("passphrase", ""),
                "options": {"defaultType": "swap"},
                "enableRateLimit": True,
            })
        elif ex == "GATE":
            inst = ccxt.gate({
                "apiKey": cfg["api_key"],
                "secret": cfg["api_secret"],
                "options": {"defaultType": "swap", "defaultSettle": "usdt"},
                "enableRateLimit": True,
            })
        elif ex == "KUCOIN":
            inst = ccxt.kucoinfutures({
                "apiKey": cfg["api_key"],
                "secret": cfg["api_secret"],
                "password": cfg.get("passphrase", ""),
                "enableRateLimit": True,
            })
        elif ex == "MEXC":
            inst = ccxt.mexc({
                "apiKey": cfg["api_key"],
                "secret": cfg["api_secret"],
                "options": {"defaultType": "swap"},
                "enableRateLimit": True,
            })
        elif ex == "BINGX":
            inst = ccxt.bingx({
                "apiKey": cfg["api_key"],
                "secret": cfg["api_secret"],
                "options": {"defaultType": "swap"},
                "enableRateLimit": True,
            })
        elif ex == "HUOBI":
            inst = ccxt.htx({
                "apiKey": cfg["api_key"],
                "secret": cfg["api_secret"],
                "options": {"defaultType": "swap", "defaultSubType": "linear"},
                "enableRateLimit": True,
            })
        else:
            log.error(f"[CCXT] Unsupported exchange: {ex}")
            return None
        log.info(f"[CCXT] Created {ex} futures instance")
        return inst
    except Exception as e:
        log.error(f"[CCXT] Failed to create {ex}: {e}")
        return None


def init_all_exchanges() -> dict:
    """Create CCXT instances for all tradeable exchanges."""
    global _exchange_instances
    for ex_name in TRADEABLE_EXCHANGES:
        inst = create_exchange_instance(ex_name)
        if inst:
            try:
                inst.load_markets()
                log.info(f"[CCXT] {ex_name}: loaded "
                         f"{len(inst.markets)} markets")
            except Exception as e:
                log.error(f"[CCXT] {ex_name}: load_markets failed: {e}")
            _exchange_instances[ex_name] = inst
    return _exchange_instances
