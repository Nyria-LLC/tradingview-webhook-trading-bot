"""Read trade lines from one Discord channel and send each one to the bot's /webhook.

Run it next to the bot:  python -m tvbot.discord_relay
Try the parser alone:    python -m tvbot.discord_relay --parse "buy 10 AAPL"

A line counts only when it is exactly `buy|sell <quantity> <symbol>`, optionally followed by
`limit <price>` or `@ <price>`. Every other line is ignored, so chat in the channel never trades.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx

LINE = re.compile(
    r"^\s*(?P<action>buy|sell)\s+(?P<qty>[0-9]+(?:\.[0-9]+)?)\s+\$?(?P<symbol>[A-Za-z][A-Za-z0-9.]{0,9})"
    r"(?:\s+(?:limit\s+|@\s*)(?P<price>[0-9]+(?:\.[0-9]+)?))?\s*$",
    re.IGNORECASE,
)
DEFAULT_URL = "http://127.0.0.1:8000/webhook"
SECRET_PLACEHOLDER = "<WEBHOOK_SECRET>"


@dataclass(frozen=True)
class RelayConfig:
    channel_id: int
    webhook_url: str
    secret: str
    allowed_authors: frozenset[int]
    broker: str | None = None


def parse_line(text: str) -> dict[str, Any] | None:
    """One line of chat as alert fields, or None when the line is not a trade line."""
    match = LINE.match(text)
    if not match:
        return None
    fields: dict[str, Any] = {
        "symbol": match["symbol"].upper(),
        "action": match["action"].lower(),
        "quantity": match["qty"],
        "order_type": "market",
    }
    if match["price"]:
        fields["order_type"] = "limit"
        fields["limit_price"] = match["price"]
    return fields


def alerts_for(message: str, message_id: int, secret: str, broker: str | None = None) -> list[dict[str, Any]]:
    """Every trade line in a message as a /webhook body. alert_id makes each line's body unique."""
    bodies = []
    for index, line in enumerate(message.splitlines()):
        fields = parse_line(line)
        if fields is None:
            continue
        body = {"secret": secret, "alert_id": f"discord-{message_id}-{index}", **fields}
        if broker:
            body["broker"] = broker
        bodies.append(body)
    return bodies


def handle(
    config: RelayConfig,
    *,
    channel_id: int,
    author_id: int,
    author_is_bot: bool,
    message_id: int,
    content: str,
    post: Callable[[str, dict[str, Any]], tuple[int, Any]],
) -> list[tuple[int, Any]]:
    """Send a Discord message's trade lines to the bot; returns each (status, answer)."""
    if channel_id != config.channel_id or author_is_bot:
        return []
    if config.allowed_authors and author_id not in config.allowed_authors:
        return []
    return [post(config.webhook_url, body) for body in alerts_for(content, message_id, config.secret, config.broker)]


def _ids(raw: str) -> frozenset[int]:
    return frozenset(int(part) for part in raw.replace(" ", "").split(",") if part)


def load_config(environ: Mapping[str, str]) -> RelayConfig:
    missing = [name for name in ("DISCORD_BOT_TOKEN", "DISCORD_CHANNEL_ID", "WEBHOOK_SECRET") if not environ.get(name)]
    if missing:
        raise SystemExit("set " + ", ".join(missing))
    return RelayConfig(
        channel_id=int(environ["DISCORD_CHANNEL_ID"]),
        webhook_url=environ.get("TVBOT_WEBHOOK_URL") or DEFAULT_URL,
        secret=environ["WEBHOOK_SECRET"],
        allowed_authors=_ids(environ.get("DISCORD_ALLOWED_AUTHOR_IDS", "")),
        broker=environ.get("DISCORD_BROKER") or None,
    )


def _post(url: str, body: dict[str, Any]) -> tuple[int, Any]:
    try:
        response = httpx.post(url, json=body, timeout=130)
    except httpx.HTTPError as exc:
        return 0, {"ok": False, "error": f"bot not reachable: {type(exc).__name__}"}
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, response.text[:300]


def run(config: RelayConfig, token: str) -> None:  # pragma: no cover - needs a live Discord connection
    try:
        import discord
    except ImportError:
        raise SystemExit('install the extra first: python -m pip install ".[discord]"') from None
    from starlette.concurrency import run_in_threadpool

    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents)

    @client.event
    async def on_ready() -> None:
        print(f"reading channel {config.channel_id} as {client.user}; sending to {config.webhook_url}", flush=True)

    @client.event
    async def on_message(message: Any) -> None:
        results = await run_in_threadpool(
            handle,
            config,
            channel_id=message.channel.id,
            author_id=message.author.id,
            author_is_bot=message.author.bot,
            message_id=message.id,
            content=message.content,
            post=_post,
        )
        for status, answer in results:
            print(f"message {message.id}: {status} {json.dumps(answer)}", flush=True)

    client.run(token, log_handler=None)


def main(argv: Iterable[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m tvbot.discord_relay", description=__doc__.splitlines()[0])
    parser.add_argument("--parse", metavar="TEXT", help="print the /webhook bodies TEXT would send, then exit")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.parse is not None:
        bodies = alerts_for(args.parse.replace("\\n", "\n"), 0, SECRET_PLACEHOLDER)
        print(json.dumps(bodies, indent=2) if bodies else "no trade line found")
        return
    from dotenv import load_dotenv

    load_dotenv()
    run(load_config(os.environ), os.environ["DISCORD_BOT_TOKEN"])


if __name__ == "__main__":
    main(sys.argv[1:])
