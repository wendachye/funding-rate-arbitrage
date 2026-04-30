from __future__ import annotations

from datetime import datetime

import requests

from fra_bot.config.settings import (
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
    TELEGRAM_ENABLED,
)


def send_telegram(msg: str):
    if not TELEGRAM_ENABLED or not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": msg,
                                 "parse_mode": "HTML"},
                      timeout=5)
    except Exception:
        pass


def notify_position_opened(symbol, exchange, side, rate_pct,
                           price, qty, margin_usdt,
                           balance_before=0.0, volume_usdt_24h=0.0):
    side_emoji = "🔻" if side == "sell" else "🔺"
    side_label = "SHORT" if side == "sell" else "LONG"
    vol_str = (f"${volume_usdt_24h/1_000_000:.2f}M"
               if volume_usdt_24h >= 1_000_000
               else f"${volume_usdt_24h:,.0f}")
    msg = (f"🟢 <b>SINGLE-LEG FRA OPENED</b>\n"
           f"Coin: <b>{symbol}</b>\n"
           f"\n"
           f"{side_emoji} <b>{side_label}</b> on {exchange}\n"
           f"  FR: {rate_pct:+.4f}%\n"
           f"  Price: ${price:.6f}\n"
           f"  Qty: {qty}\n"
           f"  Margin: ${margin_usdt:.2f}\n"
           f"  24H Vol: {vol_str}\n"
           f"\n"
           f"💰 Balance before: <b>${balance_before:.2f}</b>\n"
           f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    send_telegram(msg)


def notify_position_closed(symbol, exchange, side, reason="FR collected",
                           balance_before=0.0, balance_after=0.0,
                           entry_price=0.0, close_price=0.0,
                           qty=0.0, closed_pnl=0.0, fr_gain=0.0,
                           fr_source="est", rate_pct=0.0,
                           total_fees=0.0, entry_fee=0.0, close_fee=0.0,
                           net_result=0.0, margin_usdt=0.0,
                           volume_usdt_24h=0.0):
    side_label = "SHORT" if side == "sell" else "LONG"
    win_loss = "✅ WIN" if net_result >= 0 else "❌ LOSS"
    vol_str = (f"${volume_usdt_24h/1_000_000:.2f}M"
               if volume_usdt_24h >= 1_000_000
               else f"${volume_usdt_24h:,.0f}")

    msg = (f"🔴 <b>SINGLE-LEG FRA CLOSED</b>\n"
           f"Coin: <b>{symbol}</b>\n"
           f"{side_label} on {exchange}\n"
           f"Reason: {reason}\n"
           f"\n"
           f"FR: {rate_pct:+.4f}%\n"
           f"Entry Price: ${entry_price:.6f}\n"
           f"Exit Price : ${close_price:.6f}\n"
           f"Margin: ${margin_usdt:.2f}\n"
           f"24H Vol: {vol_str}\n"
           f"\n"
           f"💰 <b>Balance ({exchange}):</b>\n"
           f"  Before: ${balance_before:.2f}\n"
           f"  After:  ${balance_after:.2f}\n"
           f"  <b>Net: ${net_result:+.4f} {win_loss}</b>\n"
           f"\n"
           f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    send_telegram(msg)


def notify_trade_failed(symbol, error_msg, stage="", side=""):
    msg = (f"⚠️ <b>TRADE FAILED</b>\n"
           f"Coin: {symbol}\n"
           f"Stage: {stage}\n"
           f"Side: {side}\n"
           f"Error: {error_msg}\n"
           f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    send_telegram(msg)
