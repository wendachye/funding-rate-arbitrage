from __future__ import annotations

import sys
import types


def install_ccxt_stub():
    """Install a tiny ccxt stub so unit tests can import trading modules."""
    if "ccxt" in sys.modules:
        return
    sys.modules["ccxt"] = types.SimpleNamespace(
        binance=lambda *a, **k: None,
        bitget=lambda *a, **k: None,
        bybit=lambda *a, **k: None,
        okx=lambda *a, **k: None,
        gate=lambda *a, **k: None,
        kucoinfutures=lambda *a, **k: None,
        mexc=lambda *a, **k: None,
        bingx=lambda *a, **k: None,
        htx=lambda *a, **k: None,
    )
