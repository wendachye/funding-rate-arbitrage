from __future__ import annotations

import logging
import time

from fra_bot.config.settings import DRY_RUN, EXCHANGE_KEYS, _xcfg
from fra_bot.trading.exchange_factory import _exchange_instances, _to_ccxt_symbol

log = logging.getLogger("FRA_MultiExchange")


def execute_futures_market_entry(exchange_name: str, symbol: str,
                                 side: str, margin_usdt: float):
    """
    Place a MARKET futures entry order.
    side: "buy" (long) or "sell" (short)
    Handles hedge mode (Binance/Bitget) vs one-way mode (others).
    """
    ex_inst = _exchange_instances.get(exchange_name)
    if not ex_inst:
        log.error(f"[ORDER] No exchange instance for {exchange_name}")
        return None
    ccxt_sym = _to_ccxt_symbol(symbol, exchange_name)
    try:
        # Fetch price to calculate quantity
        ticker = ex_inst.fetch_ticker(ccxt_sym)
        price = ticker.get("last") or ticker.get(
            "ask") or ticker.get("bid") or ticker.get("close")
        if not price or price <= 0:
            ticker_clean = {k: v for k, v in ticker.items()
                            if v is not None}
            log.error(
                f"[ORDER] Invalid price for {ccxt_sym} on {exchange_name} "
                f"(ticker={ticker_clean})")
            return None
        leverage = _xcfg(exchange_name, "leverage")
        position_usdt = margin_usdt * leverage
        # Account for contract size (e.g. Gate PUFFER: 1 contract = 10 tokens)
        try:
            market = ex_inst.market(ccxt_sym)
            contract_size = float(market.get("contractSize") or 1)
        except Exception:
            contract_size = 1.0
        quantity_raw = position_usdt / (price * contract_size)
        # Check minimum amount BEFORE calling amount_to_precision —
        # amount_to_precision throws InvalidOrder if qty < min precision.
        # Must check BOTH limits.amount.min AND precision.amount because
        # some exchanges (Gate) return limits.min=0 but precision=1.
        try:
            mkt_pre = ex_inst.market(ccxt_sym)
            lim_min = float(mkt_pre.get("limits", {}).get(
                "amount", {}).get("min") or 0)
            prec_min = float(mkt_pre.get("precision", {}).get(
                "amount") or 0)
            effective_min = max(lim_min, prec_min)
            if effective_min > 0 and quantity_raw < effective_min:
                needed_margin = effective_min * price * contract_size
                log.error(
                    f"[{exchange_name}] ❌ Qty {quantity_raw:.4f} < min "
                    f"{effective_min} for {ccxt_sym}. "
                    f"Need >${needed_margin:.2f}"
                    f" margin at current price ${price:.4f}.")
                return None
        except Exception:
            pass
        quantity = float(ex_inst.amount_to_precision(ccxt_sym, quantity_raw))
        if quantity <= 0:
            log.error(f"[{exchange_name}] ❌ Qty rounded to 0 for {ccxt_sym} "
                      f"(price={price}, contractSize={contract_size}, "
                      f"margin=${margin_usdt}). Position too small for "
                      f"this contract.")
            return None
        log.info(f"[{exchange_name}] {'DRY ' if DRY_RUN else ''}MARKET "
                 f"{side.upper()} {ccxt_sym} qty={quantity} "
                 f"(~${position_usdt:.2f})")
        if DRY_RUN:
            return {"id": f"DRY_{int(time.time())}", "status": "dry_run",
                    "symbol": ccxt_sym, "side": side, "amount": quantity,
                    "price": price, "cost": position_usdt,
                    "filled": quantity, "average": price}
        # Set margin mode + leverage
        try:
            if exchange_name == "KUCOIN":
                # KuCoin: CCXT only supports marginMode via setLeverage params
                ex_inst.set_leverage(leverage, ccxt_sym,
                                     params={"marginMode": "cross"})
            elif exchange_name == "BINGX":
                # BingX requires side param for hedge mode
                ex_inst.set_leverage(leverage, ccxt_sym,
                                     params={"side": "LONG"})
                ex_inst.set_leverage(leverage, ccxt_sym,
                                     params={"side": "SHORT"})
            else:
                ex_inst.set_leverage(leverage, ccxt_sym)
        except Exception as e:
            log.warning(f"[{exchange_name}] Set leverage warning: {e}")
        # Build order params based on exchange position mode
        cfg = EXCHANGE_KEYS.get(exchange_name, {})
        mode = cfg.get("position_mode", "oneway")
        params = {}
        if mode == "hedge":
            if exchange_name == "BINANCE":
                params["positionSide"] = "LONG" if side == "buy" else "SHORT"
            elif exchange_name == "BITGET":
                params["holdSide"] = "long" if side == "buy" else "short"
            elif exchange_name == "BYBIT":
                params["positionIdx"] = 1 if side == "buy" else 2
            elif exchange_name == "BINGX":
                params["positionSide"] = "LONG" if side == "buy" else "SHORT"
        # KuCoin: must pass marginMode in order params
        if exchange_name == "KUCOIN":
            params["marginMode"] = "cross"
        # Gate: must pass settle for USDT-margined futures
        if exchange_name == "GATE":
            params["settle"] = "usdt"
        order = ex_inst.create_order(
            symbol=ccxt_sym, type="market", side=side,
            amount=float(quantity), params=params)
        order_id = order.get("id")
        log.info(f"[{exchange_name}] ✅ Market order placed: {order_id}")
        # Fetch fill details if missing or zero (Bybit returns 0 initially)
        if order_id and (not order.get("average") or not order.get("filled")):
            time.sleep(1.0)
            try:
                fetched = ex_inst.fetch_order(order_id, ccxt_sym)
                if fetched:
                    if fetched.get("average"):
                        order["average"] = fetched["average"]
                    if fetched.get("filled"):
                        order["filled"] = fetched["filled"]
                    if fetched.get("amount") and not order.get("amount"):
                        order["amount"] = fetched["amount"]
            except Exception:
                pass
            # If still no fill, try once more
            if not order.get("filled") or not order.get("average"):
                time.sleep(1.0)
                try:
                    fetched = ex_inst.fetch_order(order_id, ccxt_sym)
                    if fetched:
                        if fetched.get("average"):
                            order["average"] = fetched["average"]
                        if fetched.get("filled"):
                            order["filled"] = fetched["filled"]
                except Exception:
                    pass
        return order
    except Exception as e:
        log.error(f"[{exchange_name}] Market entry failed {ccxt_sym} "
                  f"{side}: {e}")
        return None


def execute_futures_market_exit(exchange_name: str, symbol: str,
                                side: str, quantity: float):
    """
    Close a futures position with a MARKET order.
    side: "buy" (close short) or "sell" (close long)
    Returns the order dict ONLY if it was filled. Returns None on failure
    or cancelled/unfilled orders.
    """
    ex_inst = _exchange_instances.get(exchange_name)
    if not ex_inst:
        log.error(f"[ORDER] No exchange instance for {exchange_name}")
        return None
    ccxt_sym = _to_ccxt_symbol(symbol, exchange_name)
    try:
        log.info(f"[{exchange_name}] {'DRY ' if DRY_RUN else ''}MARKET EXIT "
                 f"{side.upper()} {ccxt_sym} qty={quantity}")
        if DRY_RUN:
            return {"id": f"DRY_EXIT_{int(time.time())}", "status": "dry_run",
                    "filled": quantity}
        cfg = EXCHANGE_KEYS.get(exchange_name, {})
        mode = cfg.get("position_mode", "oneway")
        params = {}
        if mode == "hedge":
            if exchange_name == "BINANCE":
                params["positionSide"] = "SHORT" if side == "buy" else "LONG"
            elif exchange_name == "BITGET":
                params["holdSide"] = "short" if side == "buy" else "long"
                # Must set reduceOnly to prevent opening new position
                # if the original position is already closed
                params["reduceOnly"] = True
            elif exchange_name == "BYBIT":
                params["positionIdx"] = 2 if side == "buy" else 1
                params["reduceOnly"] = True
            elif exchange_name == "BINGX":
                params["positionSide"] = "SHORT" if side == "buy" else "LONG"
                params["reduceOnly"] = True
        else:
            # KuCoin futures uses closeOrder, not reduceOnly
            if exchange_name == "KUCOIN":
                params["closeOrder"] = True
            else:
                params["reduceOnly"] = True
        # KuCoin: must pass marginMode in order params
        if exchange_name == "KUCOIN":
            params["marginMode"] = "cross"
        # Gate: must pass settle for USDT-margined futures
        if exchange_name == "GATE":
            params["settle"] = "usdt"
        order = ex_inst.create_order(
            symbol=ccxt_sym, type="market", side=side,
            amount=float(quantity), params=params)

        # Verify the order was actually filled.
        order_id = order.get("id")
        filled = float(order.get("filled") or 0)
        status = str(order.get("status") or "").lower()

        if status in ("canceled", "cancelled"):
            log.error(f"[{exchange_name}] ❌ Exit order CANCELLED! "
                      f"id={order_id}")
            return None

        # If filled=0, re-fetch order once for fill data
        if filled == 0 and order_id:
            time.sleep(0.5)
            try:
                fetched = ex_inst.fetch_order(order_id, ccxt_sym)
                if fetched:
                    filled = float(fetched.get("filled") or 0)
                    status = str(fetched.get("status") or "").lower()
                    if fetched.get("average"):
                        order["average"] = fetched["average"]
                    if filled > 0:
                        order["filled"] = fetched["filled"]
            except Exception:
                pass

        # If STILL filled=0 after re-fetch, check position directly.
        # This is the ultimate source of truth — did the position
        # actually close? Some exchanges (Bybit, BitGet) are slow to
        # report fill data but the position IS closed on their side.
        if filled == 0:
            time.sleep(3.0)  # 3s — Bybit is slow to report fills
            try:
                cfg = EXCHANGE_KEYS.get(exchange_name, {})
                mode = cfg.get("position_mode", "oneway")
                # In hedge mode, only check OUR side (the one we're closing)
                # side="buy" means closing SHORT, side="sell" means closing LONG
                check_side = "short" if side == "buy" else "long"
                positions = ex_inst.fetch_positions([ccxt_sym])
                pos_closed = True
                for p in positions:
                    # In hedge mode, filter by side
                    if mode == "hedge":
                        p_side = (p.get("side") or "").lower()
                        if p_side and p_side != check_side:
                            continue  # skip the other side
                    raw = p.get("contracts")
                    pq = abs(float(raw)) if raw is not None else 0.0
                    if pq > 0:
                        pos_closed = False
                        break
                if pos_closed:
                    log.info(f"[{exchange_name}] ✅ Exit order {order_id}"
                             f": filled=0 reported but position is "
                             f"CLOSED on exchange — treating as success")
                    order["filled"] = quantity
                    return order
            except Exception as e:
                log.warning(f"[{exchange_name}] Position check "
                            f"after exit: {e}")

        if status in ("canceled", "cancelled") or filled == 0:
            log.error(f"[{exchange_name}] ❌ Exit order {status}! "
                      f"filled={filled}/{quantity} id={order_id}")
            return None

        log.info(f"[{exchange_name}] ✅ Exit filled: {order_id} "
                 f"filled={filled} avg={order.get('average')}")
        return order
    except Exception as e:
        log.error(f"[{exchange_name}] Exit failed {ccxt_sym} {side}: {e}")
        return None
