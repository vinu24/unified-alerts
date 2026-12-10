"""Slack Bot Token (chat.postMessage) alert driver."""

from __future__ import annotations

import logging
import re
from typing import Any

from unified_alerts.drivers.base import BaseDriver
from unified_alerts.drivers.slack_webhook import build_slack_payload
from unified_alerts.exceptions import ConfigurationError
from unified_alerts.message import AlertMessage

logger = logging.getLogger("unified_alerts.slack_bot")

SLACK_POST_MESSAGE_URL = "https://slack.com/api/chat.postMessage"
SLACK_AUTH_TEST_URL = "https://slack.com/api/auth.test"
_SLACK_CHANNEL_ID_RE = re.compile(r"^[CDG][A-Z0-9]{8,}$")


def normalize_slack_channel(channel: str) -> str:
    """Preserve Slack channel IDs verbatim and normalize channel names."""
    cleaned = channel.strip()
    if _SLACK_CHANNEL_ID_RE.match(cleaned):
        return cleaned
    normalized = cleaned.lstrip("#").strip()
    if not normalized:
        raise ConfigurationError(
            "SlackBotDriver requires a non-empty channel name or channel ID")
    return normalized


class SlackBotDriver(BaseDriver):
    """Sends alert notifications through a Slack App Bot Token to configurable channels."""

    name = "slack_bot"

    def __init__(
        self,
        bot_token: str | None = None,
        default_channel: str = "#alerts",
        timeout: float = 10.0,
        token: str | None = None,
        **kwargs: Any,
    ) -> None:
        raw_input = bot_token if bot_token is not None else token
        if isinstance(raw_input, str) and any(
            ord(ch) < 32 or ord(ch) == 127 for ch in raw_input
        ):
            raise ConfigurationError(
                "SlackBotDriver token must not contain control characters")
        raw_token = (raw_input or "").strip()
        super().__init__(
            bot_token=raw_token,
            default_channel=default_channel,
            timeout=timeout,
            **kwargs,
        )
        if (
            not raw_token
            or not raw_token.startswith("xoxb-")
            or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw_token)
        ):
            raise ConfigurationError(
                "SlackBotDriver requires a valid bot token starting with 'xoxb-' "
                "and containing no whitespace or control characters."
            )
        if not default_channel or not isinstance(default_channel, str):
            raise ConfigurationError(
                "SlackBotDriver requires a non-empty 'default_channel'")

        self.bot_token = raw_token
        self.default_channel = normalize_slack_channel(default_channel)
        self.timeout = float(timeout)

    def _format_target_channel(self, channel: str | None) -> str:
        raw = channel or self.default_channel
        return normalize_slack_channel(raw)

    def send(self, message: AlertMessage) -> bool:
        """Send message using Slack's chat.postMessage API."""
        self.last_error = None
        target_channel = self._format_target_channel(message.target_channel)

        payload = build_slack_payload(message)
        payload["channel"] = target_channel

        status, data = self._http_post(
            SLACK_POST_MESSAGE_URL,
            payload,
            headers={"Authorization": f"Bearer {self.bot_token}"},
            timeout=self.timeout,
        )

        if 200 <= status < 300:
            if isinstance(data, dict):
                if data.get("ok"):
                    return True
                error_code = data.get("error", "unknown_error")
                hint = self._diagnose_slack_error(error_code, target_channel)
                self.last_error = f"{error_code}: {hint}"
                logger.error("Slack bot delivery to #%s failed: %s (%s)",
                             target_channel, error_code, hint)
                return False
            return data == "ok"

        self.last_error = f"HTTP {status}: {data}"
        logger.error("Slack API HTTP error %d: %s", status, data)
        return False

    def test_connection(self) -> tuple[bool, str]:
        """Verify the bot token using Slack's auth.test API."""
        status, data = self._http_get(
            SLACK_AUTH_TEST_URL,
            headers={"Authorization": f"Bearer {self.bot_token}"},
            timeout=self.timeout,
        )
        if status == 200 and isinstance(data, dict):
            if data.get("ok"):
                team = data.get("team") or "unknown team"
                return True, f"Connected to Slack workspace '{team}'."
            error = data.get("error", "auth_failed")
            hint = self._diagnose_slack_error(error, self.default_channel)
            return False, f"{error}: {hint}"

        if isinstance(data, dict):
            error = data.get("error", f"HTTP {status}")
            hint = self._diagnose_slack_error(error, self.default_channel)
            return False, f"{error}: {hint}"
        return False, f"Connection error [{status}]: {data}"

    @staticmethod
    def _diagnose_slack_error(code: str, channel: str) -> str:
        """Provide actionable guidance for common Slack API errors."""
        hints = {
            "channel_not_found": f"Channel #{channel} does not exist or the bot was not invited.",
            "not_in_channel": (
                f"Bot is not in #{channel}. In Slack, run '/invite @your_bot' in that channel."
            ),
            "invalid_auth": "Bot token is invalid. Make sure it begins with 'xoxb-'.",
            "missing_scope": "Bot token is missing required OAuth scope: 'chat:write'.",
            "account_inactive": "The Slack bot account has been disabled.",
            "rate_limited": "Slack API rate limit exceeded.",
        }
        return hints.get(code, "Check Slack app configuration and permissions.")
