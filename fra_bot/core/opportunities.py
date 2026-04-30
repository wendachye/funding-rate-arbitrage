from __future__ import annotations

from fra_bot.config.settings import TRADEABLE_EXCHANGES, _xcfg
from fra_bot.core.helpers import (
    _approx_next_funding_ms,
    _now_ms,
    _should_keep_base,
)


def find_best_fr_opportunities(all_results: dict) -> tuple[list[dict], list[dict]]:
    """
    Find the best single-leg FR opportunities across all tradeable exchanges.
    For each (symbol, exchange), check if |FR| >= that exchange's min_fr_pct.
    Side: FR > 0 → SHORT (receive from longs), FR < 0 → LONG (receive from shorts).
    Returns (opportunities, volume_skipped) both sorted by |FR| descending.
    """
    now_ms = _now_ms()
    opportunities = []
    volume_skipped = []

    for ex_name_lower, ex_data in all_results.items():
        ex_name_upper = ex_name_lower.upper()
        if ex_name_upper not in TRADEABLE_EXCHANGES:
            continue
        for full_sym, rec in ex_data.items():
            base = full_sym.replace("USDT", "").strip()
            if not _should_keep_base(base):
                continue
            per_hour = rec.get("rate_percent_per_hour")
            interval_s = rec.get("interval_seconds", 3600)
            next_ms = rec.get("next_funding_ms")
            if per_hour is None:
                continue
            if not next_ms:
                next_ms = _approx_next_funding_ms(interval_s)
                if not next_ms:
                    continue
            # Only consider funding within next 8 hours
            if next_ms < now_ms or next_ms > now_ms + 8 * 3600000:
                continue
            # Convert per-hour back to actual rate at this funding interval
            hours = interval_s / 3600.0
            actual_rate = per_hour * hours
            abs_rate = abs(actual_rate)
            if abs_rate < _xcfg(ex_name_upper, "min_fr_pct"):
                continue
            # Volume filter — skip low-liquidity coins early so bot
            # can find alternatives during scan, not at T-1.5s
            vol_24h = rec.get("volume_usdt_24h", 0.0) or 0.0
            min_vol = _xcfg(ex_name_upper, "min_volume_usdt_24h")
            if min_vol > 0 and vol_24h < min_vol:
                side = "sell" if actual_rate > 0 else "buy"
                volume_skipped.append({
                    "symbol": full_sym,
                    "exchange": ex_name_upper,
                    "rate_pct": actual_rate,
                    "abs_rate_pct": abs_rate,
                    "side": side,
                    "volume_usdt_24h": vol_24h,
                    "min_volume_usdt_24h": min_vol,
                })
                continue
            # FR > 0 → SHORT to receive; FR < 0 → LONG to receive
            side = "sell" if actual_rate > 0 else "buy"
            seconds_until = (next_ms - now_ms) / 1000.0
            opportunities.append({
                "symbol": full_sym,
                "exchange": ex_name_upper,
                "rate_pct": actual_rate,
                "abs_rate_pct": abs_rate,
                "side": side,
                "next_funding_ms": next_ms,
                "seconds_until": seconds_until,
                "interval_s": interval_s,
                "volume_usdt_24h": vol_24h,
            })

    # Sort by: 1) soonest funding, 2) highest |FR|, 3) highest USDT volume
    opportunities.sort(key=lambda x: (
        x["next_funding_ms"], -x["abs_rate_pct"],
        -x.get("volume_usdt_24h", 0)))
    volume_skipped.sort(key=lambda x: -x["abs_rate_pct"])
    return opportunities, volume_skipped
