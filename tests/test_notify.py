from __future__ import annotations

import json
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from yingcapital_monitor.config import Settings
from yingcapital_monitor.models import TradeEvent
from yingcapital_monitor.notify import Notifier


def settings() -> Settings:
    return Settings(
        portfolio_id="5075281354358777856",
        trader_name="熬鹰资本",
        timezone="America/New_York",
        state_path=Path(".runtime/test.json"),
        telegram_bot_token="token",
        telegram_chat_id="chat",
        feishu_webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test",
    )


def event() -> TradeEvent:
    return TradeEvent(
        order_fingerprint="notify-test",
        action="OPEN_LONG",
        symbol="BTCUSDT",
        base_asset="BTC",
        quote_asset="USDT",
        side="BUY",
        position_side="LONG",
        order_type="MARKET",
        executed_qty=Decimal("1"),
        avg_price=Decimal("100"),
        total_pnl=Decimal("0"),
        order_time=1000,
        order_update_time=1000,
    )


class NotifyTests(unittest.TestCase):
    def test_send_feishu_posts_text_payload(self) -> None:
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self) -> bytes:
                return json.dumps({"code": 0, "msg": "success"}).encode("utf-8")

        captured: dict[str, object] = {}

        def fake_urlopen(request, timeout=20):
            captured["url"] = request.full_url
            captured["body"] = request.data
            captured["content_type"] = request.headers.get("Content-type")
            return FakeResponse()

        with patch(
            "yingcapital_monitor.notify.urllib.request.urlopen",
            side_effect=fake_urlopen,
        ):
            Notifier(settings()).send_feishu(event())

        self.assertEqual(
            captured["url"],
            "https://open.feishu.cn/open-apis/bot/v2/hook/test",
        )
        self.assertIn("application/json", str(captured["content_type"]))
        payload = json.loads(captured["body"].decode("utf-8"))
        self.assertEqual(payload["msg_type"], "text")
        self.assertIn("熬鹰资本", payload["content"]["text"])
        self.assertIn("BTCUSDT", payload["content"]["text"])

    def test_send_feishu_rejects_nonzero_code(self) -> None:
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self) -> bytes:
                return json.dumps({"code": 19024, "msg": "denied"}).encode("utf-8")

        with patch(
            "yingcapital_monitor.notify.urllib.request.urlopen",
            return_value=FakeResponse(),
        ):
            with self.assertRaisesRegex(RuntimeError, "飞书发送失败"):
                Notifier(settings()).send_feishu(event())


if __name__ == "__main__":
    unittest.main()
