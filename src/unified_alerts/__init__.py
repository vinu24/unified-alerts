"""
unified-alerts: Clean, unified alerts for Slack and Telegram with zero dependencies.
"""

from importlib import import_module

from unified_alerts.drivers.http import HTTPTransport
from unified_alerts.enums import AlertLevel
from unified_alerts.manager import (
    AlertManager,
    DeliveryResult,
    get_default_manager,
    register_driver_factory,
    set_default_manager,
)
from unified_alerts.message import Alert, AlertAction, AlertField, AlertMessage

_DRIVER_EXPORTS = {
    "ConsoleDriver": ("unified_alerts.drivers.console", "ConsoleDriver"),
    "DiscordBotDriver": ("unified_alerts.drivers.discord_bot", "DiscordBotDriver"),
    "DiscordWebhookDriver": ("unified_alerts.drivers.discord_webhook", "DiscordWebhookDriver"),
    "GoogleChatBotDriver": ("unified_alerts.drivers.google_chat_bot", "GoogleChatBotDriver"),
    "GoogleChatWebhookDriver": (
        "unified_alerts.drivers.google_chat_webhook",
        "GoogleChatWebhookDriver",
    ),
    "MemoryDriver": ("unified_alerts.drivers.memory", "MemoryDriver"),
    "SlackBotDriver": ("unified_alerts.drivers.slack_bot", "SlackBotDriver"),
    "SlackWebhookDriver": ("unified_alerts.drivers.slack_webhook", "SlackWebhookDriver"),
    "TelegramDriver": ("unified_alerts.drivers.telegram", "TelegramDriver"),
}


def __getattr__(name: str):
    export = _DRIVER_EXPORTS.get(name)
    if export is None:
        raise AttributeError(
            f"module 'unified_alerts' has no attribute '{name}'")
    module_name, class_name = export
    value = getattr(import_module(module_name), class_name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(_DRIVER_EXPORTS))


def send_alert(
    title: str,
    text: str | None = None,
    level: AlertLevel = AlertLevel.INFO,
    **fields,
) -> dict[str, bool]:
    """Quick one-line alert sender."""
    msg = AlertMessage(title=title, text=text, level=level)
    for k, v in fields.items():
        msg.field(k, v)
    return msg.send()


__all__ = [
    "Alert",
    "AlertAction",
    "AlertField",
    "AlertLevel",
    "AlertManager",
    "AlertMessage",
    "ConsoleDriver",
    "DeliveryResult",
    "DiscordBotDriver",
    "DiscordWebhookDriver",
    "GoogleChatBotDriver",
    "GoogleChatWebhookDriver",
    "HTTPTransport",
    "MemoryDriver",
    "SlackBotDriver",
    "SlackWebhookDriver",
    "TelegramDriver",
    "get_default_manager",
    "register_driver_factory",
    "send_alert",
    "set_default_manager",
]

__version__ = "0.1.0"
