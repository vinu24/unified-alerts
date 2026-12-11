"""Discord Bot REST API alert driver with rich Embeds and Link Buttons."""

from __future__ import annotations

import logging
import re
from typing import Any

from unified_alerts.drivers.base import BaseDriver
from unified_alerts.drivers.discord_webhook import DISCORD_USER_AGENT, build_discord_payload
from unified_alerts.exceptions import ConfigurationError
from unified_alerts.message import AlertMessage

logger = logging.getLogger("unified_alerts.discord_bot")

DISCORD_API_BASE = "https://discord.com/api/v10"
_SNOWFLAKE_RE = re.compile(r"\A\d+\Z")


def normalize_discord_channel_id(channel_id: str | int) -> str:
    """Validate and normalize a Discord numeric channel snowflake ID."""
    raw = str(channel_id)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ConfigurationError("Discord channel ID must not contain control characters")
    cleaned = raw.strip()
    if not _SNOWFLAKE_RE.match(cleaned):
        raise ConfigurationError(
            "DiscordBotDriver requires a numeric Discord channel ID (snowflake)"
        )
    return cleaned


class DiscordBotDriver(BaseDriver):
    """Sends alert notifications via Discord Bot REST API (/channels/{id}/messages)."""

    name = "discord_bot"

    def __init__(
        self,
        bot_token: str | None = None,
        default_channel_id: str | int | None = None,
        timeout: float = 10.0,
        token: str | None = None,
        channel_id: str | int | None = None,
        **kwargs: Any,
    ) -> None:
        raw_input = bot_token if bot_token is not None else token
        if isinstance(raw_input, str) and any(
            ch.isspace() or ord(ch) < 32 or ord(ch) == 127
            for ch in raw_input.strip()
        ):
            raise ConfigurationError(
                "DiscordBotDriver token must not contain whitespace or control characters"
            )
        if isinstance(raw_input, str) and any(
            ord(ch) < 32 or ord(ch) == 127 for ch in raw_input
        ):
            raise ConfigurationError(
                "DiscordBotDriver token must not contain control characters"
            )
        raw_token = (raw_input or "").strip()
        if not raw_token or "." not in raw_token:
            raise ConfigurationError(
                "DiscordBotDriver requires a valid Discord bot token"
            )

        raw_channel = default_channel_id if default_channel_id is not None else channel_id
        if raw_channel is None:
            raise ConfigurationError(
                "DiscordBotDriver requires a non-empty numeric 'default_channel_id'"
            )
        normalized_channel = normalize_discord_channel_id(raw_channel)

        super().__init__(
            bot_token=raw_token,
            default_channel_id=normalized_channel,
            timeout=timeout,
            **kwargs,
        )
        self.bot_token = raw_token
        self.default_channel_id = normalized_channel
        self.timeout = float(timeout)

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bot {self.bot_token}",
            "User-Agent": DISCORD_USER_AGENT,
        }

    def send(self, message: AlertMessage) -> bool:
        """Send an embed + link button message to the target Discord channel."""
        self.last_error = None
        target_channel = (
            normalize_discord_channel_id(message.target_channel)
            if message.target_channel
            else self.default_channel_id
        )

        payload = build_discord_payload(message, allow_components=True)
        url = f"{DISCORD_API_BASE}/channels/{target_channel}/messages"
        status, data = self._http_post(
            url,
            payload,
            headers=self._auth_headers(),
            timeout=self.timeout,
        )
        if 200 <= status < 300:
            return True

        code = data.get("code") if isinstance(data, dict) else None
        msg = data.get("message", data) if isinstance(data, dict) else data
        hint = self._diagnose_discord_error(status, code)
        self.last_error = (
            f"HTTP {status} ({code}): {msg} — {hint}"
            if code
            else f"HTTP {status}: {msg} — {hint}"
        )
        logger.error(
            "Discord bot delivery to channel %s failed [%d]: %s (%s)",
            target_channel,
            status,
            msg,
            hint,
        )
        return False

    def test_connection(self) -> tuple[bool, str]:
        """Verify bot token validity without posting a message via GET /users/@me."""
        status, data = self._http_get(
            f"{DISCORD_API_BASE}/users/@me",
            headers=self._auth_headers(),
            timeout=self.timeout,
        )
        if status == 200 and isinstance(data, dict) and data.get("id"):
            username = data.get("username") or "Discord bot"
            return True, f"Connected as Discord bot '{username}'."

        code = data.get("code") if isinstance(data, dict) else None
        msg = data.get("message", data) if isinstance(data, dict) else data
        hint = self._diagnose_discord_error(status, code)
        return False, f"HTTP {status}: {msg} — {hint}"

    @staticmethod
    def _diagnose_discord_error(status: int, code: int | None) -> str:
        """Provide actionable diagnostics for common Discord REST API errors."""
        if status == 401:
            return "Bot token is invalid or revoked. Verify it in the Discord Developer Portal."
        if code == 50001 or status == 403:
            return (
                "Bot lacks access or 'Send Messages' / 'Embed Links' permissions in that channel."
            )
        if code == 10003 or status == 404:
            return "Channel ID not found, or the bot is not in that server."
        if status == 429:
            return "Discord API rate limit exceeded."
        return "Check bot permissions, channel ID snowflake, and Discord server membership."
