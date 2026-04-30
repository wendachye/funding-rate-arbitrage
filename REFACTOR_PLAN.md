# Funding Rate Arbitrage Bot Refactor Plan

## Final Target Structure

```text
funding-rate-arbitrage/
  main.py
  .env.example
  README.md
  requirements.txt

  fra_bot/
    __init__.py
    app.py

    config/
      __init__.py
      env.py
      exchanges.py
      strategy.py
      logging.py

    core/
      __init__.py
      http.py
      models.py
      symbol.py
      timeutils.py

    fetchers/
      __init__.py
      all_fetchers.py
      binance.py
      bingx.py
      bitget.py
      bybit.py
      gate.py
      kucoin.py
      mexc.py
      okx.py

    risk/
      __init__.py
      profitability.py
      slippage.py

    trading/
      __init__.py
      exchange_factory.py
      lifecycle.py
      orders.py
      position_store.py
      wallet.py

    notifications/
      __init__.py
      telegram.py

    reporting/
      __init__.py
      trade_csv.py
      console.py
```

## Refactor Order

1. **Secrets and live-trading safety**
   - Move API keys and Telegram token to `.env`.
   - Default to dry-run mode.
   - Require `LIVE_TRADING=true` for real orders.

2. **Config split**
   - Move exchange credentials and per-exchange settings to `fra_bot/config/`.
   - Keep config behavior unchanged first.
   - Add validation for missing keys, invalid margin, invalid leverage, and unsafe live-trading settings.

3. **Core utilities split**
   - Move `_safe_float`, `_safe_int`, HTTP helpers, symbol helpers, and timing helpers into `fra_bot/core/`.
   - This is low risk because these functions do not place orders.

4. **Fetcher split**
   - Move `fetch_binance`, `fetch_bybit`, `fetch_bitget`, `fetch_gate`, `fetch_kucoin`, `fetch_okx`, `fetch_mexc`, and `fetch_bingx` into one file per exchange.
   - Keep every fetcher returning the same normalized shape.
   - Add a small smoke command that fetches public data only.

5. **Models**
   - Replace loose dictionaries with dataclasses:
     - `FundingRecord`
     - `Opportunity`
     - `PositionInfo`
     - `ExchangeBalance`
     - `SlippageEstimate`
   - Do this after the fetchers are split, so type changes are easier to review.

6. **Risk module**
   - Move order-book walking, slippage estimation, and profitability checks to `fra_bot/risk/`.
   - Keep the exact formulas first.
   - Later improvement: make fee/slippage assumptions explicit in config.

7. **Trading module**
   - Move CCXT instance setup to `exchange_factory.py`.
   - Move market entry/exit order code to `orders.py`.
   - Move `_positions` and related helpers to `position_store.py`.
   - Move `open_single_leg` and `close_single_leg` to `lifecycle.py`.

8. **Notifications and reporting**
   - Move Telegram message builders to `notifications/telegram.py`.
   - Move CSV trade logging to `reporting/trade_csv.py`.
   - Move scan display and heartbeat printing to `reporting/console.py`.

9. **Main loop cleanup**
   - Keep `main.py` tiny.
   - Extract scan-window waiting, opportunity grouping, lock-in, trade lifecycle dispatch, and safety check.
   - The final `main()` should read like orchestration, not implementation.

10. **Tests and simulation**
    - Add unit tests for:
      - funding-rate side decision
      - min funding filter
      - volume filter
      - slippage profitability decision
      - position sizing
    - Add a no-credentials public-data smoke test.
    - Add a dry-run lifecycle test with fake exchange instances.

## Current First Step Completed

- Secrets are loaded from environment variables.
- `.env.example` documents required variables.
- `DRY_RUN` now defaults to `True` unless `LIVE_TRADING=true`.
- Public exchange fetchers now live in `fra_bot/fetchers/`.
- Config/env settings now live in `fra_bot/config/settings.py`.
- Shared helpers now live in `fra_bot/core/helpers.py`.
- Telegram notifications now live in `fra_bot/notifications/telegram.py`.
- CSV logging now lives in `fra_bot/reporting/trade_csv.py`.
- Position and wallet helpers now live in `fra_bot/trading/`.
- CCXT exchange setup and raw market orders now live in `fra_bot/trading/`.
- Slippage/profitability checks now live in `fra_bot/risk/slippage.py`.
- Opportunity selection and precision timing now live in `fra_bot/core/`.
- `main.py` is available as the cleaner entry point.
- `FRA_SingleLegStrategy_MultiExchange_Part10.py` is restored as the original reference script.
- The current runnable refactored app lives in `fra_bot/app.py`.

## Logic Improvements Completed

- **Secrets safety**
  - API keys, API secrets, passphrases, and Telegram credentials are read from `.env`.
  - `.env` is ignored by git.
  - `.env.example` documents the required variables without real values.

- **Live-trading safety**
  - Dry-run is the default.
  - Real orders require `LIVE_TRADING=true`.

- **Slippage fail-closed behavior**
  - If order-book/slippage verification fails, the bot now skips the trade.
  - Previously, a failed slippage check could still allow the trade.

- **Hard slippage caps**
  - Added per-exchange risk settings:
    - `max_entry_slippage_pct`
    - `max_exit_slippage_pct`
    - `max_total_slippage_pct`
    - `max_total_cost_pct`
  - These caps help avoid trades like the historical P&L rows where large price movement erased funding gains.

- **Profitability metrics**
  - Added `build_profitability_metrics(...)` to compute reusable expected-risk values:
    - expected funding gain
    - estimated fees
    - estimated total slippage
    - estimated total cost
    - estimated net result
    - profit ratio

- **Dynamic margin fallback fix**
  - Fallback fill-size calculation now uses the dynamically selected `margin_usdt`.
  - Previously, that fallback path could use the base config margin even after dynamic sizing chose a larger amount.

- **Better CSV logging**
  - Trade logs now include richer decision and outcome columns:
    - exchange, side, FR rate, volume, margin, leverage, qty
    - entry/close price, contract size
    - entry/close/total fees
    - expected FR gain, actual FR payment, FR source
    - closed P&L, net P&L, balance before/after
    - price move %, entry/exit/total slippage estimates
    - order-book filled %, estimated cost, estimated net, profit ratio
  - If an old CSV header exists, the logger backs it up as `.legacy_...` and creates the new v2 header.

- **Tests**
  - Added unit tests for:
    - helper parsing
    - opportunity filtering and side selection
    - slippage calculation
    - slippage cap rejection
    - fail-closed order-book checks
    - dry-run order sizing
    - minimum order rejection
    - lifecycle fallback quantity
    - richer CSV logging
    - legacy CSV backup behavior

## Notes

- Do not split everything at once. This bot places real futures orders, so each refactor step should keep behavior identical and be followed by a syntax check or dry-run smoke test.
- Treat public market-data fetchers as lower risk.
- Treat order execution, close verification, and safety checks as high risk.
