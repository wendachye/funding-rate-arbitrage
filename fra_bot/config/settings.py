from __future__ import annotations

import os


def _load_dotenv_file(path: str = ".env"):
    """Load simple KEY=VALUE pairs into os.environ if python-dotenv is absent."""
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except Exception:
        pass


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


_load_dotenv_file()

# =============================================================================
# ⬇⬇⬇  EXCHANGE API KEYS  ⬇⬇⬇
# =============================================================================
# Only exchanges with API keys will be used for TRADING.
# All 10 exchanges are always used for DATA scanning.
# To add a new exchange for trading: set its API keys in .env.

EXCHANGE_KEYS = {
    "BINANCE": {
        "api_key": _env("BINANCE_API_KEY"),
        "api_secret": _env("BINANCE_API_SECRET"),
        "position_mode": "hedge",  # Binance: positionSide required
    },
    "BITGET": {
        "api_key": _env("BITGET_API_KEY"),
        "api_secret": _env("BITGET_API_SECRET"),
        "passphrase": _env("BITGET_PASSPHRASE"),
        "position_mode": "hedge",  # Bitget: holdSide required
    },
    "BYBIT": {
        "api_key": _env("BYBIT_API_KEY"),
        "api_secret": _env("BYBIT_API_SECRET"),
        "position_mode": "oneway",
    },
    "GATE": {
        "api_key": _env("GATE_API_KEY"),
        "api_secret": _env("GATE_API_SECRET"),
        "position_mode": "oneway",
    },
    "KUCOIN": {
        "api_key": _env("KUCOIN_API_KEY"),
        "api_secret": _env("KUCOIN_API_SECRET"),
        "passphrase": _env("KUCOIN_PASSPHRASE"),
        "position_mode": "oneway",
    },
    "BINGX": {
        "api_key": _env("BINGX_API_KEY"),
        "api_secret": _env("BINGX_API_SECRET"),
        "position_mode": "hedge",
    },
    "OKX": {
        "api_key": _env("OKX_API_KEY"),
        "api_secret": _env("OKX_API_SECRET"),
        "passphrase": _env("OKX_PASSPHRASE"),
        "position_mode": "oneway",
    },
    "MEXC": {
        "api_key": _env("MEXC_API_KEY"),
        "api_secret": _env("MEXC_API_SECRET"),
        "position_mode": "oneway",
    },
}

# =============================================================================
# GLOBAL SETTINGS (apply to all exchanges)
# =============================================================================

# --- Dry run mode ---
# True: Simulate trades (no real orders placed)
# False: Place real orders
DRY_RUN = not _env_bool("LIVE_TRADING", False)

# =============================================================================
# PER-EXCHANGE CONFIGURATION
# =============================================================================
# Each exchange has its own independent settings. This allows you to:
# - Enable/disable trading on each exchange individually
# - Set different margin, leverage, timing for each exchange
# - Control order book checks and FR polling per exchange
#
# If an exchange is not listed here OR "enabled" is False, the bot will
# still SCAN it for FR data but will NOT trade on it.
# =============================================================================

# --- DEFAULT values (used when an exchange doesn't specify a setting) ---
# NOTE: All settings should be explicitly defined per exchange below.
# This dict exists only as a fallback to prevent errors.
# =============================================================================
# EXCHANGE CONFIG SETTINGS EXPLANATION:
# =============================================================================
# enabled:              True/False - Enable trading on this exchange
# margin_usdt:          USDT margin per position (e.g., 140)
# leverage:             Futures leverage multiplier (1 = 1x, no leverage)
# max_positions:        Max concurrent positions on this exchange (e.g., 1)
# min_fr_pct:           Minimum |funding rate| % to trade (e.g., 1.5)
# entry_seconds_before: Seconds before funding to enter (e.g., 1.5 = T-1.5s)
# exit_delay:           Seconds after funding to close (when fr_poll_exit=False)
# fr_poll_exit:         True = poll funding history to confirm FR, then close
# fr_poll_timeout:      Max seconds to wait for FR confirmation (e.g., 5)
# fr_poll_interval:     Seconds between FR polls (e.g., 0.3)
# orderbook_check:      True = check order book slippage before trading
# orderbook_depth:      Number of order book levels to fetch (e.g., 20)
# taker_fee_pct:        Taker fee % per order (e.g., 0.06)
# min_profit_factor:    FR gain must exceed (cost × this) (e.g., 1.3 = 30% margin)
# max_entry_slippage_pct: Max estimated entry slippage % (0=disabled)
# max_exit_slippage_pct:  Max estimated exit slippage % (0=disabled)
# max_total_slippage_pct: Max estimated entry+exit slippage cost % (0=disabled)
# max_total_cost_pct:     Max estimated slippage+fees cost % (0=disabled)
# min_volume_usdt_24h:  Min 24h USDT volume to trade (0=disabled, 50000000=50M)
# max_position_usdt:    Max position size for order book sizing (0=fixed margin)
#                       Bot tries this amount, reduces if slippage too high
_DEFAULTS = {}

EXCHANGE_CONFIG = {
    "BINANCE": {
        "enabled":              True,
        "margin_usdt":          140,
        "leverage":             1,
        "max_positions":        1,
        "min_fr_pct":           1.3,
        "entry_seconds_before": 1.5,
        "exit_delay":           0,

        "fr_poll_exit":         True,
        "fr_poll_timeout":      5,
        "fr_poll_interval":     0.3,
        "orderbook_check":      True,
        "orderbook_depth":      20,
        "taker_fee_pct":        0.06,
        "min_profit_factor":    1.2,
        "max_entry_slippage_pct": 1.0,
        "max_exit_slippage_pct": 1.5,
        "max_total_slippage_pct": 2.5,
        "max_total_cost_pct":   3.0,

        # --- Volume filter: min 24h USDT volume to trade (0 = disabled) ---
        "min_volume_usdt_24h":  50000000,

        # --- Max position for order book sizing (0 = use fixed margin_usdt) ---
        "max_position_usdt":    280,
    },
    "BYBIT": {
        "enabled":              True,
        "margin_usdt":          100,
        "leverage":             1,
        "max_positions":        1,
        "min_fr_pct":           1.0,
        "entry_seconds_before": 1.5,
        "exit_delay":           11,

        "fr_poll_exit":         False,
        "fr_poll_timeout":      7,
        "fr_poll_interval":     0.3,
        "orderbook_check":      True,
        "orderbook_depth":      20,
        "taker_fee_pct":        0.06,
        "min_profit_factor":    1.2,
        "max_entry_slippage_pct": 1.0,
        "max_exit_slippage_pct": 1.5,
        "max_total_slippage_pct": 2.5,
        "max_total_cost_pct":   3.0,

        "min_volume_usdt_24h":  20000000,
        "max_position_usdt":    100,
    },
    "BITGET": {
        "enabled":              True,
        "margin_usdt":          100,
        "leverage":             1,
        "max_positions":        1,
        "min_fr_pct":           1.3,
        "entry_seconds_before": 1.5,
        "exit_delay":           0,

        "fr_poll_exit":         True,
        "fr_poll_timeout":      5,
        "fr_poll_interval":     0.3,
        "orderbook_check":      True,
        "orderbook_depth":      20,
        "taker_fee_pct":        0.06,
        "min_profit_factor":    1.2,
        "max_entry_slippage_pct": 1.0,
        "max_exit_slippage_pct": 1.5,
        "max_total_slippage_pct": 2.5,
        "max_total_cost_pct":   3.0,

        "min_volume_usdt_24h":  50000000,
        "max_position_usdt":    100,
    },
    "GATE": {
        "enabled":              True,
        "margin_usdt":          100,
        "leverage":             1,
        "max_positions":        1,
        "min_fr_pct":           1.0,
        "entry_seconds_before": 1.5,
        "exit_delay":           3,       # Gate settles slowly — CS confirmed

        "fr_poll_exit":         True,
        "fr_poll_timeout":      5,
        "fr_poll_interval":     0.3,
        "orderbook_check":      True,
        "orderbook_depth":      20,
        "taker_fee_pct":        0.06,
        "min_profit_factor":    4,
        "max_entry_slippage_pct": 1.0,
        "max_exit_slippage_pct": 1.5,
        "max_total_slippage_pct": 2.5,
        "max_total_cost_pct":   3.0,

        "min_volume_usdt_24h":  30000000,
        "max_position_usdt":    100,
    },
    "KUCOIN": {
        "enabled":              True,
        "margin_usdt":          100,
        "leverage":             1,
        "max_positions":        1,
        "min_fr_pct":           1.0,
        "entry_seconds_before": 1.5,
        "exit_delay":           1,

        "fr_poll_exit":         True,
        "fr_poll_timeout":      10,
        "fr_poll_interval":     0.3,
        "orderbook_check":      True,
        "orderbook_depth":      20,
        "taker_fee_pct":        0.06,
        "min_profit_factor":    1.3,
        "max_entry_slippage_pct": 1.0,
        "max_exit_slippage_pct": 1.5,
        "max_total_slippage_pct": 2.5,
        "max_total_cost_pct":   3.0,

        "min_volume_usdt_24h":  11111121,
        "max_position_usdt":    100,
    },
    "BINGX": {
        "enabled":              False,
        "margin_usdt":          140,
        "leverage":             1,
        "max_positions":        1,
        "min_fr_pct":           1.5,
        "entry_seconds_before": 1.5,
        "exit_delay":           0,

        "fr_poll_exit":         True,
        "fr_poll_timeout":      5,
        "fr_poll_interval":     0.3,
        "orderbook_check":      False,
        "orderbook_depth":      20,
        "taker_fee_pct":        0.06,
        "min_profit_factor":    1.3,
        "max_entry_slippage_pct": 0,
        "max_exit_slippage_pct": 0,
        "max_total_slippage_pct": 0,
        "max_total_cost_pct":   0,

        "min_volume_usdt_24h":  50000000,
        "max_position_usdt":    140,
    },
    "OKX": {
        "enabled":              False,
        "margin_usdt":          140,
        "leverage":             1,
        "max_positions":        1,
        "min_fr_pct":           1.5,
        "entry_seconds_before": 1.5,
        "exit_delay":           0,

        "fr_poll_exit":         True,
        "fr_poll_timeout":      30,
        "fr_poll_interval":     0.3,
        "orderbook_check":      False,
        "orderbook_depth":      20,
        "taker_fee_pct":        0.06,
        "min_profit_factor":    1.3,
        "max_entry_slippage_pct": 0,
        "max_exit_slippage_pct": 0,
        "max_total_slippage_pct": 0,
        "max_total_cost_pct":   0,

        "min_volume_usdt_24h":  0,
        "max_position_usdt":    0,
    },
    "MEXC": {
        "enabled":              False,
        "margin_usdt":          140,
        "leverage":             1,
        "max_positions":        1,
        "min_fr_pct":           1.5,
        "entry_seconds_before": 1.5,
        "exit_delay":           0,

        "fr_poll_exit":         True,
        "fr_poll_timeout":      30,
        "fr_poll_interval":     0.3,
        "orderbook_check":      False,
        "orderbook_depth":      20,
        "taker_fee_pct":        0.06,
        "min_profit_factor":    1.3,
        "max_entry_slippage_pct": 0,
        "max_exit_slippage_pct": 0,
        "max_total_slippage_pct": 0,
        "max_total_cost_pct":   0,
    },
}


def _xcfg(exchange_name: str, key: str):
    """Get a per-exchange config value. Falls back to _DEFAULTS if not set."""
    ex_cfg = EXCHANGE_CONFIG.get(exchange_name.upper(), {})
    if key in ex_cfg:
        return ex_cfg[key]
    return _DEFAULTS[key]


# Automatically detect which exchanges are ENABLED for trading
# (must have API keys AND be enabled in EXCHANGE_CONFIG)
TRADEABLE_EXCHANGES = [
    ex for ex, cfg in EXCHANGE_KEYS.items()
    if cfg.get("api_key") and _xcfg(ex, "enabled")
]

# --- Scan start time (MM:SS within each hour) ---
# Bot sleeps until this time each hour, then starts active scanning.
# Format: "MM:SS" — e.g. "50:00" = start at XX:50:00, "55:30" = start at XX:55:30
# Set to "00:00" to scan the entire hour (no idle period).
SCAN_START_MMSS = "59:30"

# --- Scan interval (seconds) ---
# How often to re-scan all exchanges for new opportunities.
CHECK_EVERY_SECONDS = 10

# --- Lock-in window (seconds before funding) ---
# Once a good opportunity is found and funding is within this window,
# the bot locks in and stops scanning. No switching to other coins after this.
# e.g., 60 = lock in when funding is 60s away
PREPARE_SECONDS_BEFORE = 15

# =============================================================================
# MONITORING & LOGGING
# =============================================================================

HEARTBEAT_INTERVAL_SECONDS = 600
LOG_FILE = "fra_single_leg_bot.log"
MAX_LOSS_PERCENT = 20.0
TRADE_LOG_CSV = "fra_single_leg_trade_log.csv"

# =============================================================================
# TELEGRAM NOTIFICATIONS
# =============================================================================

# --- Enable/disable Telegram alerts ---
# True: Send notifications for trades, errors, position changes
# False: No Telegram notifications
TELEGRAM_ENABLED = True
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")

# =============================================================================
# NETWORK
# =============================================================================

TIMEOUT_SECONDS = 15
UA = "Mozilla/5.0 (FundingRateArbBot/2.0)"

# =============================================================================
# DATA SETTINGS (used by fetchers)
# =============================================================================

USE_WATCH_LIST = False
WATCH_LIST = []
EXCLUDE_LIST = []
GLOBAL_ALIASES = {}
ALLOWED_INTERVALS = {3600: "1hr", 14400: "4hr", 28800: "8hr"}
INTERVAL_LABELS = {3600: "1hr", 14400: "4hr", 28800: "8hr"}
