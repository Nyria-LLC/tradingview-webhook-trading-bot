"""Optional Telegram message for each authenticated alert.

The message goes out after the webhook has answered, so it never adds to TradingView's
three-second limit, and a failed send never changes what the bot answered or did.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .brokers.base import OrderIntent, dec_str

logger = logging.getLogger("tvbot")

TELEGRAM_API = "https://api.telegram.org"
MAX_TEXT = 1000
LABELS = {"alpaca": "Alpaca", "tradier": "Tradier", "tastytrade": "tastytrade", "schwab": "Charles Schwab"}


def describe(intent: OrderIntent | None, status: int, body: dict[str, Any]) -> str | None:
    """The message text for one answered alert, or None when nothing should be sent."""
    if body.get("duplicate"):
        return None
    if intent is None:
        return f"tvbot: alert refused ({body.get('error', 'unknown error')})"
    order = f"{intent.side} {dec_str(intent.quantity)} {intent.symbol} {intent.order_type}"
    where = LABELS.get(intent.broker, intent.broker)
    if body.get("dry_run"):
        outcome = "dry run, nothing sent"
    elif body.get("ok"):
        outcome = f"order accepted, order id {body.get('order_id') or 'none given'}"
    elif status == 504:
        outcome = body.get("error", "outcome unknown")
    else:
        outcome = f"refused ({body.get('error', 'unknown error')})"
    return f"tvbot: {order} at {where}: {outcome}"


class TelegramNotifier:
    """Posts one plain-text message per call to a Telegram chat through the Bot API."""

    def __init__(self, token: str, chat_id: str, client: httpx.Client, scrub: Any) -> None:
        self._url = f"{TELEGRAM_API}/bot{token}/sendMessage"
        self._chat_id = chat_id
        self._client = client
        self._scrub = scrub

    def send(self, text: str) -> None:
        try:
            response = self._client.post(
                self._url,
                json={"chat_id": self._chat_id, "text": self._scrub(text)[:MAX_TEXT]},
            )
            if response.status_code != 200:
                logger.warning("telegram message not sent: status %s", response.status_code)
        except Exception as exc:  # the alert is already answered; only the message is lost
            try:
                logger.warning("telegram message not sent: %s", type(exc).__name__)
            except Exception:
                pass
