# Funding Rate Arbitrage Bot

Python bot for scanning perpetual futures funding rates across multiple exchanges and trading a single-leg funding-rate arbitrage strategy.

The strategy is:

1. Scan enabled public exchange funding-rate endpoints.
2. Find upcoming high absolute funding-rate opportunities.
3. If funding is positive, open a short before funding.
4. If funding is negative, open a long before funding.
5. Wait for funding settlement.
6. Close the position quickly after funding is collected or after the configured delay.

The bot defaults to dry-run mode. Real orders are only allowed when `LIVE_TRADING=true` is set in `.env`.

## Safety Notes

This project can place real futures market orders when live trading is enabled. Futures trading can lose money quickly through price movement, slippage, API delay, funding timing differences, failed closes, or exchange-specific behavior.

Before running live:

- Rotate any API keys that were ever committed or shared.
- Start with `LIVE_TRADING=false`.
- Test with small balances and exchange-side restrictions.
- Confirm every exchange API key has only the permissions needed.
- Watch Telegram/log output during the first sessions.

## Project Structure

```text
.
├── main.py
├── fra_bot/
│   ├── app.py
│   ├── config/
│   │   └── settings.py
│   ├── core/
│   │   ├── helpers.py
│   │   ├── opportunities.py
│   │   └── timing.py
│   ├── fetchers/
│   │   ├── all_fetchers.py
│   │   └── public.py
│   ├── notifications/
│   │   └── telegram.py
│   ├── reporting/
│   │   └── trade_csv.py
│   ├── risk/
│   │   └── slippage.py
│   └── trading/
│       ├── exchange_factory.py
│       ├── orders.py
│       ├── position_store.py
│       └── wallet.py
├── tests/
├── .env.example
├── requirements.txt
└── REFACTOR_PLAN.md
```

`main.py` is the preferred entry point and runs `fra_bot.app`. `FRA_SingleLegStrategy_MultiExchange_Part10.py` is kept as the original reference script restored from Downloads.

## Requirements

- Python 3.9+
- Exchange API keys for any exchange you want to trade
- Optional Telegram bot token/chat ID for alerts

Install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Environment Setup

Create your local `.env` file from the example:

```bash
cp .env.example .env
```

Fill in only the exchanges you want to trade.

Important variables:

```env
LIVE_TRADING=false
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
BINANCE_API_KEY=
BINANCE_API_SECRET=
```

Dry-run is the default:

```env
LIVE_TRADING=false
```

Live trading requires:

```env
LIVE_TRADING=true
```

The real `.env` file is ignored by git.

## Running

Run the bot:

```bash
python3 main.py
```

The bot will:

- Load `.env`
- Create CCXT exchange clients for exchanges with API keys and enabled config
- Scan public funding-rate data
- Filter opportunities by funding rate, volume, timing, and slippage checks
- Open and close positions only if live trading is enabled

## Testing

Run unit tests:

```bash
python3 -m unittest discover -s tests -v
```

Run a syntax check:

```bash
python3 -m py_compile main.py $(find fra_bot tests -name '*.py' -print)
```

The current tests use fake exchange objects and a CCXT stub, so they do not call real exchanges or place orders.

## Logs And Output

Runtime logs are written to:

```text
fra_single_leg_bot.log
```

Trade CSV output is written to:

```text
fra_single_leg_trade_log.csv
```

Both are ignored by git.

## Current Exchange Support

Public funding-rate fetchers currently exist for:

- Binance
- Bitget
- Bybit
- Gate
- KuCoin
- MEXC
- BingX
- OKX

Trading is controlled by:

- credentials in `.env`
- `enabled` flags in `fra_bot/config/settings.py`
- `LIVE_TRADING`

## Development Notes

The codebase is being refactored from a single large script into smaller modules. See `REFACTOR_PLAN.md` for the current plan and completed steps.

Recommended next refactor:

- Move `open_single_leg()` and `close_single_leg()` from `fra_bot/app.py` into `fra_bot/trading/lifecycle.py`
- Split the large main loop into scan, lock-in, lifecycle dispatch, and safety-check helpers
- Add more dry-run lifecycle tests before changing live order behavior
