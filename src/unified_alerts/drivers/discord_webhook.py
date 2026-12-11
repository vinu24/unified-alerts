"""Discord Incoming Webhook alert driver with rich Embed support."""

from __future__ import annotations

import logging
from typing import Any

from unified_alerts.drivers.base import BaseDriver
from unified_alerts.drivers.http import validate_http_url
from unified_alerts.exceptions import ConfigurationError
from unified_alerts.message import AlertMessage

logger = logging.getLogger("unified_alerts.discord_webhook")

DISCORD_USER_AGENT = "DiscordBot (https://github.com/vinu24/unified-alerts, 0.1.0)"


def build_discord_payload(
    message: AlertMessage,
    *,
    allow_components: bool = False,
    username: str | None = None,
    avatar_url: str | None = None,
) -> dict[str, Any]:
    """Construct a Discord message payload with rich embed and links/buttons."""
    color_int = int(message.level.color_hex.lstrip("#"), 16)
    embed: dict[str, Any] = {
        "title": f"{message.level.emoji} {message.title}"[:256],
        "color": color_int,
        "timestamp": message.timestamp.isoformat(),
    }

    if message.text:
        embed["description"] = message.text[:4096]

    embed_fields: list[dict[str, Any]] = [
        {
            "name": (f.label or "Field")[:256],
            "value": (f.value if f.value else "(empty)")[:1024],
            "inline": bool(f.short),
        }
        for f in message.fields[:25]
    ]

    if message.actions and not allow_components and len(embed_fields) < 25:
        links_text = "\n".join(
            f"[{a.text[:80]}]({a.url})"
            for a in message.actions[:5]
        )
        embed_fields.append({
            "name": "Links",
            "value": links_text[:1024],
            "inline": False,
        })

    if embed_fields:
        embed["fields"] = embed_fields

    payload: dict[str, Any] = {
        "embeds": [embed],
    }

    if allow_components and message.actions:
        buttons = [
            {
                "type": 2,
                "style": 5,
                "label": a.text[:80],
                "url": a.url,
            }
            for a in message.actions[:5]
        ]
        payload["components"] = [{"type": 1, "components": buttons}]

    if username:
        payload["username"] = username[:80]
    if avatar_url:
        payload["avatar_url"] = avatar_url

    return payload


class DiscordWebhookDriver(BaseDriver):
    """Sends alert notifications through a Discord Incoming Webhook URL."""

    name = "discord_webhook"

    def __init__(
        self,
        webhook_url: str,
        timeout: float = 10.0,
        *,
        username: str | None = None,
        avatar_url: str | None = None,
        allow_insecure_http: bool = False,
        **kwargs: Any,
    ) -> None:
        cleaned_url = (webhook_url or "").strip()
        super().__init__(
            webhook_url=cleaned_url,
            timeout=timeout,
            username=username,
            avatar_url=avatar_url,
            allow_insecure_http=allow_insecure_http,
            **kwargs,
        )
        try:
            self.webhook_url = validate_http_url(
                cleaned_url,
                require_https=not allow_insecure_http,
            )
        except ValueError as exc:
            raise ConfigurationError(
                "DiscordWebhookDriver requires a valid https:// 'webhook_url' "
                "(pass allow_insecure_http=True only for local testing)."
            ) from exc

        if avatar_url is not None:
            try:
                avatar_url = validate_http_url(
                    avatar_url,
                    require_https=not allow_insecure_http,
                )
            except ValueError as exc:
                raise ConfigurationError(
                    "DiscordWebhookDriver 'avatar_url' must be a valid http(s) URL"
                ) from exc

        self.timeout = float(timeout)
        self.username = username
        self.avatar_url = avatar_url

    def _build_payload(self, message: AlertMessage) -> dict[str, Any]:
        """Construct a Discord Webhook Embed payload."""
        return build_discord_payload(
            message,
            allow_components=False,
            username=self.username,
            avatar_url=self.avatar_url,
        )

    def send(self, message: AlertMessage) -> bool:
        """Send embed notification to the Discord webhook URL."""
        self.last_error = None
        payload = self._build_payload(message)
        status, data = self._http_post(
            self.webhook_url,
            payload,
            headers={"User-Agent": DISCORD_USER_AGENT},
            timeout=self.timeout,
        )
        if 200 <= status < 300:
            return True

        detail = data.get("message", data) if isinstance(data, dict) else data
        self.last_error = f"HTTP {status}: {detail}"
        logger.error("Discord webhook failed [%d]: %s", status, detail)
        return False

    def test_connection(self, *, send_test_alert: bool = False) -> tuple[bool, str]:
        """Verify webhook metadata via non-destructive GET unless send_test_alert=True."""
        if send_test_alert:
            from unified_alerts.message import Alert

            sample = Alert.info(
                "Test Alert",
                "Unified Alerts Discord webhook connection verified successfully.",
            )
            ok = self.send(sample)
            if ok:
                return True, "Discord webhook accepted the test alert."
            return False, self.last_error or "Discord webhook delivery failed."

        status, data = self._http_get(
            self.webhook_url,
            headers={"User-Agent": DISCORD_USER_AGENT},
            timeout=self.timeout,
        )
        if status == 200 and isinstance(data, dict):
            name = data.get("name") or "Discord webhook"
            channel_id = data.get("channel_id") or "unknown"
            return True, f"Connected to webhook '{name}' (channel {channel_id})."

        detail = data.get("message", data) if isinstance(data, dict) else data
        return False, f"Webhook check failed [{status}]: {detail}"
