# =============================================================================
# 🔥 Single-Leg Funding Rate Arbitrage Bot — Part 10
# =============================================================================
# Strategy: Single-leg FRA — enter RIGHT BEFORE funding, exit RIGHT AFTER.
#   - Fetch FR data from 10 exchanges
#   - Find the coin+exchange with the highest absolute funding rate
#   - If FR > 0: SHORT (you receive from longs)
#   - If FR < 0: LONG (you receive from shorts)
#   - Open position at T-ENTRY_SECONDS_BEFORE (e.g., 3 seconds before)
#   - Funding settles at T=0 (e.g., XX:00:00)
#   - Close position at T+exit_delay (per exchange, e.g., 0-3 seconds after)
#   - Total holding time: ~4 seconds. Profit = funding payment - fees
#
# Data exchanges: Hyperliquid, Lighter, Gate, Kucoin, Binance, Bybit,
#                  MEXC, BingX, OKX, Bitget
# Trading exchanges: Only those with API keys configured below
# =============================================================================

from __future__ import annotations

import time
import math
import json
import os
import csv
import logging
import hmac
import hashlib
import base64
import signal
import sys
import requests
import ccxt
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
import socket

# Force IPv4 only — prevents IPv6 issues with exchange API IP whitelists
_original_getaddrinfo = socket.getaddrinfo


def _ipv4_only_getaddrinfo(*args, **kwargs):
    responses = _original_getaddrinfo(*args, **kwargs)
    return [r for r in responses if r[0] == socket.AF_INET] or responses


socket.getaddrinfo = _ipv4_only_getaddrinfo


from fra_bot.config.settings import (
    ALLOWED_INTERVALS,
    CHECK_EVERY_SECONDS,
    DRY_RUN,
    EXCHANGE_CONFIG,
    EXCHANGE_KEYS,
    EXCLUDE_LIST,
    GLOBAL_ALIASES,
    HEARTBEAT_INTERVAL_SECONDS,
    INTERVAL_LABELS,
    LOG_FILE,
    MAX_LOSS_PERCENT,
    PREPARE_SECONDS_BEFORE,
    SCAN_START_MMSS,
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
    TELEGRAM_ENABLED,
    TIMEOUT_SECONDS,
    TRADEABLE_EXCHANGES,
    TRADE_LOG_CSV,
    UA,
    USE_WATCH_LIST,
    WATCH_LIST,
    _env,
    _env_bool,
    _load_dotenv_file,
    _xcfg,
)

# =============================================================================
# LOGGING SETUP
# =============================================================================

log = logging.getLogger("FRA_MultiExchange")
log.setLevel(logging.DEBUG)
_fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s",
                         datefmt="%Y-%m-%d %I:%M:%S %p")
_sh = logging.StreamHandler()
_sh.setFormatter(_fmt)
log.addHandler(_sh)
try:
    _fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    _fh.setFormatter(_fmt)
    log.addHandler(_fh)
except Exception:
    pass

# =============================================================================
# HELPERS (from Part 8 + new)
# =============================================================================


from fra_bot.core.helpers import (
    _apply_alias,
    _approx_next_funding_ms,
    _base_from_symbol,
    _countdown_str,
    _extract_list_of_dicts_any_shape,
    _fmt_hhmmss,
    _http_get_json,
    _http_post_json,
    _now_ms,
    _parse_percent_or_decimal_to_decimal,
    _safe_float,
    _safe_int,
    _should_keep_base,
)

# =============================================================================
# TELEGRAM NOTIFICATIONS
# =============================================================================

from fra_bot.notifications.telegram import (
    notify_position_closed,
    notify_position_opened,
    notify_trade_failed,
    send_telegram,
)

# =============================================================================
# CSV TRADE LOG
# =============================================================================

from fra_bot.reporting.trade_csv import (
    _ensure_csv_header,
    log_trade_to_csv,
)

# =============================================================================
# POSITION TRACKING
# =============================================================================

from fra_bot.trading.position_store import (
    _pos_key,
    _positions,
    add_position,
    count_positions,
    count_positions_for_exchange,
    get_all_positions,
    has_position,
    remove_position,
)

# =============================================================================
# WALLET BALANCE TRACKING
# =============================================================================

from fra_bot.trading.wallet import (
    fetch_wallet_balances,
    init_wallet_tracking,
    print_wallet_balances,
)

# =============================================================================
# DATA FETCHERS (8 exchanges)
# =============================================================================

from fra_bot.fetchers.all_fetchers import (
    FETCH_JOBS,
    _ALL_FETCH_JOBS,
    fetch_all_exchanges,
)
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

# =============================================================================
# OPPORTUNITY FINDER
# =============================================================================

from fra_bot.core.opportunities import find_best_fr_opportunities

# =============================================================================
# CCXT EXCHANGE SETUP / ORDER EXECUTION
# =============================================================================

from fra_bot.trading.exchange_factory import (
    _exchange_instances,
    _to_ccxt_symbol,
    create_exchange_instance,
    init_all_exchanges,
)
from fra_bot.trading.orders import (
    execute_futures_market_entry,
    execute_futures_market_exit,
)

# =============================================================================
# ORDER BOOK SLIPPAGE / PROFITABILITY
# =============================================================================

from fra_bot.risk.slippage import (
    _walk_book,
    build_profitability_metrics,
    check_profitability,
    estimate_slippage,
)

# =============================================================================
# PRECISION TIMING
# =============================================================================

from fra_bot.core.timing import _precision_wait

# =============================================================================
# SINGLE-LEG FRA OPEN / CLOSE
# =============================================================================

def open_single_leg(opportunity: dict) -> bool:
    """
    Open a single-leg FRA position.
    FR > 0 → SHORT (receive from longs)
    FR < 0 → LONG (receive from shorts)
    """
    symbol = opportunity["symbol"]
    exchange = opportunity["exchange"]
    side = opportunity["side"]
    rate_pct = opportunity["rate_pct"]
    side_label = "SHORT" if side == "sell" else "LONG"

    if has_position(symbol, exchange):
        log.info(
            f"[FRA] Already have position in {symbol} on {exchange}, skipping")
        return False
    max_pos = _xcfg(exchange, "max_positions")
    if count_positions_for_exchange(exchange) >= max_pos:
        log.info(f"[FRA] Max positions ({max_pos}) reached on {exchange}, "
                 f"skipping {symbol}")
        return False

    # Volume check - skip if below exchange's minimum threshold
    vol_24h = opportunity.get("volume_usdt_24h", 0) or 0.0
    min_vol = _xcfg(exchange, "min_volume_usdt_24h")
    if min_vol > 0 and vol_24h < min_vol:
        log.info(f"[FRA] ⏭️ {symbol} on {exchange}: volume ${vol_24h:,.0f} < "
                 f"min ${min_vol:,.0f} — skipping")
        return False

    # Pre-trade balance check
    ex_inst = _exchange_instances.get(exchange)
    if not ex_inst:
        log.error(f"[FRA] No exchange instance for {exchange}")
        return False
    balance_before = 0.0
    try:
        bal = ex_inst.fetch_balance()
        usdt = bal.get("USDT", {})
        free = _safe_float(usdt.get("free")) or 0.0
        total = _safe_float(usdt.get("total")) or free
        balance_before = total
        margin_usdt = _xcfg(exchange, "margin_usdt")
        required = margin_usdt * 1.02
        if free < required:
            log.error(f"[FRA] Insufficient balance on {exchange}: "
                      f"${free:.2f} < ${required:.2f}")
            notify_trade_failed(symbol,
                                f"Insufficient balance on {exchange}: "
                                f"${free:.2f}",
                                "Pre-trade balance check", side=exchange)
            return False
    except Exception as e:
        log.warning(f"[FRA] Could not check {exchange} balance: {e}")

    # Dynamic order book sizing: find optimal position size
    leverage = _xcfg(exchange, "leverage")
    base_margin = _xcfg(exchange, "margin_usdt")
    max_margin = _xcfg(exchange, "max_position_usdt")
    # If max_position_usdt set and > base, try sizing down from max
    # Otherwise just use base_margin with normal profitability check
    margin_usdt = base_margin
    if max_margin > base_margin:
        # Start from max, reduce by $50 steps until profitable or below base
        test_margin = max_margin
        while test_margin >= base_margin:
            position_value = test_margin * leverage
            if check_profitability(exchange, symbol, side,
                                   rate_pct, position_value):
                margin_usdt = test_margin
                log.info(f"[FRA] ✅ Sized to ${margin_usdt:.0f} "
                         f"(max was ${max_margin:.0f}) for {symbol}")
                break
            log.info(f"[FRA] ${test_margin:.0f} too large for {symbol}, "
                     f"reducing...")
            test_margin -= 50.0
        else:
            # Loop ended without break - even base_margin failed
            log.warning(f"[FRA] ❌ {symbol} failed profitability check "
                        f"at all sizes — skipping")
            return False
    else:
        # No max set, just check base margin
        position_value = base_margin * leverage
        if not check_profitability(exchange, symbol, side,
                                   rate_pct, position_value):
            log.warning(
                f"[FRA] ❌ {symbol} failed profitability check — skipping")
            return False

    # Guard: cap margin to available balance (with 2% buffer for fees)
    if balance_before > 0 and margin_usdt > balance_before * 0.98:
        capped = int(balance_before * 0.98)
        if capped >= base_margin:
            log.info(f"[FRA] ⚠️ Margin capped ${margin_usdt:.0f} → "
                     f"${capped:.0f} (balance: ${balance_before:.2f})")
            margin_usdt = capped
        else:
            log.error(f"[FRA] Balance ${balance_before:.2f} too low for "
                      f"min margin ${base_margin:.0f} on {exchange}")
            return False

    position_value = margin_usdt * leverage
    risk_metrics = None
    if _xcfg(exchange, "orderbook_check"):
        risk_metrics = build_profitability_metrics(
            exchange, symbol, side, rate_pct, position_value)

    log.info(f"[FRA] Opening {symbol}: {side_label} on {exchange} "
             f"(FR={rate_pct:+.4f}%, margin=${margin_usdt:.0f})")

    # Place entry order with determined margin
    order = execute_futures_market_entry(
        exchange, symbol, side, margin_usdt)
    if not order:
        log.error(f"[FRA] ❌ {side_label} entry failed on {exchange}")
        notify_trade_failed(symbol, f"{side_label} entry failed",
                            "Futures entry", side=f"{side_label} {exchange}")
        return False

    qty = float(order.get("filled") or order.get("amount") or 0)
    price = float(order.get("average") or order.get("price") or 0)

    # Get contract size (e.g. KuCoin 1 contract = N tokens)
    ccxt_sym = _to_ccxt_symbol(symbol, exchange)
    try:
        mkt = ex_inst.market(ccxt_sym)
        contract_size = float(mkt.get("contractSize") or 1)
    except Exception:
        contract_size = 1.0

    # Verify fill: if price=0, the order may not have actually filled.
    # Re-fetch the order from exchange to confirm.
    if price <= 0 or qty <= 0:
        ccxt_sym = _to_ccxt_symbol(symbol, exchange)
        order_id = order.get("id")
        if order_id and ex_inst:
            try:
                time.sleep(0.5)
                fetched = ex_inst.fetch_order(order_id, ccxt_sym)
                status = (fetched.get("status") or "").lower()
                qty = float(fetched.get("filled") or 0)
                price = float(fetched.get("average")
                              or fetched.get("price") or 0)
                log.info(f"[FRA] Re-fetched order {order_id}: "
                         f"status={status}, qty={qty}, price={price}")
                if status in ("canceled", "cancelled", "expired", "rejected"):
                    log.error(f"[FRA] ❌ Order was {status} — not filled!")
                    notify_trade_failed(
                        symbol, f"Order {status} on {exchange}",
                        "Fill verification", side=f"{side_label} {exchange}")
                    return False
            except Exception as e:
                log.warning(f"[FRA] Could not re-fetch order: {e}")

    # Safety: if still no valid fill data, use fallback from ticker
    if qty <= 0 or price <= 0:
        ccxt_sym = _to_ccxt_symbol(symbol, exchange)
        fallback_price = price or 1.0
        try:
            ticker = ex_inst.fetch_ticker(ccxt_sym)
            fallback_price = (ticker.get("last") or ticker.get("ask")
                              or ticker.get("bid") or fallback_price)
        except Exception:
            pass
        if price <= 0:
            price = fallback_price
        if qty <= 0:
            qty = float(ex_inst.amount_to_precision(
                ccxt_sym,
                (margin_usdt * _xcfg(exchange, "leverage"))
                / (price * contract_size)))
        log.warning(f"[FRA] Fill details incomplete, using fallback "
                    f"qty={qty} price={price}")

    # Extract entry fee from order
    entry_fee = 0.0
    fee_info = order.get("fee")
    if fee_info and isinstance(fee_info, dict):
        entry_fee = abs(float(fee_info.get("cost") or 0))
    elif order.get("fees"):
        for f in order["fees"]:
            entry_fee += abs(float(f.get("cost") or 0))

    log.info(f"[FRA] {side_label} filled: {qty} @ ${price:.6f} "
             f"on {exchange} (fee=${entry_fee:.4f})")

    # Actual position value = qty (contracts) × contractSize × price
    actual_margin = qty * contract_size * price

    # Track position
    position_info = {
        "exchange": exchange,
        "side": side,
        "qty": qty,
        "price": price,
        "contract_size": contract_size,
        "rate_pct": rate_pct,
        "entry_time": datetime.now().isoformat(),
        "margin_usdt": actual_margin,
        "next_funding_ms": opportunity["next_funding_ms"],
        "balance_before": balance_before,
        "entry_fee": entry_fee,
        "volume_usdt_24h": opportunity.get("volume_usdt_24h", 0.0),
        "risk_metrics": risk_metrics or {},
    }
    add_position(symbol, exchange, position_info)

    # Notifications and logging
    notify_position_opened(symbol, exchange, side, rate_pct,
                           price, qty, actual_margin,
                           balance_before=balance_before,
                           volume_usdt_24h=opportunity.get(
                               "volume_usdt_24h", 0.0))
    log_trade_to_csv("OPEN", symbol, short_exchange=exchange,
                     margin_usdt=actual_margin,
                     leverage=_xcfg(exchange, "leverage"),
                     short_qty=qty,
                     exchange=exchange,
                     side=side_label,
                     rate_pct=rate_pct,
                     abs_rate_pct=abs(rate_pct),
                     interval_s=opportunity.get("interval_s"),
                     next_funding_ms=opportunity.get("next_funding_ms"),
                     volume_usdt_24h=opportunity.get(
                         "volume_usdt_24h", 0.0),
                     qty=qty,
                     entry_price=price,
                     contract_size=contract_size,
                     entry_fee=entry_fee,
                     expected_fr_gain_usdt=(
                         (risk_metrics or {}).get(
                             "expected_fr_gain_usdt")),
                     entry_slippage_pct=(
                         (risk_metrics or {}).get("slippage_pct")),
                     exit_slippage_pct=(
                         (risk_metrics or {}).get("exit_slippage_pct")),
                     total_slippage_pct=(
                         (risk_metrics or {}).get("total_slippage_pct")),
                     orderbook_filled_pct=(
                         (risk_metrics or {}).get("filled_pct")),
                     estimated_fee_usdt=(
                         (risk_metrics or {}).get("fee_usdt")),
                     estimated_total_cost_usdt=(
                         (risk_metrics or {}).get(
                             "estimated_total_cost_usdt")),
                     estimated_net_usdt=(
                         (risk_metrics or {}).get("estimated_net_usdt")),
                     profit_ratio=(
                         (risk_metrics or {}).get("profit_ratio")),
                     balance_before=balance_before,
                     reason="opened",
                     notes=f"{side_label} FR={rate_pct:+.4f}%")
    log.info(f"[FRA] ✅ {symbol} {side_label} OPENED on {exchange} "
             f"(qty={qty}, FR={rate_pct:+.4f}%)")
    return True


def close_single_leg(symbol: str, exchange: str,
                     reason: str = "FR collected") -> bool:
    """
    Close a single-leg FRA position immediately.
    """
    key = _pos_key(symbol, exchange)
    pos = _positions.get(key)
    if not pos:
        log.warning(f"[FRA] No position found for {symbol} on {exchange}")
        return False

    exchange = pos["exchange"]
    side = pos["side"]
    qty = pos["qty"]
    entry_price = pos["price"]
    rate_pct = pos["rate_pct"]
    balance_before = pos.get("balance_before", 0.0)
    margin_usdt = pos.get("margin_usdt", 0.0)
    volume_usdt_24h = pos.get("volume_usdt_24h", 0.0)
    # To close: opposite side
    close_side = "buy" if side == "sell" else "sell"
    side_label = "SHORT" if side == "sell" else "LONG"

    log.info(f"[FRA] Closing {symbol} {side_label} on {exchange}: {reason}")

    # Try up to 3 times to FULLY close the position
    close_order = None
    remaining_qty = qty
    for attempt in range(1, 4):
        close_order = execute_futures_market_exit(
            exchange, symbol, close_side, remaining_qty)
        if close_order:
            # Check if FULLY closed or partial fill
            time.sleep(0.5)
            ex_inst = _exchange_instances.get(exchange)
            if ex_inst:
                try:
                    ccxt_sym = _to_ccxt_symbol(symbol, exchange)
                    positions = ex_inst.fetch_positions([ccxt_sym])
                    holding_side = "short" if side.lower() == "sell" else "long"
                    leftover = 0.0
                    for p in positions:
                        p_side = (p.get("side") or "").lower()
                        if p_side and p_side != holding_side:
                            continue
                        raw = p.get("contracts")
                        if raw is not None:
                            leftover = abs(float(raw))
                    if leftover == 0:
                        break  # Fully closed
                    log.warning(f"[FRA] ⚠️ Partial close on {exchange}: "
                                f"{remaining_qty - leftover:.4f} filled, "
                                f"{leftover:.4f} remaining — retrying")
                    remaining_qty = leftover
                    continue
                except Exception:
                    break  # Can't verify, assume success
            else:
                break
        else:
            log.error(f"[FRA] ❌ Close attempt {attempt}/3 failed for "
                      f"{side_label} on {exchange}!")
            if attempt < 3:
                time.sleep(1.0)
                # Before retrying, check if the position is actually closed
                # (Bybit often fills the order but reports filled=0)
                ex_inst = _exchange_instances.get(exchange)
                if ex_inst:
                    try:
                        ccxt_sym = _to_ccxt_symbol(symbol, exchange)
                        positions = ex_inst.fetch_positions([ccxt_sym])
                        holding_side = "short" if side.lower() == "sell" else "long"
                        still_open = False
                        for p in positions:
                            p_side = (p.get("side") or "").lower()
                            if p_side and p_side != holding_side:
                                continue
                            raw = p.get("contracts")
                            if raw is not None and abs(float(raw)) > 0:
                                still_open = True
                                break
                        if not still_open:
                            log.info(f"[FRA] ✅ Position actually closed "
                                     f"on {exchange} (API was slow to report)")
                            close_order = {"id": "verified_closed",
                                           "filled": qty, "status": "closed"}
                            break
                    except Exception:
                        pass

    if not close_order:
        log.error(f"[FRA] ❌ All 3 close attempts failed! "
                  f"Position may still be open on {exchange}.")
        send_telegram(
            f"🚨 <b>CLOSE FAILED</b>\n"
            f"Coin: {symbol}\n"
            f"{side_label} on {exchange} qty={qty}\n"
            f"⚠️ Position may still be open! Check manually.")
        remove_position(symbol, exchange)
        return False

    # Verify position is actually closed on the exchange
    ex_inst = _exchange_instances.get(exchange)
    if ex_inst:
        try:
            time.sleep(0.5)
            ccxt_sym = _to_ccxt_symbol(symbol, exchange)
            positions = ex_inst.fetch_positions([ccxt_sym])
            # holding_side is "long"/"short" — matches what exchanges return.
            # side is "buy"/"sell" (order direction) — does NOT match.
            holding_side = "long" if side == "buy" else "short"
            for p in positions:
                # In hedge mode, fetch_positions returns BOTH long and
                # short entries. Only check the side we just closed.
                p_side = (p.get("side") or "").lower()
                if p_side and p_side != holding_side:
                    continue  # skip the other side
                # Use explicit None check — 0 is falsy in Python,
                # so "contracts or contractSize" would wrongly fall
                # through to contractSize when position is closed (0).
                raw_contracts = p.get("contracts")
                if raw_contracts is not None:
                    pos_qty = abs(float(raw_contracts))
                else:
                    pos_qty = 0.0
                if pos_qty > 0:
                    log.error(f"[FRA] ❌ Position still open after close "
                              f"order! qty={pos_qty} on {exchange}. "
                              f"Retrying close...")
                    # One more emergency close attempt
                    close_order = execute_futures_market_exit(
                        exchange, symbol, close_side, pos_qty)
                    if not close_order:
                        send_telegram(
                            f"🚨 <b>CLOSE FAILED (VERIFIED)</b>\n"
                            f"Coin: {symbol}\n"
                            f"{side_label} on {exchange} "
                            f"qty still open={pos_qty}\n"
                            f"⚠️ Position CONFIRMED still open! "
                            f"Close manually NOW!")
                        remove_position(symbol, exchange)
                        return False
                    else:
                        log.info(f"[FRA] ✅ Emergency close "
                                 f"succeeded on {exchange}")
        except Exception as e:
            log.warning(f"[FRA] Position verification failed: {e}")

    # Extract close price and fee from order
    close_price = float(close_order.get("average") or
                        close_order.get("price") or 0)
    close_fee = 0.0
    fee_info = close_order.get("fee")
    if fee_info and isinstance(fee_info, dict):
        close_fee = abs(float(fee_info.get("cost") or 0))
    elif close_order.get("fees"):
        for f in close_order["fees"]:
            close_fee += abs(float(f.get("cost") or 0))

    entry_fee = pos.get("entry_fee", 0.0)
    total_fees = entry_fee + close_fee

    # Try to fetch actual funding payment from exchange
    actual_fr_payment = None
    ex_inst = _exchange_instances.get(exchange)
    if ex_inst:
        try:
            ccxt_sym = _to_ccxt_symbol(symbol, exchange)
            # fetch_funding_history returns recent funding payments
            funding_hist = ex_inst.fetch_funding_history(
                symbol=ccxt_sym, limit=5)
            if funding_hist:
                # Find the most recent funding entry
                for fh in reversed(funding_hist):
                    amount = float(fh.get("amount") or 0)
                    if amount != 0:
                        actual_fr_payment = amount
                        break
        except Exception as e:
            log.warning(f"[FRA] Could not fetch funding history: {e}")

    # Fetch balance AFTER trade to compute net result
    balance_after = 0.0
    if ex_inst:
        try:
            # Wait for FR settlement before checking balance
            time.sleep(5.0)
            bal = ex_inst.fetch_balance()
            usdt = bal.get("USDT", {})
            balance_after = _safe_float(usdt.get("total")) or (
                _safe_float(usdt.get("free")) or 0.0)
        except Exception as e:
            log.warning(f"[FRA] Could not fetch balance after close: {e}")

    # Compute trade details (account for contract size)
    contract_size = pos.get("contract_size", 1.0)
    position_value = qty * contract_size * entry_price
    # Closed PnL (price movement during hold)
    if side == "sell":  # SHORT
        closed_pnl = (entry_price - close_price) * qty * contract_size
        price_move_pct = (
            (entry_price - close_price) / entry_price * 100.0
            if entry_price > 0 else 0.0)
    else:  # LONG
        closed_pnl = (close_price - entry_price) * qty * contract_size
        price_move_pct = (
            (close_price - entry_price) / entry_price * 100.0
            if entry_price > 0 else 0.0)
    # FR gain: use actual if available, else estimate
    if actual_fr_payment is not None:
        fr_gain = abs(actual_fr_payment)
        fr_source = "actual"
        magnitude = (fr_gain / position_value *
                     100) if position_value > 0 else abs(rate_pct)
        # LONG + received (+) = negative FR rate; SHORT + received (+) = positive FR rate
        if side == "sell":
            display_fr_pct = magnitude if actual_fr_payment >= 0 else -magnitude
        else:
            display_fr_pct = -magnitude if actual_fr_payment >= 0 else magnitude
    else:
        fr_gain = abs(rate_pct / 100.0) * position_value
        fr_source = "est"
        display_fr_pct = rate_pct
    # Net result from balance
    net_result = balance_after - balance_before if balance_before > 0 else 0.0
    risk_metrics = pos.get("risk_metrics", {}) or {}

    remove_position(symbol, exchange)
    notify_position_closed(symbol, exchange, side, reason,
                           balance_before=balance_before,
                           balance_after=balance_after,
                           entry_price=entry_price,
                           close_price=close_price,
                           qty=qty,
                           closed_pnl=closed_pnl,
                           fr_gain=fr_gain,
                           fr_source=fr_source,
                           rate_pct=display_fr_pct,
                           total_fees=total_fees,
                           entry_fee=entry_fee,
                           close_fee=close_fee,
                           net_result=net_result,
                           margin_usdt=margin_usdt,
                           volume_usdt_24h=volume_usdt_24h)
    log_trade_to_csv("CLOSE", symbol, short_exchange=exchange,
                     short_qty=qty,
                     exchange=exchange,
                     side=side_label,
                     rate_pct=display_fr_pct,
                     abs_rate_pct=abs(display_fr_pct),
                     next_funding_ms=pos.get("next_funding_ms"),
                     volume_usdt_24h=volume_usdt_24h,
                     margin_usdt=margin_usdt,
                     leverage=_xcfg(exchange, "leverage"),
                     qty=qty,
                     entry_price=entry_price,
                     close_price=close_price,
                     contract_size=contract_size,
                     entry_fee=entry_fee,
                     close_fee=close_fee,
                     total_fees=total_fees,
                     expected_fr_gain_usdt=risk_metrics.get(
                         "expected_fr_gain_usdt"),
                     actual_fr_payment_usdt=actual_fr_payment,
                     fr_gain_usdt=fr_gain,
                     fr_source=fr_source,
                     closed_pnl_usdt=closed_pnl,
                     net_pnl_usdt=net_result,
                     balance_before=balance_before,
                     balance_after=balance_after,
                     price_move_pct=price_move_pct,
                     entry_slippage_pct=risk_metrics.get("slippage_pct"),
                     exit_slippage_pct=risk_metrics.get(
                         "exit_slippage_pct"),
                     total_slippage_pct=risk_metrics.get(
                         "total_slippage_pct"),
                     orderbook_filled_pct=risk_metrics.get("filled_pct"),
                     estimated_fee_usdt=risk_metrics.get("fee_usdt"),
                     estimated_total_cost_usdt=risk_metrics.get(
                         "estimated_total_cost_usdt"),
                     estimated_net_usdt=risk_metrics.get(
                         "estimated_net_usdt"),
                     profit_ratio=risk_metrics.get("profit_ratio"),
                     reason=reason,
                     notes=f"close_{side_label} net=${net_result:+.4f}")
    log.info(f"[FRA] ✅ {symbol} {side_label} CLOSED on {exchange} "
             f"({reason}) | Net: ${net_result:+.4f}")
    return True


# =============================================================================
# DISPLAY HELPERS
# =============================================================================

def print_scan_result(opportunities: list, total_symbols: int):
    """Print scan results showing single-leg FR opportunities."""
    log.info("=" * 62)
    log.info(f"  🔥 Single-Leg FRA Bot Scan  |  "
             f"{datetime.now().strftime('%Y-%m-%d %I:%M:%S %p')}")
    log.info(f"  Mode: {'🟡 DRY RUN' if DRY_RUN else '🔴 LIVE TRADING'}")
    log.info(f"  Trading exchanges: {', '.join(TRADEABLE_EXCHANGES)}")
    log.info(f"  Open positions: {count_positions()} "
             f"({', '.join(f'{ex}:{count_positions_for_exchange(ex)}' for ex in TRADEABLE_EXCHANGES if count_positions_for_exchange(ex) > 0) or 'none'})")
    log.info(f"  FR opportunities: {len(opportunities)}")
    log.info("=" * 62)
    for opp in opportunities[:20]:
        sym = opp["symbol"]
        rate = opp["rate_pct"]
        ex = opp["exchange"]
        side_label = "SHORT" if opp["side"] == "sell" else "LONG"
        secs = opp.get("seconds_until", 0)
        if secs > 3600:
            time_str = f"(in {int(secs/3600)}h{int((secs%3600)/60)}m)"
        elif secs > 60:
            time_str = f"(in {int(secs/60)}m{int(secs%60)}s)"
        else:
            time_str = f"(in {int(secs)}s)"
        expected_earn = abs(rate / 100.0) * _xcfg(ex, "margin_usdt")
        log.info(f"  🔥 {sym:16s} FR={rate:+.4f}% → {side_label} on "
                 f"{ex} {time_str}  ~${expected_earn:.4f}")


def print_heartbeat():
    """Print status while waiting for next scan."""
    now = datetime.now()
    log.info(f"💓 [{now.strftime('%I:%M:%S %p')}] "
             f"Positions: {count_positions()} | "
             f"Trading on: {', '.join(TRADEABLE_EXCHANGES)}")


# =============================================================================
# MAIN LOOP
# =============================================================================

def signal_handler(sig, frame):
    print("\n\n⛔️一给我里Giao Giao⛔️")
    os._exit(0)


def main():
    signal.signal(signal.SIGINT, signal_handler)

    log.info("=" * 68)
    log.info("  🔥 Single-Leg Funding Rate Arbitrage Bot — Part 10")
    log.info("=" * 68)
    log.info(f"  Mode           : "
             f"{'DRY RUN (no real orders)' if DRY_RUN else '🔴 LIVE TRADING'}")
    log.info(f"  Scan starts at : XX:{SCAN_START_MMSS} each hour")
    log.info(f"  Scan interval  : {CHECK_EVERY_SECONDS}s")
    log.info(f"  Trading on     : {', '.join(TRADEABLE_EXCHANGES)}")
    log.info(f"  Data from      : {', '.join(FETCH_JOBS.keys())}")
    log.info(f"  {'─'*60}")
    for ex_name in TRADEABLE_EXCHANGES:
        c = EXCHANGE_CONFIG.get(ex_name, {})
        fr_exit = "FR poll" if _xcfg(
            ex_name, "fr_poll_exit") else f"delay {_xcfg(ex_name, 'exit_delay')}s"
        ob = "ON" if _xcfg(ex_name, "orderbook_check") else "OFF"
        min_vol = _xcfg(ex_name, 'min_volume_usdt_24h')
        min_vol_str = f"{min_vol/1_000_000:.0f}M" if min_vol >= 1_000_000 else (
            f"{min_vol/1000:.0f}K" if min_vol > 0 else "OFF")
        max_pos_usd = _xcfg(ex_name, 'max_position_usdt')
        max_pos_str = f"${max_pos_usd:.0f}" if max_pos_usd > 0 else "fixed"
        max_slots = _xcfg(ex_name, 'max_positions')
        log.info(f"  [{ex_name:8s}] ${_xcfg(ex_name, 'margin_usdt'):.0f} "
                 f"x{_xcfg(ex_name, 'leverage')} | "
                 f"FR>={_xcfg(ex_name, 'min_fr_pct'):.1f}% | "
                 f"entry T-{_xcfg(ex_name, 'entry_seconds_before')}s | "
                 f"exit: {fr_exit} | OB: {ob} | "
                 f"vol>={min_vol_str} | maxpos={max_pos_str} | slots={max_slots}")
    log.info("=" * 68)

    # Initialize exchange instances
    instances = init_all_exchanges()
    if not instances:
        log.error("No exchange instances created! Check API keys.")
        return
    log.info(f"[STARTUP] {len(instances)} exchange(s) initialized: "
             f"{', '.join(instances.keys())}")

    # Auth check
    for ex_name, ex_inst in instances.items():
        try:
            bal = ex_inst.fetch_balance()
            usdt = bal.get("USDT", {})
            free = _safe_float(usdt.get("free")) or 0.0
            log.info(f"[AUTH] ✅ {ex_name} authenticated — "
                     f"USDT balance: ${free:.2f}")
        except Exception as e:
            log.error(f"[AUTH] ❌ {ex_name} failed: {e}")
            log.error(f"  Check your API keys for {ex_name}!")

    # Init wallet tracking
    init_wallet_tracking(instances)

    log.info("\n🚀 Single-Leg FRA Bot started!")
    log.info("   Strategy: Open at T-entry_seconds, collect FR, "
             "close after FR confirmed (per exchange)")
    log.info("   (Press Ctrl+C to stop)\n")

    last_heartbeat = time.time()

    def _seconds_until_scan_start() -> float:
        """Calculate seconds until the configured scan start time (MM:SS).
        Returns 0 if already within the scan window."""
        parts = SCAN_START_MMSS.strip().split(":")
        target_min = int(parts[0])
        target_sec = int(parts[1]) if len(parts) > 1 else 0
        if target_min == 0 and target_sec == 0:
            return 0  # "00:00" means scan all the time
        now = datetime.now()
        current_total = now.minute * 60 + now.second
        target_total = target_min * 60 + target_sec
        if current_total >= target_total:
            return 0  # Already in scan window
        return target_total - current_total

    _no_trade_tg_sent = False  # only send "no trades" Telegram once per hour

    while True:
        # --- Idle until scan window opens (skip if position is open) ---
        if count_positions() == 0:
            wait_s = _seconds_until_scan_start()
            if wait_s > 0:
                _no_trade_tg_sent = False  # reset for next hour
                scan_time_str = SCAN_START_MMSS
                wake_at = (datetime.now() + timedelta(seconds=wait_s)
                           ).strftime('%I:%M:%S %p')
                log.info(f"\n💤 Idle — scan window starts at XX:{scan_time_str}"
                         f"  (waking at {wake_at}, {wait_s:.0f}s)")
                time.sleep(wait_s)
                continue

        log.info(f"\n{'🟠'*2}{'─'*24} SCAN {'─'*24}{'🟠'*2}")

        # Fetch data from all 10 exchanges
        all_results, errors = fetch_all_exchanges()
        for ex_name in FETCH_JOBS.keys():
            count = len(all_results.get(ex_name, {}))
            log.info(f"[DATA] [{ex_name}] {count} symbols")
        for ex_name, err_msg in errors.items():
            log.warning(f"[DATA] ❌ {ex_name}: {err_msg}")

        # Find best single-leg FR opportunities
        opportunities, volume_skipped = find_best_fr_opportunities(all_results)

        # Display results
        total_syms = sum(len(v) for v in all_results.values())
        print_scan_result(opportunities, total_syms)

        # Log volume-skipped (Telegram sent later, combined)
        if volume_skipped:
            log.info(f"[SCAN] ⏭️ {len(volume_skipped)} opportunity(ies) "
                     f"skipped due to low 24h volume")

        # === Trade execution: find best opportunity PER EXCHANGE ===
        # Group: for each enabled exchange that has room, pick its best opp
        # exchange -> list of opps (up to max_positions)
        per_exchange_best = {}
        for opp in opportunities:
            ex = opp["exchange"]
            already_open = count_positions_for_exchange(ex)
            collected = len(per_exchange_best.get(ex, []))
            if already_open + collected >= _xcfg(ex, "max_positions"):
                continue
            if has_position(opp["symbol"], ex):
                continue
            if ex not in per_exchange_best:
                per_exchange_best[ex] = []
            per_exchange_best[ex].append(opp)

        # --- Single combined Telegram: once per scan window ---
        if not _no_trade_tg_sent:
            _send_scan_tg = False
            _upcoming_opps = []

            if not per_exchange_best and not opportunities:
                # Case 1: No opportunities at all
                _no_trade_tg_sent = True
                _send_scan_tg = True
            elif per_exchange_best:
                # Case 2: Opportunities exist — only notify if not yet imminent
                _all_opps = [o for opps in per_exchange_best.values()
                             for o in opps]
                _soonest_ms = min(o["next_funding_ms"] for o in _all_opps)
                _soonest_s = (_soonest_ms - _now_ms()) / 1000.0
                if _soonest_s > PREPARE_SECONDS_BEFORE:
                    _no_trade_tg_sent = True
                    _send_scan_tg = True
                    _upcoming_opps = sorted(_all_opps,
                                            key=lambda x: -x["abs_rate_pct"])

            if _send_scan_tg:
                now_str = datetime.now().strftime('%I:%M %p, %b %d').lstrip('0')
                parts = []

                parts.append(f"🔍 <b>No FRA Trade This Scan</b>  |  {now_str}\n"
                             f"📊 {total_syms:,} symbols • "
                             f"{len(TRADEABLE_EXCHANGES)} exchanges")

                if volume_skipped:
                    skip_lines = []
                    for sk in volume_skipped[:5]:
                        s = "SHORT" if sk["side"] == "sell" else "LONG"
                        vol_m = sk["volume_usdt_24h"] / 1_000_000
                        min_m = sk["min_volume_usdt_24h"] / 1_000_000
                        skip_lines.append(
                            f"  {sk['symbol']}  {s} @ {sk['exchange']}\n"
                            f"    FR: {sk['rate_pct']:+.2f}% | "
                            f"Vol: ${vol_m:.1f}M (min ${min_m:.1f}M)")
                    extra = (f"\n  ...and {len(volume_skipped) - 5} more"
                             if len(volume_skipped) > 5 else "")
                    parts.append(
                        f"\n⏭️ <b>Skipped — Low Volume</b> "
                        f"({len(volume_skipped)})\n"
                        + "\n".join(skip_lines) + extra)

                if _upcoming_opps:
                    fund_groups = {}
                    for opp in _upcoming_opps:
                        bucket = round(opp["next_funding_ms"] / 60000) * 60000
                        if bucket not in fund_groups:
                            fund_groups[bucket] = []
                        fund_groups[bucket].append(opp)
                    up_sections = []
                    for bucket_ms in sorted(fund_groups.keys()):
                        secs_away = (bucket_ms - _now_ms()) / 1000.0
                        h = int(secs_away // 3600)
                        m = int((secs_away % 3600) // 60)
                        time_away = f"{h}h {m}m" if h > 0 else f"{m}m"
                        fund_time = (datetime.fromtimestamp(bucket_ms / 1000)
                                     .strftime('%I:%M %p').lstrip('0'))
                        group_lines = [
                            f"  Funds at {fund_time} (in {time_away})"]
                        for opp in fund_groups[bucket_ms]:
                            s = "SHORT" if opp["side"] == "sell" else "LONG"
                            vol_m = opp.get("volume_usdt_24h", 0) / 1_000_000
                            group_lines.append(
                                f"  {opp['symbol']}  {s} @ {opp['exchange']}\n"
                                f"    FR: {opp['rate_pct']:+.2f}% | "
                                f"Vol: ${vol_m:.1f}M")
                        up_sections.append("\n".join(group_lines))
                    parts.append(
                        f"\n⏰ <b>Upcoming</b> — "
                        f"{len(_upcoming_opps)} opportunit"
                        f"{'y' if len(_upcoming_opps) == 1 else 'ies'}\n"
                        + "\n\n".join(up_sections))
                elif not volume_skipped:
                    parts.append("\nNo opportunities met the criteria.")

                send_telegram("\n".join(parts))
                if _upcoming_opps:
                    log.info("[SCAN] 📨 Sent upcoming FRA Telegram")
                else:
                    log.info("[SCAN] 🥲 No FRA opportunities found this scan")

        if per_exchange_best:
            # Find the soonest funding time across all selected opportunities
            _all_selected = [o for opps in per_exchange_best.values()
                             for o in opps]
            soonest_ms = min(o["next_funding_ms"] for o in _all_selected)
            seconds_until = (soonest_ms - _now_ms()) / 1000.0

            prepare_window_s = PREPARE_SECONDS_BEFORE

            # Filter: only consider exchanges whose funding
            # is within the prepare window (imminent).
            now_ms = _now_ms()
            imminent = {}
            for ex, opps in per_exchange_best.items():
                imm = [o for o in opps
                       if (o["next_funding_ms"] - now_ms) / 1000.0
                       <= prepare_window_s]
                if imm:
                    imminent[ex] = imm

            if seconds_until <= prepare_window_s and imminent:
                # =================================================
                # 🔒 LOCK-IN STAGE — no more scanning
                # =================================================
                soonest_ms = min(
                    o["next_funding_ms"]
                    for opps in imminent.values()
                    for o in opps)
                funding_time_str = datetime.fromtimestamp(
                    soonest_ms / 1000).strftime('%H:%M:%S')
                log.info(f"\n{'🔒'*2} LOCKED IN: "
                         f"{len(imminent)} exchange(s)")
                for ex, opps in imminent.items():
                    for opp in opps:
                        s = "SHORT" if opp["side"] == "sell" else "LONG"
                        log.info(f"  [{ex}] {opp['symbol']} {s} "
                                 f"FR={opp['rate_pct']:+.4f}%")
                log.info(f"  Funding at {funding_time_str} "
                         f"({(soonest_ms - now_ms)/1000:.0f}s away)")

                # --- Pre-trade checks per exchange ---
                ready_exchanges = {}  # exchange -> list of opps
                for ex, opps in imminent.items():
                    ex_inst = _exchange_instances.get(ex)
                    if not ex_inst:
                        continue
                    # Balance check: need enough for all opps on this exchange
                    try:
                        bal = ex_inst.fetch_balance()
                        usdt = bal.get("USDT", {})
                        free = _safe_float(usdt.get("free")) or 0.0
                        total = _safe_float(usdt.get("total")) or free
                        if total > 0 and not free:
                            free = total - (_safe_float(
                                usdt.get("used")) or 0.0)
                        margin_usdt = _xcfg(ex, "margin_usdt")
                        required = margin_usdt * 1.02 * len(opps)
                        if free >= required:
                            log.info(f"  ✅ [{ex}] Balance: ${free:.2f} "
                                     f"(need ${required:.2f} "
                                     f"for {len(opps)} trade(s))")
                        else:
                            log.error(f"  ❌ [{ex}] Balance: ${free:.2f} "
                                      f"< ${required:.2f} required "
                                      f"for {len(opps)} trade(s)!")
                            syms = ", ".join(o["symbol"] for o in opps)
                            send_telegram(
                                f"⚠️ <b>INSUFFICIENT BALANCE</b>\n"
                                f"{syms} on {ex}\n"
                                f"Balance: ${free:.2f} "
                                f"(need ${required:.2f})")
                            continue
                    except Exception as e:
                        log.warning(f"  ⚠️ [{ex}] Balance check failed: {e}")

                    # Order book check (informational, per opp)
                    if _xcfg(ex, "orderbook_check"):
                        pv = _xcfg(ex, "margin_usdt") * _xcfg(ex, "leverage")
                        for opp in opps:
                            slip = estimate_slippage(
                                ex, opp["symbol"], opp["side"], pv)
                            if slip:
                                fr_gain = abs(opp["rate_pct"] / 100.0) * pv
                                net = fr_gain - slip["total_cost_usdt"]
                                log.info(
                                    f"  📊 [{ex}] {opp['symbol']} "
                                    f"Entry slip: "
                                    f"{slip['slippage_pct']:.4f}% | "
                                    f"Exit slip: "
                                    f"{slip.get('exit_slippage_pct', 0):.4f}%"
                                    f" | Net: ${net:+.4f}")

                    ready_exchanges[ex] = opps

                if not ready_exchanges:
                    log.error("[TRADE] ❌ No exchanges passed pre-checks")
                else:
                    # === PARALLEL ENTRY ===
                    for ex, opps in ready_exchanges.items():
                        eb = _xcfg(ex, "entry_seconds_before")
                        for opp in opps:
                            log.info(f"  ⏳ [{ex}] {opp['symbol']} "
                                     f"Will enter at T-{eb}s")
                    _total_trades = sum(
                        len(opps) for opps in ready_exchanges.values())
                    log.info(f"\n🚀 ENTERING {_total_trades} trade(s) across "
                             f"{len(ready_exchanges)} exchange(s) in parallel!")
                    entered = []  # list of (ex_name, sym) tuples

                    def _trade_lifecycle(ex_name, opportunity):
                        """Full lifecycle per exchange: wait → enter → exit.
                        Each exchange runs independently — no blocking others.
                        """
                        fund_ms = opportunity["next_funding_ms"]
                        sym = opportunity["symbol"]
                        eb = _xcfg(ex_name, "entry_seconds_before")
                        my_entry_ms = fund_ms - int(eb * 1000)
                        _precision_wait(my_entry_ms)

                        s = ("SHORT" if opportunity["side"] == "sell"
                             else "LONG")
                        log.info(f"  🚀 [{ex_name}] {sym} {s} (T-{eb}s)")
                        ok = open_single_leg(opportunity)
                        if not ok:
                            return ex_name, sym, False

                        # === EXIT PHASE (runs immediately in same thread) ===
                        pos = _positions.get(_pos_key(sym, ex_name))
                        if not pos:
                            return ex_name, sym, True

                        next_fund_ms = pos.get("next_funding_ms",
                                               fund_ms)
                        use_poll = _xcfg(ex_name, "fr_poll_exit")
                        exit_delay = _xcfg(ex_name, "exit_delay")
                        poll_timeout = _xcfg(ex_name, "fr_poll_timeout")
                        ex_inst = _exchange_instances.get(ex_name)
                        ccxt_sym = _to_ccxt_symbol(sym, ex_name)

                        if not use_poll:
                            exit_ms = (next_fund_ms
                                       + int(exit_delay * 1000))
                            wait_ms = exit_ms - _now_ms()
                            if wait_ms > 0:
                                time.sleep(wait_ms / 1000.0)
                            log.info(f"  🔒 [{ex_name}] CLOSING "
                                     f"{sym} (fixed delay "
                                     f"+{exit_delay}s)")
                            close_single_leg(sym, ex_name,
                                             "FR collected")
                            return ex_name, sym, True

                        # fr_poll_exit=True: poll for FR then close
                        wait_ms = next_fund_ms - _now_ms()
                        if wait_ms > 0:
                            time.sleep(wait_ms / 1000.0)

                        deadline = time.time() + poll_timeout
                        fr_confirmed = False
                        poll_count = 0

                        log.info(f"  🔄 [{ex_name}] Polling FR "
                                 f"for {sym} (max {poll_timeout}s)")

                        while time.time() < deadline:
                            poll_count += 1
                            try:
                                fh = ex_inst.fetch_funding_history(
                                    symbol=ccxt_sym, limit=3)
                                if fh:
                                    for entry in fh:
                                        ts = entry.get("timestamp", 0)
                                        amt = float(
                                            entry.get("amount") or 0)
                                        if (amt != 0
                                                and ts >= next_fund_ms
                                                - 60000):
                                            log.info(
                                                f"  ✅ [{ex_name}] "
                                                f"FR confirmed after "
                                                f"{poll_count} polls:"
                                                f" ${amt:+.4f}")
                                            fr_confirmed = True
                                            break
                                if fr_confirmed:
                                    break
                            except Exception as e:
                                log.warning(
                                    f"  [{ex_name}] FR poll "
                                    f"err: {e}")
                            if time.time() >= deadline:
                                break
                            time.sleep(0.3)

                        if not fr_confirmed:
                            log.warning(
                                f"  ⚠️ [{ex_name}] FR not detected"
                                f" in {poll_timeout}s "
                                f"({poll_count} polls) — "
                                f"closing anyway")

                        log.info(f"  🔒 [{ex_name}] CLOSING {sym}")
                        close_single_leg(
                            sym, ex_name,
                            "FR collected" if fr_confirmed
                            else f"FR poll timeout ({poll_timeout}s)"
                        )

                        if not fr_confirmed:
                            send_telegram(
                                f"⚠️ <b>FR Poll Timeout</b>\n"
                                f"Coin: {sym}\n"
                                f"Exchange: {ex_name}\n"
                                f"FR was NOT detected after "
                                f"{poll_timeout}s "
                                f"({poll_count} polls).\n"
                                f"Trade already closed — check "
                                f"exchange to confirm FR was "
                                f"received.")

                        return ex_name, sym, True

                    with ThreadPoolExecutor(
                            max_workers=_total_trades) as pool:
                        futures = {}
                        for ex, opps in ready_exchanges.items():
                            for opp in opps:
                                fut = pool.submit(
                                    _trade_lifecycle, ex, opp)
                                futures[fut] = (ex, opp["symbol"])
                        for fut in as_completed(futures):
                            _fut_ex, _fut_sym = futures[fut]
                            try:
                                ex_name, sym, ok = fut.result()
                                if ok:
                                    entered.append((ex_name, sym))
                                else:
                                    log.error(f"  ❌ [{ex_name}] "
                                              f"Entry failed for {sym}")
                            except Exception as e:
                                log.error(f"  ❌ [{_fut_ex}] "
                                          f"Lifecycle exception: {e}")

                    if not entered:
                        log.error("[TRADE] ❌ All entries failed")
                    else:
                        log.info(f"  ✅ {len(entered)} trade(s) completed")

                        # === 20s SAFETY CHECK ===
                        # After all exits, wait 20s then verify every
                        # exchange's position is actually closed.
                        # If still open → attempt auto-close and notify.
                        # If cannot close → alert user immediately.
                        log.info("  🛡️ Running 20s safety check...")
                        time.sleep(20)
                        for ex_name, sym in entered:
                            ex_inst = _exchange_instances.get(ex_name)
                            if not ex_inst:
                                continue
                            try:
                                ccxt_sym = _to_ccxt_symbol(sym, ex_name)
                                positions = ex_inst.fetch_positions(
                                    [ccxt_sym])
                                for p in positions:
                                    raw = p.get("contracts")
                                    pq = abs(float(raw)) if (
                                        raw is not None) else 0.0
                                    if pq > 0:
                                        log.error(
                                            f"  🚨 [{ex_name}] {sym} "
                                            f"still open after 20s! "
                                            f"qty={pq} — auto-closing...")
                                        pos = _positions.get(
                                            _pos_key(sym, ex_name))
                                        if pos:
                                            sd = pos.get("side", "buy")
                                            cs = ("buy" if sd == "sell"
                                                  else "sell")
                                        else:
                                            ps = str(
                                                p.get("side") or ""
                                            ).lower()
                                            cs = ("buy" if ps == "short"
                                                  else "sell")
                                        co = execute_futures_market_exit(
                                            ex_name, sym, cs, pq)
                                        if co:
                                            log.info(
                                                f"  ✅ [{ex_name}] "
                                                f"Emergency close "
                                                f"succeeded for {sym}")
                                            if _pos_key(sym, ex_name) \
                                                    in _positions:
                                                remove_position(
                                                    sym, ex_name)
                                            send_telegram(
                                                f"⚠️ <b>ABNORMAL: "
                                                f"Unclosed Position "
                                                f"Found & Closed</b>\n"
                                                f"Coin: {sym}\n"
                                                f"Exchange: {ex_name}\n"
                                                f"Qty: {pq}\n"
                                                f"✅ Bot detected the "
                                                f"position was not "
                                                f"closed after 20s and "
                                                f"has closed it.")
                                        else:
                                            log.error(
                                                f"  ❌ [{ex_name}] "
                                                f"Emergency close FAILED"
                                                f" for {sym}!")
                                            send_telegram(
                                                f"🚨 <b>CRITICAL: Cannot"
                                                f" Close Position!</b>\n"
                                                f"Coin: {sym}\n"
                                                f"Exchange: {ex_name}\n"
                                                f"Qty: {pq}\n"
                                                f"❌ Bot tried to close "
                                                f"but FAILED.\n"
                                                f"⚠️ Close manually NOW!")
                            except Exception as e:
                                log.warning(
                                    f"  [{ex_name}] Safety check "
                                    f"error: {e}")

                        # Print wallet balances after all trades
                        print_wallet_balances(instances, show_pnl=True)

            else:
                # Funding too far away — show countdown
                _shown = 0
                for ex, opps in per_exchange_best.items():
                    for opp in opps:
                        if _shown >= 3:
                            break
                        s = "SHORT" if opp["side"] == "sell" else "LONG"
                        secs = opp.get("seconds_until", 0)
                        ft = datetime.fromtimestamp(
                            opp["next_funding_ms"] / 1000
                        ).strftime('%H:%M:%S')
                        log.info(f"\n  ⏰ [{ex}] {opp['symbol']} "
                                 f"FR={opp['rate_pct']:+.4f}% → {s}")
                        log.info(f"     Funding at {ft} ({secs:.0f}s away)")
                        log.info(f"     Prepare in "
                                 f"{PREPARE_SECONDS_BEFORE}s")
                        _shown += 1
                    if _shown >= 3:
                        break

        # Heartbeat
        if time.time() - last_heartbeat >= HEARTBEAT_INTERVAL_SECONDS:
            print_heartbeat()
            last_heartbeat = time.time()

        # Wait before next scan — fixed interval
        log.info(f"\n⏳ Next scan in {CHECK_EVERY_SECONDS}s...")
        time.sleep(CHECK_EVERY_SECONDS)
        last_heartbeat = time.time()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n⛔️一给我里Giao Giao⛔️")
