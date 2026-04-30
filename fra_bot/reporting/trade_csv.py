from __future__ import annotations

import csv
import logging
import os
from datetime import datetime

from fra_bot.config.settings import TRADE_LOG_CSV

log = logging.getLogger("FRA_MultiExchange")

TRADE_LOG_FIELDS = [
    "timestamp",
    "action",
    "symbol",
    "exchange",
    "side",
    "rate_pct",
    "abs_rate_pct",
    "interval_s",
    "next_funding_ms",
    "volume_usdt_24h",
    "margin_usdt",
    "leverage",
    "qty",
    "entry_price",
    "close_price",
    "contract_size",
    "entry_fee",
    "close_fee",
    "total_fees",
    "expected_fr_gain_usdt",
    "actual_fr_payment_usdt",
    "fr_gain_usdt",
    "fr_source",
    "closed_pnl_usdt",
    "net_pnl_usdt",
    "balance_before",
    "balance_after",
    "price_move_pct",
    "entry_slippage_pct",
    "exit_slippage_pct",
    "total_slippage_pct",
    "orderbook_filled_pct",
    "estimated_fee_usdt",
    "estimated_total_cost_usdt",
    "estimated_net_usdt",
    "profit_ratio",
    "reason",
    "notes",
]


def _format_csv_value(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:.8f}".rstrip("0").rstrip(".")
    return value


def _ensure_csv_header():
    if os.path.exists(TRADE_LOG_CSV) and os.path.getsize(TRADE_LOG_CSV) > 0:
        try:
            with open(TRADE_LOG_CSV, 'r', newline='',
                      encoding='utf-8') as f:
                existing_header = next(csv.reader(f), [])
            if existing_header == TRADE_LOG_FIELDS:
                return
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup = f"{TRADE_LOG_CSV}.legacy_{stamp}"
            os.replace(TRADE_LOG_CSV, backup)
            log.warning(f"[CSV] Existing trade log header was outdated; "
                        f"moved old file to {backup}")
        except Exception as e:
            log.warning(f"[CSV] Could not inspect existing trade log: {e}")
            return
    try:
        with open(TRADE_LOG_CSV, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(TRADE_LOG_FIELDS)
    except Exception:
        pass


def log_trade_to_csv(action, symbol, spread_pct=None, short_exchange=None,
                     long_exchange=None, margin_usdt=None, leverage=None,
                     short_qty=None, long_qty=None,
                     pnl_usdt=None, reason=None, notes=None, **kwargs):
    _ensure_csv_header()
    try:
        exchange = kwargs.get("exchange") or short_exchange or long_exchange
        qty = kwargs.get("qty")
        if qty is None:
            qty = short_qty if short_qty is not None else long_qty
        row = {
            "timestamp": datetime.now().isoformat(),
            "action": action,
            "symbol": symbol,
            "exchange": exchange,
            "side": kwargs.get("side"),
            "rate_pct": kwargs.get("rate_pct") or spread_pct,
            "abs_rate_pct": kwargs.get("abs_rate_pct"),
            "interval_s": kwargs.get("interval_s"),
            "next_funding_ms": kwargs.get("next_funding_ms"),
            "volume_usdt_24h": kwargs.get("volume_usdt_24h"),
            "margin_usdt": margin_usdt,
            "leverage": leverage,
            "qty": qty,
            "entry_price": kwargs.get("entry_price"),
            "close_price": kwargs.get("close_price"),
            "contract_size": kwargs.get("contract_size"),
            "entry_fee": kwargs.get("entry_fee"),
            "close_fee": kwargs.get("close_fee"),
            "total_fees": kwargs.get("total_fees"),
            "expected_fr_gain_usdt": kwargs.get("expected_fr_gain_usdt"),
            "actual_fr_payment_usdt": kwargs.get("actual_fr_payment_usdt"),
            "fr_gain_usdt": kwargs.get("fr_gain_usdt"),
            "fr_source": kwargs.get("fr_source"),
            "closed_pnl_usdt": kwargs.get("closed_pnl_usdt"),
            "net_pnl_usdt": kwargs.get("net_pnl_usdt", pnl_usdt),
            "balance_before": kwargs.get("balance_before"),
            "balance_after": kwargs.get("balance_after"),
            "price_move_pct": kwargs.get("price_move_pct"),
            "entry_slippage_pct": kwargs.get("entry_slippage_pct"),
            "exit_slippage_pct": kwargs.get("exit_slippage_pct"),
            "total_slippage_pct": kwargs.get("total_slippage_pct"),
            "orderbook_filled_pct": kwargs.get("orderbook_filled_pct"),
            "estimated_fee_usdt": kwargs.get("estimated_fee_usdt"),
            "estimated_total_cost_usdt": kwargs.get(
                "estimated_total_cost_usdt"),
            "estimated_net_usdt": kwargs.get("estimated_net_usdt"),
            "profit_ratio": kwargs.get("profit_ratio"),
            "reason": reason,
            "notes": notes,
        }
        with open(TRADE_LOG_CSV, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=TRADE_LOG_FIELDS,
                                    extrasaction="ignore")
            writer.writerow({
                key: _format_csv_value(row.get(key))
                for key in TRADE_LOG_FIELDS
            })
    except Exception as e:
        log.warning(f"[CSV] Failed to write trade log: {e}")
