"""Google Chat Incoming Webhook alert driver using Cards v2 payloads."""

from __future__ import annotations

import html
import logging
from typing import Any
from urllib.parse import parse_qs, urlsplit

from unified_alerts.drivers.base import BaseDriver
from unified_alerts.drivers.http import redact_secrets, validate_http_url
from unified_alerts.exceptions import ConfigurationError
from unified_alerts.message import AlertMessage

logger = logging.getLogger("unified_alerts.google_chat_webhook")


def build_google_chat_payload(message: AlertMessage) -> dict[str, Any]:
    """Construct a Google Chat Cards v2 payload for an AlertMessage."""
    widgets: list[dict[str, Any]] = []

    if message.text:
        widgets.append({
            "textParagraph": {"text": html.escape(message.text[:4000])},
        })

    for f in message.fields[:25]:
        widgets.append({
            "decoratedText": {
                "topLabel": f.label[:128],
                "text": html.escape(f.value[:1024]) if f.value else "(empty)",
                "wrapText": True,
            }
        })

    if message.actions:
        widgets.append({
            "buttonList": {
                "buttons": [
                    {
                        "text": a.text[:64],
                        "onClick": {"openLink": {"url": a.url}},
                    }
                    for a in message.actions[:5]
                ]
            }
        })

    if not widgets:
        widgets.append({
            "decoratedText": {
                "text": f"Level: {message.level.title_prefix}",
            }
        })

    return {
        "cardsV2": [
            {
                "cardId": f"unified-alert-{message.level.value}",
                "card": {
                    "header": {
                        "title": message.title[:256],
                        "subtitle": f"{message.level.emoji} {message.level.title_prefix}",
                    },
                    "sections": [{"widgets": widgets}],
                },
            }
        ]
    }


class GoogleChatWebhookDriver(BaseDriver):
    """Sends alert notifications through a Google Chat Space Incoming Webhook URL."""

    name = "google_chat_webhook"

    def __init__(
        self,
        webhook_url: str,
        timeout: float = 10.0,
        *,
        allow_insecure_http: bool = False,
        **kwargs: Any,
    ) -> None:
        cleaned_url = (webhook_url or "").strip()
        super().__init__(
            webhook_url=cleaned_url,
            timeout=timeout,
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
                "GoogleChatWebhookDriver requires a valid https:// 'webhook_url' "
                "(pass allow_insecure_http=True only for local testing)."
            ) from exc
        self.timeout = float(timeout)

    def _build_payload(self, message: AlertMessage) -> dict[str, Any]:
        """Construct a Google Chat Cards v2 message payload."""
        return build_google_chat_payload(message)

    def send(self, message: AlertMessage) -> bool:
        """Send a Cards v2 alert to the Google Chat webhook URL."""
        self.last_error = None
        payload = self._build_payload(message)
        status, data = self._http_post(
            self.webhook_url,
            payload,
            timeout=self.timeout,
        )
        if 200 <= status < 300:
            return True

        detail = (
            data.get("error", {}).get("message", data)
            if isinstance(data, dict)
            else data
        )
        safe_detail = redact_secrets(str(detail))
        self.last_error = f"HTTP {status}: {safe_detail}"
        logger.error("Google Chat webhook failed [%d]: %s", status, safe_detail)
        return False

    def test_connection(self, *, send_test_alert: bool = False) -> tuple[bool, str]:
        """Validate Google Chat webhook URL non-destructively unless send_test_alert=True."""
        if not send_test_alert:
            parsed = urlsplit(self.webhook_url)
            params = parse_qs(parsed.query)
            if (
                parsed.netloc == "chat.googleapis.com"
                and "/messages" in parsed.path
                and "key" in params
                and "token" in params
            ):
                return (
                    True,
                    "Google Chat webhook URL format is valid "
                    "(non-destructive check; run 'send' to verify live delivery).",
                )
            return (
                True,
                "Webhook URL is configured "
                "(non-destructive check; run 'send' to verify live delivery).",
            )

        from unified_alerts.message import Alert

        sample = Alert.info(
            "Test Alert",
            "Unified Alerts Google Chat connection verified successfully.",
        )
        ok = self.send(sample)
        if ok:
            return True, "Google Chat webhook accepted the test alert."
        return False, self.last_error or "Google Chat webhook delivery failed."
