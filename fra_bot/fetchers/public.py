from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import requests

from fra_bot.config.settings import TIMEOUT_SECONDS, UA
from fra_bot.core.helpers import (
    _approx_next_funding_ms,
    _extract_list_of_dicts_any_shape,
    _http_get_json,
    _parse_percent_or_decimal_to_decimal,
    _safe_float,
    _safe_int,
)


def fetch_gate():
    """Gate futures USDT contracts list."""
    url = "https://api.gateio.ws/api/v4/futures/usdt/contracts"
    data, err = _http_get_json(url)
    if err:
        return {}, err
    if not isinstance(data, list):
        return {}, "unexpected JSON shape from gate contracts"

    # Contracts endpoint has NO volume data — fetch from tickers
    vol_map = {}
    try:
        tickers, t_err = _http_get_json(
            "https://api.gateio.ws/api/v4/futures/usdt/tickers")
        if not t_err and isinstance(tickers, list):
            for t in tickers:
                c = (t.get("contract") or "").upper().replace("_", "")
                v = _safe_float(t.get("volume_24h_quote"))
                if c and v:
                    vol_map[c] = v
    except Exception:
        pass

    out = {}
    for it in data:
        if not isinstance(it, dict):
            continue
        sym = it.get("name") or it.get("contract") or it.get("symbol")
        if not isinstance(sym, str) or not sym:
            continue
        if not sym.upper().endswith("_USDT"):
            continue
        status = it.get("status", "").upper()
        if status == "PRELAUNCH":
            continue
        funding_dec = _parse_percent_or_decimal_to_decimal(
            it.get("funding_rate"))
        if funding_dec is None:
            funding_dec = _parse_percent_or_decimal_to_decimal(
                it.get("fundingRate"))
        if funding_dec is None:
            continue
        interval_s = _safe_float(it.get("funding_interval"))
        if interval_s is None:
            interval_s = _safe_float(it.get("fundingInterval"))
        if interval_s is None:
            interval_s = 28800
        interval_s = int(interval_s)
        next_ms = None
        nxt = _safe_float(it.get("funding_next_apply"))
        if nxt is None:
            nxt = _safe_float(it.get("next_funding_time"))
        if nxt is not None:
            if nxt < 10_000_000_000:
                nxt *= 1000
            next_ms = int(nxt)
        hours = max(1e-9, interval_s / 3600.0)
        rate_percent_per_hour = (funding_dec * 100.0) / hours
        full_sym = sym.upper().replace("_", "")
        out[full_sym] = {
            "exchange": "GATE",
            "rate_percent_per_hour": rate_percent_per_hour,
            "interval_seconds": interval_s,
            "next_funding_ms": next_ms,
            "volume_usdt_24h": vol_map.get(full_sym, 0.0),
        }
    return out, None


def fetch_kucoin():
    """KuCoin Futures (public)."""
    try:
        url = "https://api-futures.kucoin.com/api/v1/contracts/active"
        j, err = _http_get_json(url)
        if err:
            return {}, err
        items = _extract_list_of_dicts_any_shape(j) or []

        def _kucoin_base(sym: str) -> str:
            s = str(sym or "").upper().strip()
            if not s:
                return ""
            for sep in ("-", "_", "/"):
                if sep in s:
                    parts = [p for p in s.split(sep) if p]
                    if len(parts) >= 2 and parts[-1] in (
                            "USDTM", "USDT", "USDM", "USD"):
                        return parts[0]
            for suf in ("USDTM", "USDT", "USDM", "USD"):
                if s.endswith(suf) and len(s) > len(suf):
                    return s[:-len(suf)]
            return s

        out = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            sym = (it.get("symbol") or it.get("symbolName")
                   or it.get("contractCode") or it.get("name"))
            if not sym:
                continue
            sym_upper = str(sym).upper().strip()
            if not sym_upper.endswith("USDTM"):
                continue
            base = _kucoin_base(sym)
            if not base:
                continue
            rate = _safe_float(
                it.get("fundingRate") or it.get("fundingFeeRate")
                or it.get("fundingRateValue") or it.get("fundingFeeRateValue"))
            if rate is None:
                continue
            interval_ms = _safe_int(
                it.get("currentFundingRateGranularity")
                or it.get("fundingRateGranularity"))
            if interval_ms:
                interval_sec = interval_ms // 1000
            else:
                interval_sec = _safe_int(
                    it.get("fundingInterval")
                    or it.get("fundingIntervalSeconds"))
                if interval_sec is None:
                    interval_hours = _safe_float(
                        it.get("fundingIntervalHours"))
                    if interval_hours is not None:
                        interval_sec = int(interval_hours * 3600)
            if not interval_sec:
                interval_sec = 8 * 3600
            per_hour = ((rate * 100.0) * (3600.0 / float(interval_sec))
                        if interval_sec else (rate * 100.0))
            next_ts = (it.get("nextFundingTime")
                       or it.get("nextFundingTimestamp")
                       or it.get("next_funding_time")
                       or it.get("nextFundingDate"))
            next_ms = None
            if next_ts is not None:
                if isinstance(next_ts, (int, float)):
                    next_ms = int(next_ts)
                    if next_ms < 10_000_000_000:
                        next_ms *= 1000
                else:
                    s = str(next_ts).strip()
                    try:
                        v = int(float(s))
                        next_ms = v
                        if next_ms < 10_000_000_000:
                            next_ms *= 1000
                    except Exception:
                        try:
                            dt = datetime.fromisoformat(
                                s.replace("Z", "+00:00"))
                            next_ms = int(dt.timestamp() * 1000)
                        except Exception:
                            next_ms = None
            if base == "XBT":
                base = "BTC"
            vol_usdt = _safe_float(it.get("turnoverOf24h"))
            full_sym = base.upper() + "USDT"
            out[full_sym] = {
                "exchange": "KUCOIN",
                "rate_percent_per_hour": per_hour,
                "interval_seconds": int(interval_sec) if interval_sec else None,
                "next_funding_ms": next_ms,
                "volume_usdt_24h": vol_usdt or 0.0,
            }
        return out, None
    except Exception as e:
        return {}, f"{e}"


# --- Binance SETTLING cache ---
_binance_settling_cache = {"symbols": set(), "last_update": 0}


def _get_binance_settling_symbols():
    global _binance_settling_cache
    now = time.time()
    if now - _binance_settling_cache["last_update"] > 300:
        exchange_url = "https://fapi.binance.com/fapi/v1/exchangeInfo"
        exchange_data, err = _http_get_json(exchange_url)
        if (not err and isinstance(exchange_data, dict)
                and isinstance(exchange_data.get("symbols"), list)):
            new_settling = set()
            for it in exchange_data["symbols"]:
                if it.get("status", "").upper() == "SETTLING":
                    new_settling.add(it.get("symbol", ""))
            _binance_settling_cache["symbols"] = new_settling
            _binance_settling_cache["last_update"] = now
    return _binance_settling_cache["symbols"]


def fetch_binance():
    """Binance Futures funding rates. Mixed intervals: 1hr, 4hr, 8hr."""
    try:
        settling_symbols = _get_binance_settling_symbols()
        info_url = "https://fapi.binance.com/fapi/v1/fundingInfo"
        info_data, err = _http_get_json(info_url)
        if err:
            return {}, err
        interval_map = {}
        if isinstance(info_data, list):
            for it in info_data:
                sym = it.get("symbol", "")
                interval_hr = it.get("fundingIntervalHours", 8)
                interval_map[sym] = interval_hr
        # Fetch 24h volume data
        vol_map = {}
        vol_url = "https://fapi.binance.com/fapi/v1/ticker/24hr"
        vol_data, vol_err = _http_get_json(vol_url)
        if not vol_err and isinstance(vol_data, list):
            for vt in vol_data:
                vol_map[vt.get("symbol", "")] = _safe_float(
                    vt.get("quoteVolume")) or 0.0
        url = "https://fapi.binance.com/fapi/v1/premiumIndex"
        data, err = _http_get_json(url)
        if err:
            return {}, err
        items = data
        if not isinstance(items, list):
            return {}, "unexpected JSON shape from binance"
        out = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            sym = it.get("symbol", "")
            if not sym.endswith("USDT"):
                continue
            if sym in settling_symbols:
                continue
            rate = _safe_float(it.get("lastFundingRate"))
            if rate is None:
                continue
            interval_hr = interval_map.get(sym, 8)
            interval_sec = interval_hr * 3600
            per_hour = (rate * 100.0) * (3600.0 / interval_sec)
            next_ms = _safe_int(it.get("nextFundingTime"))
            out[sym] = {
                "exchange": "BINANCE",
                "rate_percent_per_hour": per_hour,
                "interval_seconds": interval_sec,
                "next_funding_ms": next_ms,
                "volume_usdt_24h": vol_map.get(sym, 0.0),
            }
        return out, None
    except Exception as e:
        return {}, f"{e}"


def fetch_bybit():
    """Bybit Futures funding rates. Mixed intervals: 1hr, 2hr, 4hr, 8hr."""
    try:
        info_url = "https://api.bybit.com/v5/market/instruments-info?category=linear"
        info_data, info_err = _http_get_json(info_url)
        if info_err:
            return {}, info_err
        interval_map = {}
        items_info = info_data.get("result", {}).get("list", [])
        for it in items_info:
            sym = it.get("symbol", "")
            funding_interval = _safe_int(it.get("fundingInterval"))
            if funding_interval:
                interval_hr = int(funding_interval / 60)
            else:
                interval_hr = 8
            interval_map[sym] = interval_hr
        url = "https://api.bybit.com/v5/market/tickers?category=linear"
        data, err = _http_get_json(url)
        if err:
            return {}, err
        tickers = data.get("result", {}).get("list", [])
        if not isinstance(tickers, list):
            return {}, "unexpected JSON shape from bybit"
        out = {}
        for it in tickers:
            if not isinstance(it, dict):
                continue
            sym = it.get("symbol", "")
            if not sym.endswith("USDT"):
                continue
            rate = _safe_float(it.get("fundingRate"))
            if rate is None:
                continue
            interval_hr = interval_map.get(sym, 8)
            interval_sec = interval_hr * 3600
            per_hour = (rate * 100.0) * (3600.0 / interval_sec)
            next_ms = _safe_int(it.get("nextFundingTime"))
            vol_usdt = _safe_float(it.get("turnover24h"))
            out[sym] = {
                "exchange": "BYBIT",
                "rate_percent_per_hour": per_hour,
                "interval_seconds": interval_sec,
                "next_funding_ms": next_ms,
                "volume_usdt_24h": vol_usdt or 0.0,
            }
        return out, None
    except Exception as e:
        return {}, f"{e}"


def fetch_mexc():
    """MEXC Futures funding rates. Mixed intervals: 1hr, 2hr, 4hr, 8hr."""
    try:
        url = "https://contract.mexc.com/api/v1/contract/funding_rate"
        data, err = _http_get_json(url)
        if err:
            return {}, err
        items = data.get("data", [])
        if not isinstance(items, list):
            return {}, "unexpected JSON shape from mexc"
        out = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            sym = it.get("symbol") or ""
            if not sym.upper().endswith("_USDT"):
                continue
            rate = _safe_float(it.get("fundingRate"))
            if rate is None:
                continue
            collect_cycle = _safe_int(it.get("collectCycle")) or 8
            if collect_cycle == 24:
                continue
            interval_sec = collect_cycle * 3600
            per_hour = (rate * 100.0) * (3600.0 / interval_sec)
            next_ts = _safe_float(it.get("nextSettleTime"))
            next_ms = None
            if next_ts:
                next_ms = (int(next_ts) if next_ts > 10_000_000_000
                           else int(next_ts * 1000))
            full_sym = sym.upper().replace("_", "")
            out[full_sym] = {
                "exchange": "MEXC",
                "rate_percent_per_hour": per_hour,
                "interval_seconds": interval_sec,
                "next_funding_ms": next_ms,
            }
        return out, None
    except Exception as e:
        return {}, f"{e}"


def _infer_bingx_interval(next_funding_ms) -> int:
    if not next_funding_ms:
        return 28800
    h = (next_funding_ms // 3600000) % 24
    if h % 8 == 0:
        return 28800
    if h % 4 == 0:
        return 14400
    return 3600


def fetch_bingx():
    """BingX Futures funding rates. Mixed intervals: 1hr, 4hr, 8hr."""
    try:
        url = "https://open-api.bingx.com/openApi/swap/v2/quote/premiumIndex"
        data, err = _http_get_json(url)
        if err:
            return {}, err
        items = data.get("data", [])
        if not isinstance(items, list):
            return {}, "unexpected JSON shape from bingx"
        out = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            sym = it.get("symbol") or ""
            if not sym.upper().endswith("-USDT"):
                continue
            if it.get("status") == 25:
                continue
            rate = _safe_float(it.get("lastFundingRate"))
            if rate is None:
                continue
            next_ms = _safe_int(it.get("nextFundingTime"))
            interval_sec = _infer_bingx_interval(next_ms)
            per_hour = (rate * 100.0) * (3600.0 / interval_sec)
            vol_usdt = _safe_float(it.get("quoteVolume") or
                                   it.get("tradeVolume"))
            full_sym = sym.upper().replace("-", "")
            out[full_sym] = {
                "exchange": "BINGX",
                "rate_percent_per_hour": per_hour,
                "interval_seconds": interval_sec,
                "next_funding_ms": next_ms,
                "volume_usdt_24h": vol_usdt or 0.0,
            }
        return out, None
    except Exception as e:
        return {}, f"{e}"


def fetch_okx():
    """OKX Futures funding rates. Mixed intervals: 4hr, 8hr."""
    try:
        inst_url = "https://www.okx.com/api/v5/public/instruments?instType=SWAP"
        inst_data, err = _http_get_json(inst_url)
        if err:
            return {}, err
        instruments = inst_data.get("data", [])
        if not isinstance(instruments, list):
            return {}, "unexpected JSON shape from okx instruments"
        usdt_perps = []
        for it in instruments:
            inst_id = it.get("instId", "")
            if not inst_id.endswith("-USDT-SWAP"):
                continue
            state = it.get("state", "").upper()
            if state == "SETTLING":
                continue
            usdt_perps.append(inst_id)
        out = {}

        def _fetch_okx_single(inst_id):
            try:
                fr_url = (f"https://www.okx.com/api/v5/public/funding-rate"
                          f"?instId={inst_id}")
                fr_data, fr_err = _http_get_json(fr_url)
                if fr_err:
                    return None
                items = fr_data.get("data", [])
                if not items:
                    return None
                it = items[0]
                rate = _safe_float(it.get("fundingRate"))
                if rate is None:
                    return None
                funding_time = _safe_int(it.get("fundingTime"))
                next_funding_time = _safe_int(it.get("nextFundingTime"))
                if funding_time and next_funding_time:
                    interval_sec = int(
                        (next_funding_time - funding_time) / 1000)
                else:
                    interval_sec = 28800
                per_hour = (rate * 100.0) * (3600.0 / interval_sec)
                full_sym = inst_id.replace(
                    "-USDT-SWAP", "USDT").replace("-", "")
                return full_sym, {
                    "exchange": "OKX",
                    "rate_percent_per_hour": per_hour,
                    "interval_seconds": interval_sec,
                    "next_funding_ms": next_funding_time,
                }
            except Exception:
                return None

        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = {executor.submit(
                _fetch_okx_single, iid): iid for iid in usdt_perps}
            for fut in as_completed(futures):
                try:
                    result = fut.result()
                    if result:
                        full_sym, rec = result
                        out[full_sym] = rec
                except Exception:
                    pass
        return out, None
    except Exception as e:
        return {}, f"{e}"


def fetch_bitget():
    """Bitget Futures funding rates. Mixed intervals: 1hr, 4hr, 8hr."""
    try:
        info_url = ("https://api.bitget.com/api/v2/mix/market/contracts"
                    "?productType=USDT-FUTURES")
        info_data, info_err = _http_get_json(info_url)
        interval_map = {}
        if not info_err and isinstance(info_data.get("data"), list):
            for it in info_data["data"]:
                sym = it.get("symbol", "")
                fund_int = _safe_int(it.get("fundInterval")) or 8
                interval_map[sym] = fund_int * 3600
        fund_url = ("https://api.bitget.com/api/v2/mix/market/"
                    "current-fund-rate?productType=USDT-FUTURES")
        fund_data, fund_err = _http_get_json(fund_url)
        next_funding_map = {}
        if not fund_err and isinstance(fund_data.get("data"), list):
            for it in fund_data["data"]:
                sym = it.get("symbol", "")
                next_update = _safe_int(it.get("nextUpdate"))
                if next_update:
                    next_funding_map[sym] = next_update
        url = ("https://api.bitget.com/api/v2/mix/market/tickers"
               "?productType=USDT-FUTURES")
        data, err = _http_get_json(url)
        if err:
            return {}, err
        items = data.get("data", [])
        if not isinstance(items, list):
            return {}, "unexpected JSON shape from bitget"
        out = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            sym = it.get("symbol") or ""
            if not sym.upper().endswith("USDT"):
                continue
            rate = _safe_float(it.get("fundingRate"))
            if rate is None:
                continue
            interval_sec = interval_map.get(sym, 28800)
            per_hour = (rate * 100.0) * (3600.0 / interval_sec)
            next_ms = next_funding_map.get(sym)
            vol_usdt = _safe_float(it.get("quoteVolume") or
                                   it.get("usdtVolume"))
            out[sym.upper()] = {
                "exchange": "BITGET",
                "rate_percent_per_hour": per_hour,
                "interval_seconds": interval_sec,
                "next_funding_ms": next_ms,
                "volume_usdt_24h": vol_usdt or 0.0,
            }
        return out, None
    except Exception as e:
        return {}, f"{e}"


def fetch_huobi():
    """
    Huobi/HTX USDT-margined swap funding rates.
    API: /linear-swap-api/v1/swap_batch_funding_rate - returns all funding rates
    HTX uses 8-hour funding intervals by default.
    """
    try:
        url = "https://api.hbdm.com/linear-swap-api/v1/swap_batch_funding_rate"
        # Huobi returns JSON with content-type text/plain, so we parse directly
        # instead of using _http_get_json which rejects non-JSON content-types
        headers = {"User-Agent": UA, "Accept": "application/json"}
        r = requests.get(url, headers=headers, timeout=(5, TIMEOUT_SECONDS))
        r.raise_for_status()
        data = r.json()

        if data.get("status") != "ok":
            return {}, f"huobi returned status: {data.get('status')}"

        items = data.get("data", [])
        if not isinstance(items, list):
            return {}, "unexpected JSON shape from huobi"

        out = {}
        for it in items:
            if not isinstance(it, dict):
                continue

            contract_code = it.get("contract_code") or ""
            # Only USDT-margined swaps (format: BTC-USDT)
            if not contract_code.upper().endswith("-USDT"):
                continue

            rate = _safe_float(it.get("funding_rate"))
            if rate is None:
                continue

            # HTX default is 8-hour interval
            interval_sec = 28800

            # next_funding_time may be null after Jan 2024 API change
            next_ms = _safe_int(it.get("next_funding_time"))
            if not next_ms:
                next_ms = _approx_next_funding_ms(interval_sec)

            per_hour = (rate * 100.0) * (3600.0 / interval_sec)

            # Normalize symbol: BTC-USDT -> BTCUSDT
            full_sym = contract_code.upper().replace("-", "")
            out[full_sym] = {
                "exchange": "HUOBI",
                "rate_percent_per_hour": per_hour,
                "interval_seconds": interval_sec,
                "next_funding_ms": next_ms,
            }

        return out, None

    except Exception as e:
        return {}, f"{e}"
