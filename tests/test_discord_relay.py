"""The Discord relay: which lines become alerts, and that they reach the real /webhook route."""

from __future__ import annotations

import pytest
from conftest import WEBHOOK_SECRET, Router, build, make_settings

from tvbot.discord_relay import RelayConfig, alerts_for, handle, load_config, main, parse_line

CHANNEL = 111
TRADER = 222


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("buy 10 AAPL", {"symbol": "AAPL", "action": "buy", "quantity": "10", "order_type": "market"}),
        ("SELL 2.5 $msft", {"symbol": "MSFT", "action": "sell", "quantity": "2.5", "order_type": "market"}),
        ("buy 5 BRK.B limit 410.25",
         {"symbol": "BRK.B", "action": "buy", "quantity": "5", "order_type": "limit", "limit_price": "410.25"}),
        ("  sell 3 spy @ 600 ",
         {"symbol": "SPY", "action": "sell", "quantity": "3", "order_type": "limit", "limit_price": "600"}),
    ],
)
def test_trade_lines(line, expected):
    assert parse_line(line) == expected


@pytest.mark.parametrize(
    "line",
    ["", "AAPL looks strong, buy 10 maybe", "buy AAPL", "buy -5 AAPL", "buy 10 AAPL now", "hold 10 AAPL",
     "buy 10 123", "buy 10 AAPL stop 180"],
)
def test_other_lines_are_ignored(line):
    assert parse_line(line) is None


def test_each_line_of_a_message_gets_its_own_alert_id():
    bodies = alerts_for("morning all\nbuy 10 AAPL\nsell 5 MSFT", 987, "s3cret-value-000000", broker="tradier")
    assert [b["alert_id"] for b in bodies] == ["discord-987-1", "discord-987-2"]
    assert all(b["secret"] == "s3cret-value-000000" and b["broker"] == "tradier" for b in bodies)


def config(**overrides):
    values = {"channel_id": CHANNEL, "webhook_url": "http://bot/webhook", "secret": WEBHOOK_SECRET,
              "allowed_authors": frozenset()}
    values.update(overrides)
    return RelayConfig(**values)


def relay(cfg, content="buy 1 AAPL", *, channel_id=CHANNEL, author_id=TRADER, author_is_bot=False):
    posted = []

    def post(url, body):
        posted.append((url, body))
        return 200, {"ok": True}

    handle(cfg, channel_id=channel_id, author_id=author_id, author_is_bot=author_is_bot, message_id=5,
           content=content, post=post)
    return posted


def test_only_the_configured_channel_is_read():
    assert relay(config(), channel_id=999) == []
    assert len(relay(config())) == 1


def test_bot_messages_are_ignored():
    assert relay(config(), author_is_bot=True) == []


def test_allowed_authors_limit_who_can_trade():
    cfg = config(allowed_authors=frozenset({TRADER}))
    assert relay(cfg, author_id=333) == []
    assert len(relay(cfg, author_id=TRADER)) == 1


def test_a_relayed_line_reaches_the_bot_and_comes_back_as_a_dry_run_order():
    client, _ = build(make_settings(), Router())

    def post(url, body):
        response = client.post("/webhook", json=body)
        return response.status_code, response.json()

    results = handle(config(), channel_id=CHANNEL, author_id=TRADER, author_is_bot=False, message_id=42,
                     content="buy 2 AAPL limit 190.5", post=post)
    assert len(results) == 1
    status, answer = results[0]
    assert status == 200
    assert answer["dry_run"] is True
    order = answer["request"]["json"]
    assert (order["symbol"], order["qty"], order["side"], order["type"], order["limit_price"]) == (
        "AAPL", "2", "buy", "limit", "190.5")


def test_load_config_names_what_is_missing():
    with pytest.raises(SystemExit, match="DISCORD_BOT_TOKEN, DISCORD_CHANNEL_ID"):
        load_config({"WEBHOOK_SECRET": WEBHOOK_SECRET})
    cfg = load_config({"DISCORD_BOT_TOKEN": "t", "DISCORD_CHANNEL_ID": "111", "WEBHOOK_SECRET": WEBHOOK_SECRET,
                       "DISCORD_ALLOWED_AUTHOR_IDS": "222, 333"})
    assert cfg.allowed_authors == frozenset({222, 333})
    assert cfg.webhook_url == "http://127.0.0.1:8000/webhook"


def test_parse_flag_prints_bodies_without_the_secret(capsys):
    main(["--parse", "buy 10 AAPL"])
    out = capsys.readouterr().out
    assert '"symbol": "AAPL"' in out
    assert '"secret": "<WEBHOOK_SECRET>"' in out
