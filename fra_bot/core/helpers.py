from __future__ import annotations

import json
import math
import time

import requests

from fra_bot.config.settings import (
    EXCLUDE_LIST,
    GLOBAL_ALIASES,
    TIMEOUT_SECONDS,
    UA,
    USE_WATCH_LIST,
    WATCH_LIST,
)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _fmt_hhmmss(seconds: int) -> str:
    if seconds < 0:
        seconds = 0
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def _countdown_str(next_funding_ms) -> str:
    if not next_funding_ms:
        return "??:??:??"
    delta_s = int((next_funding_ms - _now_ms()) / 1000)
    return _fmt_hhmmss(delta_s)


def _approx_next_funding_ms(interval_seconds) -> int | None:
    if not interval_seconds:
        return None
    now = _now_ms()
    iv_ms = int(interval_seconds) * 1000
    return ((now // iv_ms) + 1) * iv_ms


def _safe_float(x):
    try:
        if x is None:
            return None
        if isinstance(x, (int, float)):
            return float(x)
        if isinstance(x, str):
            x = x.strip()
            if x == "":
                return None
            return float(x)
        return None
    except Exception:
        return None


def _safe_int(x):
    try:
        if x is None:
            return None
        if isinstance(x, bool):
            return None
        if isinstance(x, int):
            return x
        if isinstance(x, float):
            if math.isnan(x) or math.isinf(x):
                return None
            return int(x)
        if isinstance(x, str):
            s = x.strip()
            if s == "":
                return None
            return int(float(s))
        return None
    except Exception:
        return None


def _parse_percent_or_decimal_to_decimal(value):
    if value is None:
        return None
    if isinstance(value, str):
        s = value.strip()
        if s.endswith("%"):
            num = _safe_float(s[:-1])
            if num is None:
                return None
            return num / 100.0
        num = _safe_float(s)
        return num
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _apply_alias(base: str) -> str:
    if base is None:
        return base
    b = base.upper().strip()
    return GLOBAL_ALIASES.get(b, b)


def _base_from_symbol(symbol: str) -> str | None:
    if not symbol:
        return None
    s = symbol.upper().strip()
    for sep in ["_", "-", "/"]:
        if sep in s:
            left = s.split(sep)[0]
            return left.strip()
    for q in ["USDT", "USD"]:
        if s.endswith(q) and len(s) > len(q):
            return s[:-len(q)]
    return s


def _should_keep_base(base: str, wanted_bases=None) -> bool:
    if not base:
        return False
    b = _apply_alias(str(base).upper().strip())
    if wanted_bases is not None:
        try:
            return b in set(wanted_bases)
        except Exception:
            return False
    wl = set(_apply_alias(x) for x in WATCH_LIST)
    ex = set(_apply_alias(x) for x in EXCLUDE_LIST)
    if USE_WATCH_LIST:
        return b in wl
    return b not in ex


def _http_get_json(url: str):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    r = requests.get(url, headers=headers, timeout=(5, TIMEOUT_SECONDS))
    ct = (r.headers.get("content-type") or "").lower()
    if "application/json" not in ct:
        return None, f"HTTP {r.status_code} non-JSON content-type: {ct}"
    try:
        return r.json(), None
    except Exception as e:
        return None, f"HTTP {r.status_code} JSON decode error: {e}"


def _http_post_json(url: str, payload: dict):
    headers = {"User-Agent": UA, "Accept": "application/json",
               "Content-Type": "application/json"}
    r = requests.post(url, headers=headers, data=json.dumps(
        payload), timeout=(5, TIMEOUT_SECONDS))
    ct = (r.headers.get("content-type") or "").lower()
    if "application/json" not in ct:
        return None, f"HTTP {r.status_code} non-JSON content-type: {ct}"
    try:
        return r.json(), None
    except Exception as e:
        return None, f"HTTP {r.status_code} JSON decode error: {e}"


def _extract_list_of_dicts_any_shape(obj):
    if obj is None:
        return None
    if isinstance(obj, list):
        if all(isinstance(x, dict) for x in obj):
            return obj
        return None
    if isinstance(obj, dict):
        preferred_keys = ["data", "result", "items",
                          "fundingRates", "funding_rates"]
        for k in preferred_keys:
            if k in obj:
                found = _extract_list_of_dicts_any_shape(obj[k])
                if found is not None:
                    return found
        for v in obj.values():
            found = _extract_list_of_dicts_any_shape(v)
            if found is not None:
                return found
    return None


