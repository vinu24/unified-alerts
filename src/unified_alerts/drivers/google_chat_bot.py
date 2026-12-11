"""Google Chat REST API driver (spaces.messages.create with Bearer token)."""

from __future__ import annotations

import logging
import re
from typing import Any

from unified_alerts.drivers.base import BaseDriver
from unified_alerts.drivers.google_chat_webhook import build_google_chat_payload
from unified_alerts.drivers.http import redact_secrets
from unified_alerts.exceptions import ConfigurationError
from unified_alerts.message import AlertMessage

logger = logging.getLogger("unified_alerts.google_chat_bot")

GOOGLE_CHAT_API_BASE = "https://chat.googleapis.com/v1"
_SPACE_ID_RE = re.compile(r"\A[A-Za-z0-9_-]+\Z")


def normalize_google_chat_space(space_id: str) -> str:
    """Normalize a Google Chat space ID (e.g. 'spaces/AAAA...' -> 'AAAA...')."""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in space_id):
        raise ConfigurationError("Google Chat space ID must not contain control characters")
    cleaned = space_id.strip()
    if cleaned.startswith("spaces/"):
        cleaned = cleaned[len("spaces/"):]
    if not _SPACE_ID_RE.match(cleaned):
        raise ConfigurationError(
            "GoogleChatBotDriver requires a valid space ID (e.g. 'AAAA...' or 'spaces/AAAA...')"
        )
    return cleaned


class GoogleChatBotDriver(BaseDriver):
    """Sends alert notifications to a Google Chat Space via REST API + Bearer token."""

    name = "google_chat_bot"

    def __init__(
        self,
        bot_token: str | None = None,
        default_space_id: str | None = None,
        timeout: float = 10.0,
        token: str | None = None,
        space_id: str | None = None,
        **kwargs: Any,
    ) -> None:
        raw_input = bot_token if bot_token is not None else token
        if isinstance(raw_input, str) and any(
            ch.isspace() or ord(ch) < 32 or ord(ch) == 127
            for ch in raw_input.strip()
        ):
            raise ConfigurationError(
                "GoogleChatBotDriver bearer token must not contain whitespace or control chars"
            )
        if isinstance(raw_input, str) and any(
            ord(ch) < 32 or ord(ch) == 127 for ch in raw_input
        ):
            raise ConfigurationError(
                "GoogleChatBotDriver bearer token must not contain control characters"
            )
        raw_token = (raw_input or "").strip()
        if not raw_token:
            raise ConfigurationError(
                "GoogleChatBotDriver requires a non-empty OAuth Bearer access token"
            )

        raw_space = default_space_id if default_space_id is not None else space_id
        if not raw_space or not isinstance(raw_space, str):
            raise ConfigurationError(
                "GoogleChatBotDriver requires a non-empty 'default_space_id'"
            )
        normalized_space = normalize_google_chat_space(raw_space)

        super().__init__(
            bot_token=raw_token,
            default_space_id=normalized_space,
            timeout=timeout,
            **kwargs,
        )
        self.bot_token = raw_token
        self.default_space_id = normalized_space
        self.timeout = float(timeout)

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.bot_token}"}

    def send(self, message: AlertMessage) -> bool:
        """Send a Cards v2 alert to spaces/{space}/messages."""
        self.last_error = None
        target_space = (
            normalize_google_chat_space(message.target_channel)
            if message.target_channel
            else self.default_space_id
        )

        payload = build_google_chat_payload(message)
        url = f"{GOOGLE_CHAT_API_BASE}/spaces/{target_space}/messages"
        status, data = self._http_post(
            url,
            payload,
            headers=self._auth_headers(),
            timeout=self.timeout,
        )
        if 200 <= status < 300:
            return True

        err_msg = (
            data.get("error", {}).get("message", data)
            if isinstance(data, dict)
            else data
        )
        hint = self._diagnose_error(status)
        safe_msg = redact_secrets(str(err_msg))
        self.last_error = f"HTTP {status}: {safe_msg} — {hint}"
        logger.error(
            "Google Chat delivery to space %s failed [%d]: %s (%s)",
            target_space,
            status,
            safe_msg,
            hint,
        )
        return False

    def test_connection(self) -> tuple[bool, str]:
        """Verify Bearer token and Space access non-destructively via GET /spaces/{id}."""
        url = f"{GOOGLE_CHAT_API_BASE}/spaces/{self.default_space_id}"
        status, data = self._http_get(
            url,
            headers=self._auth_headers(),
            timeout=self.timeout,
        )
        if status == 200 and isinstance(data, dict):
            display = data.get("displayName") or self.default_space_id
            return True, f"Connected to Google Chat space '{display}'."

        err_msg = (
            data.get("error", {}).get("message", data)
            if isinstance(data, dict)
            else data
        )
        err_detail = redact_secrets(str(err_msg))
        return False, f"HTTP {status}: {err_detail} — {self._diagnose_error(status)}"

    @staticmethod
    def _diagnose_error(status: int) -> str:
        """Provide actionable diagnostics for Google Chat REST API errors."""
        if status == 401:
            return "Bearer token is invalid or expired."
        if status == 403:
            return "Token lacks chat.bot / chat.messages.create scope or bot is not in the space."
        if status == 404:
            return "Google Chat space not found or inaccessible."
        if status == 429:
            return "Google Chat API rate limit exceeded."
        return "Check Bearer token scopes and Google Chat space ID."
