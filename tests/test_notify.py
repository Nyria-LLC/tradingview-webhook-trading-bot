"""The optional Telegram message: when it is sent, what it says, and that it never changes the answer."""

from __future__ import annotations

import httpx
import pytest
from conftest import (
    WEBHOOK_SECRET,
    FakeBroker,
    Router,
    alert,
    assert_no_secrets,
    body_json,
    build,
    make_settings,
    raising,
    reply,
)

from tvbot.brokers.base import BrokerRejected
from tvbot.config import ConfigError
from tvbot.notify import describe

TOKEN = "123456:fake-telegram-token-0001"
CHAT = "-1001234567890"
SEND_PATH = f"/bot{TOKEN}/sendMessage"


def telegram_router(*replies: dict) -> Router:
    return Router().on("POST", SEND_PATH, *(replies or (reply(200, {"ok": True}),)))


def telegram_app(router: Router, **env: str):
    settings = make_settings(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_CHAT_ID=CHAT, **env)
    return build(settings, router)


def live_fake(router: Router, **broker_kwargs):
    client, app = telegram_app(router, DRY_RUN="false", DEDUPE_SECONDS="30")
    broker = FakeBroker(app.state.settings, **broker_kwargs)
    app.state.brokers["alpaca"] = broker
    return client, app, broker


def texts(router: Router) -> list[str]:
    return [body_json(r)["text"] for r in router.sent("POST", SEND_PATH)]


def test_no_message_without_telegram_settings():
    router = Router()
    client, _ = build(make_settings(), router)
    assert client.post("/webhook", json=alert()).status_code == 200
    assert router.requests == []


def test_a_dry_run_alert_sends_one_message_to_the_chat():
    router = telegram_router()
    client, _ = telegram_app(router)
    response = client.post("/webhook", json=alert())
    assert response.status_code == 200
    assert response.json()["dry_run"] is True
    sent = router.sent("POST", SEND_PATH)
    assert len(sent) == 1
    assert sent[0].url.host == "api.telegram.org"
    assert body_json(sent[0])["chat_id"] == CHAT
    assert texts(router) == ["tvbot: buy 1 AAPL market at Alpaca: dry run, nothing sent"]


def test_an_accepted_order_names_the_order_id():
    router = telegram_router()
    client, _, broker = live_fake(router)
    assert client.post("/webhook", json=alert(alert_id="a1")).status_code == 200
    assert broker.sent == 1
    assert texts(router) == ["tvbot: buy 1 AAPL market at Alpaca: order accepted, order id fake-1"]


def test_a_broker_refusal_is_reported_with_its_reason():
    def refuse(prepared, intent, cid):
        raise BrokerRejected(403, "insufficient buying power")

    router = telegram_router()
    client, _, _ = live_fake(router, on_send=refuse)
    response = client.post("/webhook", json=alert(alert_id="a2"))
    assert response.status_code == 424
    assert texts(router) == ["tvbot: buy 1 AAPL market at Alpaca: refused (insufficient buying power)"]


def test_an_alert_with_the_right_secret_but_a_bad_field_is_reported():
    router = telegram_router()
    client, _ = telegram_app(router)
    assert client.post("/webhook", json=alert(action="hold")).status_code == 422
    assert texts(router) == ["tvbot: alert refused (action must be buy or sell)"]


@pytest.mark.parametrize("payload", [alert(secret="wrong-secret-000000"), {"symbol": "AAPL"}])
def test_no_message_for_a_wrong_or_missing_secret(payload):
    router = telegram_router()
    client, _ = telegram_app(router)
    assert client.post("/webhook", json=payload).status_code == 401
    assert router.requests == []


def test_no_message_for_a_body_that_is_not_json():
    router = telegram_router()
    client, _ = telegram_app(router)
    assert client.post("/webhook", content=b"buy AAPL").status_code == 400
    assert router.requests == []


def test_a_duplicate_sends_no_second_message():
    router = telegram_router()
    client, _, broker = live_fake(router)
    body = alert(alert_id="same")
    assert client.post("/webhook", json=body).status_code == 200
    second = client.post("/webhook", json=body)
    assert second.json() == {"ok": True, "duplicate": True}
    assert broker.sent == 1
    assert len(texts(router)) == 1


@pytest.mark.parametrize(
    "failure",
    [reply(500, {"ok": False}), reply(401, {"ok": False, "description": "Unauthorized"}),
     raising(httpx.ConnectError("down"))],
)
def test_a_failed_telegram_send_never_changes_the_answer(failure, caplog):
    router = telegram_router(failure)
    client, _, broker = live_fake(router)
    response = client.post("/webhook", json=alert(alert_id="a3"))
    assert response.status_code == 200
    assert response.json()["order_id"] == "fake-1"
    assert broker.sent == 1
    assert "telegram message not sent" in caplog.text


def test_the_token_and_webhook_secret_stay_out_of_logs_and_messages(caplog):
    router = telegram_router(raising(httpx.ConnectError(f"https://api.telegram.org/bot{TOKEN}/sendMessage")))
    client, _ = telegram_app(router)
    client.post("/webhook", json=alert())
    assert "telegram message not sent: ConnectError" in caplog.text
    assert_no_secrets(caplog, *texts(router), secrets=[TOKEN, WEBHOOK_SECRET])


@pytest.mark.parametrize("env", [{"TELEGRAM_BOT_TOKEN": TOKEN}, {"TELEGRAM_CHAT_ID": CHAT}])
def test_token_and_chat_must_be_set_together(env):
    with pytest.raises(ConfigError, match="set together"):
        make_settings(**env)


def test_describe_skips_duplicates():
    assert describe(None, 200, {"ok": True, "duplicate": True}) is None
