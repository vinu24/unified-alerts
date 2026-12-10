"""Slack Incoming Webhook alert driver."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlsplit

from unified_alerts.drivers.base import BaseDriver
from unified_alerts.exceptions import ConfigurationError
from unified_alerts.message import AlertMessage

logger = logging.getLogger("unified_alerts.slack_webhook")


def escape_mrkdwn(text: str) -> str:
    """Escape control characters in Slack mrkdwn."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


escape_slack = escape_mrkdwn


def build_slack_payload(message: AlertMessage) -> dict[str, Any]:
    """Construct a structured Slack Block Kit message payload."""
    title_text = f"{message.level.emoji} {escape_slack(message.title)}"

    blocks: list[dict[str, Any]] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": title_text[:150], "emoji": True},
        }
    ]

    if message.text:
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": escape_slack(message.text)},
        })

    if message.fields:
        fields_data = [
            {
                "type": "mrkdwn",
                "text": f"*{escape_slack(f.label)}:*\n{escape_slack(f.value)}",
            }
            for f in message.fields
        ]
        for i in range(0, len(fields_data), 10):
            blocks.append({
                "type": "section",
                "fields": fields_data[i: i + 10],
            })

    if message.actions:
        elements = [
            {
                "type": "button",
                "text": {"type": "plain_text", "text": a.text[:75]},
                "url": a.url,
            }
            for a in message.actions[:5]
        ]
        blocks.append({"type": "actions", "elements": elements})

    return {
        "blocks": blocks,
        "unfurl_links": False,
    }


class SlackWebhookDriver(BaseDriver):
    """Sends alert notifications through a Slack Incoming Webhook URL."""

    name = "slack_webhook"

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
        parsed = urlsplit(cleaned_url)
        valid_scheme = parsed.scheme == "https" or (
            allow_insecure_http and parsed.scheme == "http"
        )
        if not cleaned_url or not valid_scheme or not parsed.netloc:
            raise ConfigurationError(
                "SlackWebhookDriver requires a valid https:// 'webhook_url' "
                "(pass allow_insecure_http=True only for local testing)."
            )
        self.webhook_url = cleaned_url
        self.timeout = float(timeout)

    def _build_payload(self, message: AlertMessage) -> dict[str, Any]:
        """Construct a structured Slack Block Kit message."""
        return build_slack_payload(message)

    def send(self, message: AlertMessage) -> bool:
        """Send message to the webhook URL."""
        self.last_error = None
        payload = self._build_payload(message)
        status, data = self._http_post(
            self.webhook_url, payload, timeout=self.timeout)
        if 200 <= status < 300:
            return True
        self.last_error = f"HTTP {status}: {data}"
        logger.error("Slack webhook failed [%d]: %s", status, data)
        return False

    def test_connection(self, *, send_test_alert: bool = False) -> tuple[bool, str]:
        """Validate the webhook configuration non-destructively unless send_test_alert=True."""
        if not send_test_alert:
            parsed = urlsplit(self.webhook_url)
            if parsed.netloc == "hooks.slack.com" and parsed.path.startswith("/services/"):
                return (
                    True,
                    "Slack webhook URL format is valid "
                    "(non-destructive check; run 'send' to verify live delivery).",
                )
            return (
                True,
                "Webhook URL is configured "
                "(non-destructive check; run 'send' to verify live delivery).",
            )

        from unified_alerts.message import Alert

        sample = Alert.info(
            "Test Alert", "Unified Alerts connection verified successfully.")
        ok = self.send(sample)
        if ok:
            return True, "Webhook is reachable and accepted the test alert."
        return False, self.last_error or "Webhook delivery failed."
