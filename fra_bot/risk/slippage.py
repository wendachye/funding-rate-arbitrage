from __future__ import annotations

import logging

from fra_bot.config.settings import _xcfg
from fra_bot.notifications.telegram import send_telegram
from fra_bot.trading.exchange_factory import _exchange_instances, _to_ccxt_symbol

log = logging.getLogger("FRA_MultiExchange")


def _cfg_number(exchange_name: str, key: str, default: float = 0.0) -> float:
    try:
        value = _xcfg(exchange_name, key)
    except Exception:
        return default
    try:
        return float(value or default)
    except Exception:
        return default


def _walk_book(levels: list, qty_needed: float) -> tuple:
    """Walk order book levels and return (filled_qty, filled_cost)."""
    filled_qty = 0.0
    filled_cost = 0.0
    for price, size in levels:
        price = float(price)
        size = float(size)
        remaining = qty_needed - filled_qty
        if remaining <= 0:
            break
        take = min(size, remaining)
        filled_qty += take
        filled_cost += take * price
    return filled_qty, filled_cost


def estimate_slippage(exchange_name: str, symbol: str, side: str,
                      position_value_usdt: float) -> dict | None:
    """
    Fetch order book and simulate filling BOTH entry and exit market orders.
    Entry: walk asks (if buying) or bids (if selling).
    Exit:  walk the OPPOSITE side (bids if buying entry, asks if selling).
    Exit slippage is typically MUCH worse than entry because everyone exits
    at the same time right after funding.
    Returns dict with slippage details and total round-trip cost.
    Returns None if order book cannot be fetched.
    """
    ex_inst = _exchange_instances.get(exchange_name)
    if not ex_inst:
        return None
    try:
        ccxt_sym = _to_ccxt_symbol(symbol, exchange_name)
        ob = ex_inst.fetch_order_book(
            ccxt_sym, limit=_xcfg(exchange_name, "orderbook_depth"))
        bids = ob.get("bids", [])
        asks = ob.get("asks", [])
        if not bids or not asks:
            return None

        best_bid = float(bids[0][0])
        best_ask = float(asks[0][0])
        mid_price = (best_bid + best_ask) / 2.0

        # Entry side
        entry_levels = asks if side == "buy" else bids
        qty_needed = position_value_usdt / mid_price

        entry_filled, entry_cost = _walk_book(entry_levels, qty_needed)
        entry_depth_ok = entry_filled >= qty_needed * 0.95
        if entry_filled <= 0:
            return None

        entry_avg = entry_cost / entry_filled
        entry_slip_pct = abs(entry_avg - mid_price) / mid_price * 100.0
        entry_slip_usdt = abs(entry_avg - mid_price) * entry_filled

        # Exit side (OPPOSITE) — this is the critical part
        # After funding everyone exits, so exit book is thinner
        exit_levels = bids if side == "buy" else asks
        exit_filled, exit_cost = _walk_book(exit_levels, qty_needed)
        exit_depth_ok = exit_filled >= qty_needed * 0.95

        if exit_filled > 0:
            exit_avg = exit_cost / exit_filled
            exit_slip_pct = abs(exit_avg - mid_price) / mid_price * 100.0
            exit_slip_usdt = abs(exit_avg - mid_price) * exit_filled
        else:
            # Can't fill exit at all — very thin book
            exit_avg = mid_price
            exit_slip_pct = 0.0
            exit_slip_usdt = entry_slip_usdt * 3.0  # pessimistic
            exit_depth_ok = False

        # Both sides must have depth
        book_depth_ok = entry_depth_ok and exit_depth_ok

        # Round-trip fees (entry + exit)
        fee_usdt = position_value_usdt * (
            _xcfg(exchange_name, "taker_fee_pct") / 100.0) * 2.0
        # Total cost = entry slippage + exit slippage + fees
        # (spread is already captured inside entry_slip + exit_slip)
        total_cost_usdt = entry_slip_usdt + exit_slip_usdt + fee_usdt
        total_slippage_usdt = entry_slip_usdt + exit_slip_usdt
        total_slippage_pct = (
            total_slippage_usdt / position_value_usdt * 100.0
            if position_value_usdt > 0 else 0.0)
        total_cost_pct = (
            total_cost_usdt / position_value_usdt * 100.0
            if position_value_usdt > 0 else 0.0)

        return {
            "mid_price": mid_price,
            "avg_fill_price": entry_avg,
            "slippage_pct": entry_slip_pct,
            "slippage_usdt": entry_slip_usdt,
            "exit_slippage_pct": exit_slip_pct,
            "exit_slippage_usdt": exit_slip_usdt,
            "fee_usdt": fee_usdt,
            "total_slippage_usdt": total_slippage_usdt,
            "total_slippage_pct": total_slippage_pct,
            "total_cost_usdt": total_cost_usdt,
            "total_cost_pct": total_cost_pct,
            "book_depth_ok": book_depth_ok,
            "filled_pct": (min(entry_filled, exit_filled) / qty_needed * 100.0)
            if qty_needed > 0 else 0,
        }
    except Exception as e:
        log.warning(f"[SLIPPAGE] Could not estimate for {symbol} "
                    f"on {exchange_name}: {e}")
        return None


def build_profitability_metrics(exchange_name: str, symbol: str, side: str,
                                rate_pct: float,
                                position_value_usdt: float,
                                slip: dict | None = None) -> dict | None:
    """Return order-book and FR profitability metrics for logging/decisions."""
    if slip is None:
        slip = estimate_slippage(exchange_name, symbol, side,
                                 position_value_usdt)
    if slip is None:
        return None

    fr_gain = abs(rate_pct / 100.0) * position_value_usdt
    total_cost = slip["total_cost_usdt"]
    net_expected = fr_gain - total_cost
    profit_ratio = fr_gain / total_cost if total_cost > 0 else 999.0

    return {
        **slip,
        "expected_fr_gain_usdt": fr_gain,
        "estimated_total_cost_usdt": total_cost,
        "estimated_net_usdt": net_expected,
        "profit_ratio": profit_ratio,
    }


def check_profitability(exchange_name: str, symbol: str, side: str,
                        rate_pct: float, position_value_usdt: float) -> bool:
    """
    Check if a single-leg FRA trade is profitable after slippage + fees.
    Returns True if profitable. If orderbook checks are enabled, failures
    and unverifiable order books skip the trade.
    """
    if not _xcfg(exchange_name, "orderbook_check"):
        return True

    slip = estimate_slippage(exchange_name, symbol, side, position_value_usdt)
    if slip is None:
        log.warning(f"[SLIPPAGE] Could not check {symbol} on {exchange_name}"
                    f" — skipping trade")
        send_telegram(
            f"⚠️ <b>SKIPPED — slippage check failed</b>\n"
            f"{symbol} on {exchange_name}\n"
            f"Order book could not be verified.")
        return False

    metrics = build_profitability_metrics(
        exchange_name, symbol, side, rate_pct, position_value_usdt, slip=slip)
    if metrics is None:
        return False
    fr_gain = metrics["expected_fr_gain_usdt"]
    total_cost = metrics["estimated_total_cost_usdt"]
    net_expected = metrics["estimated_net_usdt"]
    profit_ratio = metrics["profit_ratio"]

    log.info(f"[SLIPPAGE] {symbol} on {exchange_name}:")
    log.info(f"  Entry: ${slip['slippage_usdt']:.4f} "
             f"(slip={slip['slippage_pct']:.4f}%)")
    log.info(f"  Exit:  ${slip.get('exit_slippage_usdt', 0):.4f} "
             f"(slip={slip.get('exit_slippage_pct', 0):.4f}%)")
    log.info(f"  Fees: ${slip['fee_usdt']:.4f} | "
             f"Total cost: ${total_cost:.4f}")
    log.info(f"  FR gain: ${fr_gain:.4f} | "
             f"Net expected: ${net_expected:+.4f} | "
             f"Ratio: {profit_ratio:.2f}x "
             f"(min: {_xcfg(exchange_name, 'min_profit_factor')}x)")
    log.info(f"  Book depth: {slip['filled_pct']:.0f}% fillable | "
             f"{'✅ OK' if slip['book_depth_ok'] else '⚠️ THIN'}")
    log.info(f"  Slippage cost: {slip['total_slippage_pct']:.4f}% | "
             f"Total cost: {slip['total_cost_pct']:.4f}%")

    if not slip["book_depth_ok"]:
        log.warning(f"[SLIPPAGE] ❌ {symbol}: Order book too thin! "
                    f"Only {slip['filled_pct']:.0f}% fillable")
        send_telegram(
            f"⚠️ <b>SKIPPED — thin book</b>\n"
            f"{symbol} on {exchange_name}\n"
            f"Only {slip['filled_pct']:.0f}% of order fillable")
        return False

    max_entry_slip = _cfg_number(exchange_name, "max_entry_slippage_pct")
    max_exit_slip = _cfg_number(exchange_name, "max_exit_slippage_pct")
    max_total_slip = _cfg_number(exchange_name, "max_total_slippage_pct")
    max_total_cost = _cfg_number(exchange_name, "max_total_cost_pct")
    breaches = []
    if max_entry_slip > 0 and slip["slippage_pct"] > max_entry_slip:
        breaches.append(
            f"entry {slip['slippage_pct']:.4f}% > {max_entry_slip:.4f}%")
    if max_exit_slip > 0 and slip["exit_slippage_pct"] > max_exit_slip:
        breaches.append(
            f"exit {slip['exit_slippage_pct']:.4f}% > {max_exit_slip:.4f}%")
    if max_total_slip > 0 and slip["total_slippage_pct"] > max_total_slip:
        breaches.append(
            f"slippage cost {slip['total_slippage_pct']:.4f}% > "
            f"{max_total_slip:.4f}%")
    if max_total_cost > 0 and slip["total_cost_pct"] > max_total_cost:
        breaches.append(
            f"total cost {slip['total_cost_pct']:.4f}% > "
            f"{max_total_cost:.4f}%")
    if breaches:
        reason = "; ".join(breaches)
        log.warning(f"[SLIPPAGE] ❌ {symbol}: Slippage cap exceeded: "
                    f"{reason}")
        send_telegram(
            f"⚠️ <b>SKIPPED — slippage cap</b>\n"
            f"{symbol} on {exchange_name}\n"
            f"{reason}\n"
            f"Expected net: ${net_expected:+.4f}")
        return False

    if profit_ratio < _xcfg(exchange_name, "min_profit_factor"):
        log.warning(f"[SLIPPAGE] ❌ {symbol}: Not profitable! "
                    f"Ratio {profit_ratio:.2f}x < {_xcfg(exchange_name, 'min_profit_factor')}x | "
                    f"Net: ${net_expected:+.4f}")
        send_telegram(
            f"⚠️ <b>SKIPPED — not profitable</b>\n"
            f"{symbol} on {exchange_name}\n"
            f"FR gain: ${fr_gain:.4f}\n"
            f"Cost (slip+fees): ${total_cost:.4f}\n"
            f"Net: ${net_expected:+.4f} ({profit_ratio:.2f}x)")
        return False

    log.info(f"[SLIPPAGE] ✅ {symbol}: Profitable! "
             f"Net: ${net_expected:+.4f} ({profit_ratio:.2f}x)")
    return True
