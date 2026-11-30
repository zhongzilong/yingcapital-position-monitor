from __future__ import annotations

import html
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import Settings
from .models import ACTION_LABELS, TradeEvent, decimal_text


def _format_order_time(milliseconds: int, timezone_name: str) -> str:
    try:
        selected_timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        selected_timezone = timezone.utc
    value = datetime.fromtimestamp(milliseconds / 1000, tz=timezone.utc)
    local = value.astimezone(selected_timezone)
    # 通知里用空格分隔日期与时间，比 ISO 的 T/+08:00 更易读。
    return local.strftime("%Y-%m-%d %H:%M:%S")


def _operation_text(event: TradeEvent) -> str:
    action = ACTION_LABELS[event.action]
    if event.action in {"BUY_DIRECTION", "SELL_DIRECTION"}:
        return f"{action}（开平待确认）"
    if event.action == "DIRECTION_UNCONFIRMED":
        side_label = "买入" if event.side == "BUY" else "卖出"
        possibilities = "开多或平空" if event.side == "BUY" else "开空或平多"
        return f"{action}（{side_label}；公开记录无法确认{possibilities}）"
    direction = "多" if event.action.endswith("LONG") else "空"
    return f"{action}（{direction}）"


def _card_template(action: str) -> str:
    if action in {"OPEN_LONG", "BUY_DIRECTION"}:
        return "green"
    if action in {"OPEN_SHORT", "SELL_DIRECTION"}:
        return "red"
    if action.startswith("CLOSE"):
        return "orange"
    return "blue"


def _event_fields(event: TradeEvent, settings: Settings) -> dict[str, str]:
    action = ACTION_LABELS[event.action]
    quote_asset = event.quote_asset or "USDT"
    notional_value = event.executed_qty * event.avg_price
    return {
        "title": f"【{settings.trader_name}】{action}提醒",
        "action": action,
        "trader_name": settings.trader_name,
        "symbol": event.symbol,
        "operation": _operation_text(event),
        "price": f"{decimal_text(event.avg_price)} {quote_asset}",
        "qty": decimal_text(event.executed_qty),
        "notional": f"{decimal_text(notional_value)} {quote_asset}",
        "order_type": event.order_type,
        "pnl": f"{decimal_text(event.total_pnl)} {quote_asset}",
        "operation_time": _format_order_time(
            event.operation_time, settings.timezone
        ),
        "portfolio_id": settings.portfolio_id,
        "source": "币安最新操作记录",
        "template": _card_template(event.action),
    }


def render_event(event: TradeEvent, settings: Settings) -> str:
    fields = _event_fields(event, settings)
    return chr(10).join(
        [
            fields["title"],
            f"交易员：{fields['trader_name']}",
            f"交易对：{fields['symbol']}",
            f"操作方向：{fields['operation']}",
            f"成交价格：{fields['price']}",
            f"成交数量：{fields['qty']}",
            f"成交价值：{fields['notional']}",
            f"订单类型：{fields['order_type']}",
            f"已实现盈亏：{fields['pnl']}",
            f"操作时间：{fields['operation_time']}",
            f"项目 ID：{fields['portfolio_id']}",
            f"数据源：{fields['source']}",
        ]
    )


def render_telegram_html(event: TradeEvent, settings: Settings) -> str:
    fields = _event_fields(event, settings)

    def esc(value: str) -> str:
        return html.escape(value, quote=False)

    rows = [
        ("交易员", fields["trader_name"]),
        ("交易对", fields["symbol"]),
        ("操作方向", fields["operation"]),
        ("成交价格", fields["price"]),
        ("成交数量", fields["qty"]),
        ("成交价值", fields["notional"]),
        ("订单类型", fields["order_type"]),
        ("已实现盈亏", fields["pnl"]),
        ("操作时间", fields["operation_time"]),
        ("项目 ID", fields["portfolio_id"]),
        ("数据源", fields["source"]),
    ]
    body = "\n".join(
        f"<b>{esc(label)}</b>：{esc(value)}" for label, value in rows
    )
    return f"<b>{esc(fields['title'])}</b>\n\n{body}"


def build_feishu_card(event: TradeEvent, settings: Settings) -> dict:
    fields = _event_fields(event, settings)
    lines = [
        f"**交易员**：{fields['trader_name']}",
        f"**交易对**：{fields['symbol']}",
        f"**操作方向**：{fields['operation']}",
        f"**成交价格**：{fields['price']}",
        f"**成交数量**：{fields['qty']}",
        f"**成交价值**：{fields['notional']}",
        f"**订单类型**：{fields['order_type']}",
        f"**已实现盈亏**：{fields['pnl']}",
        f"**操作时间**：{fields['operation_time']}",
        f"**项目 ID**：{fields['portfolio_id']}",
        f"**数据源**：{fields['source']}",
    ]
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": fields["template"],
            "title": {
                "tag": "plain_text",
                "content": fields["title"],
            },
        },
        "elements": [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": "\n".join(lines),
                },
            }
        ],
    }


class Notifier:
    def __init__(self, settings: Settings, *, timeout: float = 20) -> None:
        self.settings = settings
        self.timeout = timeout

    def send_telegram(self, event: TradeEvent) -> None:
        url = (
            "https://api.telegram.org/bot"
            f"{self.settings.telegram_bot_token}/sendMessage"
        )
        encoded = urllib.parse.urlencode(
            {
                "chat_id": self.settings.telegram_chat_id,
                "text": render_telegram_html(event, self.settings),
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
            }
        ).encode("utf-8")
        request = urllib.request.Request(url=url, data=encoded, method="POST")
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
        if not isinstance(result, dict) or result.get("ok") is not True:
            description = (
                result.get("description") if isinstance(result, dict) else "响应无效"
            )
            raise RuntimeError(f"Telegram 发送失败：{description}")

    def send_feishu(self, event: TradeEvent) -> None:
        payload = json.dumps(
            {
                "msg_type": "interactive",
                "card": build_feishu_card(event, self.settings),
            },
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            url=self.settings.feishu_webhook_url,
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            error.read()
            raise RuntimeError(f"飞书发送失败：HTTP {error.code}") from error
        if not isinstance(result, dict) or result.get("code") != 0:
            message = result.get("msg") if isinstance(result, dict) else "响应无效"
            raise RuntimeError(f"飞书发送失败：{message}")


# 兼容旧测试与导入路径。
TelegramNotifier = Notifier
