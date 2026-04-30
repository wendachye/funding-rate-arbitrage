from __future__ import annotations

import logging
from datetime import datetime

from fra_bot.core.helpers import _safe_float

log = logging.getLogger("FRA_MultiExchange")


_initial_balances = {}
_last_balances = {}


def fetch_wallet_balances(exchange_instances: dict) -> dict:
    """Fetch USDT balance from each trading exchange."""
    result = {}
    for ex_name, ex_inst in exchange_instances.items():
        try:
            bal = ex_inst.fetch_balance()
            usdt = bal.get("USDT", {})
            result[ex_name] = {
                "total": _safe_float(usdt.get("total")) or 0.0,
                "free": _safe_float(usdt.get("free")) or 0.0,
                "used": _safe_float(usdt.get("used")) or 0.0,
            }
        except Exception as e:
            log.warning(f"[WALLET] {ex_name} balance fetch error: {e}")
            result[ex_name] = {"total": 0.0, "free": 0.0, "used": 0.0}
    return result


def init_wallet_tracking(exchange_instances: dict):
    global _initial_balances
    balances = fetch_wallet_balances(exchange_instances)
    _initial_balances = {
        "balances": balances,
        "timestamp": datetime.now().isoformat(),
    }
    log.info(f"\n  {'─'*50}")
    log.info(f"  💰 WALLET BALANCES")
    for ex_name, bal in balances.items():
        log.info(f"     [{ex_name}] Total: ${bal['total']:.2f}  |  "
                 f"Free: ${bal['free']:.2f}  |  In Use: ${bal['used']:.2f}")
    log.info(f"  {'─'*50}")


def print_wallet_balances(exchange_instances: dict, show_pnl=False):
    global _last_balances
    balances = fetch_wallet_balances(exchange_instances)
    log.info(f"\n  {'─'*50}")
    log.info(f"  💰 WALLET BALANCES")
    grand_total = 0.0
    for ex_name, bal in balances.items():
        log.info(f"     [{ex_name}] Total: ${bal['total']:.2f}  |  "
                 f"Free: ${bal['free']:.2f}  |  In Use: ${bal['used']:.2f}")
        grand_total += bal["total"]
        if show_pnl and ex_name in _initial_balances.get("balances", {}):
            init_total = _initial_balances["balances"][ex_name]["total"]
            pnl = bal["total"] - init_total
            log.info(f"               Session PnL: "
                     f"{'+'if pnl>=0 else ''}{pnl:.2f}")
    if show_pnl:
        init_grand = sum(b["total"]
                         for b in _initial_balances.get("balances", {}).values())
        total_pnl = grand_total - init_grand
        log.info(f"     [COMBINED] Total: ${grand_total:.2f}  |  "
                 f"Session PnL: {'+'if total_pnl>=0 else ''}{total_pnl:.2f}")
    log.info(f"  {'─'*50}")
    _last_balances = balances
