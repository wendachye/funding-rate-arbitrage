from __future__ import annotations

import logging

log = logging.getLogger("FRA_MultiExchange")


_positions = {}  # "SYMBOL:EXCHANGE" -> position_info dict


def _pos_key(symbol: str, exchange: str) -> str:
    """Create a unique key for a position: 'SYMBOL:EXCHANGE'."""
    return f"{symbol}:{exchange.upper()}"


def has_position(symbol: str, exchange: str = None) -> bool:
    """Check if a position exists. If exchange is given, check exact match.
    If exchange is None, check if ANY exchange has this symbol."""
    if exchange:
        return _pos_key(symbol, exchange) in _positions
    return any(k.startswith(f"{symbol}:") for k in _positions)


def count_positions() -> int:
    return len(_positions)


def count_positions_for_exchange(exchange: str) -> int:
    """Count how many open positions are on a specific exchange."""
    return sum(1 for p in _positions.values()
               if p.get("exchange", "").upper() == exchange.upper())


def add_position(symbol: str, exchange: str, info: dict):
    key = _pos_key(symbol, exchange)
    _positions[key] = info
    side_label = "SHORT" if info["side"] == "sell" else "LONG"
    log.info(f"[POSITION] Added {symbol} on {exchange}: {side_label} "
             f"(FR={info['rate_pct']:+.4f}%)")


def remove_position(symbol: str, exchange: str):
    key = _pos_key(symbol, exchange)
    if key in _positions:
        del _positions[key]
        log.info(f"[POSITION] Removed {symbol} on {exchange}")


def get_all_positions() -> dict:
    return dict(_positions)
