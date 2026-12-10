"""Telegram Bot API alert driver with HTML formatting and inline keyboard buttons."""

from __future__ import annotations

import html
import logging
import re
from typing import Any

from unified_alerts.drivers.base import BaseDriver
from unified_alerts.exceptions import ConfigurationError
from unified_alerts.message import AlertMessage

logger = logging.getLogger("unified_alerts.telegram")

TELEGRAM_API_BASE = "https://api.telegram.org"
_TELEGRAM_TOKEN_RE = re.compile(r"\A\d+:[A-Za-z0-9_-]+\Z")


class TelegramDriver(BaseDriver):
    """Sends alert notifications through Telegram Bot API."""

    name = "telegram"

    def __init__(
        self,
        bot_token: str | None = None,
        default_chat_id: str | int | None = None,
        timeout: float = 10.0,
        token: str | None = None,
        chat_id: str | int | None = None,
        **kwargs: Any,
    ) -> None:
        raw_input = bot_token if bot_token is not None else token
        if isinstance(raw_input, str) and any(
            ord(ch) < 32 or ord(ch) == 127 for ch in raw_input
        ):
            raise ConfigurationError("TelegramDriver token must not contain control characters")
        raw_token = (raw_input or "").strip()
        raw_chat = default_chat_id if default_chat_id is not None else chat_id
        super().__init__(
            bot_token=raw_token,
            default_chat_id=raw_chat,
            timeout=timeout,
            **kwargs,
        )
        if not raw_token or not _TELEGRAM_TOKEN_RE.match(raw_token):
            raise ConfigurationError(
                "TelegramDriver requires a valid bot token in '<bot_id>:<token>' format")
        if raw_chat is None or str(raw_chat).strip() == "":
            raise ConfigurationError(
                "TelegramDriver requires a non-empty 'default_chat_id'")

        self.bot_token = raw_token
        self.default_chat_id = str(raw_chat).strip()
        self.timeout = float(timeout)

    @property
    def _send_message_url(self) -> str:
        return f"{TELEGRAM_API_BASE}/bot{self.bot_token}/sendMessage"

    @property
    def _get_me_url(self) -> str:
        return f"{TELEGRAM_API_BASE}/bot{self.bot_token}/getMe"

    def _build_html_text(self, message: AlertMessage) -> str:
        """Construct Telegram HTML text with proper escaping."""
        parts: list[str] = [
            f"{message.level.emoji} <b>{html.escape(message.title)}</b>"
        ]

        if message.text:
            parts.append(html.escape(message.text))

        if message.fields:
            field_lines = [
                f"• <b>{html.escape(f.label)}:</b> {html.escape(f.value)}"
                for f in message.fields
            ]
            parts.append("\n".join(field_lines))

        return "\n\n".join(parts)

    def _build_reply_markup(self, message: AlertMessage) -> dict[str, Any] | None:
        """Create an inline keyboard markup for action buttons."""
        if not message.actions:
            return None

        keyboard = [
            [{"text": action.text[:64], "url": action.url}]
            for action in message.actions[:5]
        ]
        return {"inline_keyboard": keyboard}

    def send(self, message: AlertMessage) -> bool:
        """Send message using Telegram's sendMessage endpoint."""
        self.last_error = None
        target_chat = str(
            message.target_channel or self.default_chat_id).strip()

        payload: dict[str, Any] = {
            "chat_id": target_chat,
            "text": self._build_html_text(message),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }

        markup = self._build_reply_markup(message)
        if markup:
            payload["reply_markup"] = markup

        status, data = self._http_post(
            self._send_message_url,
            payload,
            timeout=self.timeout,
        )

        if status == 200 and isinstance(data, dict) and data.get("ok"):
            return True

        if isinstance(data, dict):
            err_desc = data.get("description", "Unknown Telegram error")
            err_code = data.get("error_code", status)
            self.last_error = f"{err_code}: {err_desc} ({self._diagnose_error(err_desc)})"
            logger.error(
                "Telegram delivery to %s failed [%s]: %s (%s)",
                target_chat,
                err_code,
                err_desc,
                self._diagnose_error(err_desc),
            )
        else:
            self.last_error = f"HTTP {status}: {data}"
            logger.error(
                "Telegram delivery to %s failed [%d]: %s", target_chat, status, data)
        return False

    def test_connection(self) -> tuple[bool, str]:
        """Verify bot token validity without posting a message."""
        status, data = self._http_get(self._get_me_url, timeout=self.timeout)
        if status == 200 and isinstance(data, dict) and data.get("ok"):
            bot_info = data.get("result", {})
            username = bot_info.get("username")
            name = f"@{username}" if username else bot_info.get(
                "first_name") or "Telegram bot"
            return True, f"Connected as {name}."

        if isinstance(data, dict):
            desc = data.get("description", "Authentication failed")
            return False, f"{desc}: {self._diagnose_error(desc)}"
        return False, f"Connection error [{status}]: {data}"

    @staticmethod
    def _diagnose_error(desc: str) -> str:
        """Provide helpful diagnosis for common Telegram errors."""
        desc_lower = desc.lower()
        if "chat not found" in desc_lower:
            return "Make sure the chat_id is correct and the bot has been added to the chat/group."
        if "bot was blocked by the user" in desc_lower:
            return "The user has blocked or not yet started a conversation with the bot."
        if "unauthorized" in desc_lower:
            return "Bot token is invalid. Re-check the token received from @BotFather."
        if "not enough rights" in desc_lower or "need administrator rights" in desc_lower:
            return "The bot needs Administrator privileges in the target channel or supergroup."
        return "Check bot permissions and target chat ID."
