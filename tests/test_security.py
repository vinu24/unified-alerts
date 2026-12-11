"""Security regression tests for unified-alerts."""

import io
import unittest
from unittest.mock import MagicMock, patch

from unified_alerts import Alert, AlertManager
from unified_alerts.__main__ import create_dashboard_wsgi_app, create_preview_dashboard_manager
from unified_alerts.dashboard import DASHBOARD_SECURITY_HEADERS, render_dashboard
from unified_alerts.drivers.base import BaseDriver
from unified_alerts.drivers.discord_bot import DiscordBotDriver
from unified_alerts.drivers.discord_webhook import DiscordWebhookDriver
from unified_alerts.drivers.google_chat_bot import GoogleChatBotDriver
from unified_alerts.drivers.google_chat_webhook import GoogleChatWebhookDriver
from unified_alerts.drivers.http import MAX_RESPONSE_BYTES, HTTPTransport, redact_secrets
from unified_alerts.drivers.slack_bot import SlackBotDriver
from unified_alerts.drivers.slack_webhook import SlackWebhookDriver
from unified_alerts.drivers.telegram import TelegramDriver


class TestSecurityControls(unittest.TestCase):
    def test_http_transport_rejects_non_http_schemes_and_control_chars(self):
        transport = HTTPTransport()

        for bad_url in (
            "file:///etc/passwd",
            "ftp://example.com/resource",
            "javascript:alert(1)",
            "https://example.com/\r\nX-Injected: 1",
            "https://",
        ):
            with self.subTest(bad_url=bad_url), self.assertRaises(ValueError):
                transport.post(bad_url, {"hello": "world"})

        with self.assertRaises(ValueError):
            transport.get("file:///etc/shadow")

    def test_http_transport_rejects_header_crlf_injection(self):
        transport = HTTPTransport()

        with self.assertRaises(ValueError):
            transport.post(
                "https://example.com/hook",
                {"ok": True},
                headers={"Authorization": "Bearer secret\r\nX-Evil: 1"},
            )

    def test_http_transport_rejects_invalid_timeouts(self):
        with self.assertRaises(ValueError):
            HTTPTransport(timeout=0)
        with self.assertRaises(ValueError):
            HTTPTransport(timeout=float("nan"))

        transport = HTTPTransport()
        with self.assertRaises(ValueError):
            transport.post("https://example.com/hook", {}, timeout=-1)

    def test_http_transport_caps_response_bytes(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = b'{"ok": true}'

        with patch("urllib.request.urlopen", return_value=response):
            status, data = HTTPTransport().post("https://example.com/hook", {"ok": True})

        self.assertEqual(status, 200)
        self.assertEqual(data, {"ok": True})
        response.read.assert_called_once_with(MAX_RESPONSE_BYTES)

    def test_action_urls_reject_unsafe_schemes(self):
        for unsafe in (
            "javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "file:///etc/passwd",
            "https://example.com\npath",
        ):
            with self.subTest(unsafe=unsafe), self.assertRaises(ValueError):
                Alert.info("Test").action("Click", unsafe)

    def test_slack_and_telegram_tokens_reject_injection_and_traversal(self):
        for bad_slack in (
            "xoxb-123\r\nX-Injected: true",
            "xoxb-123 whitespace",
            "not-a-bot-token",
        ):
            with self.subTest(bad_slack=bad_slack), self.assertRaises(ValueError):
                SlackBotDriver(bad_slack, default_channel="#alerts")

        for bad_telegram in (
            "123456:abc/../../getUpdates",
            "123456:abc?extra=1",
            "123456:abc\r\n",
            "bad-token",
        ):
            with self.subTest(bad_telegram=bad_telegram), self.assertRaises(ValueError):
                TelegramDriver(bad_telegram, default_chat_id="-100123")

        for bad_discord in (
            "MTIz.abc\r\nX-Injected: 1",
            "MTIz.abc whitespace",
            "no-dots-token",
        ):
            with self.subTest(bad_discord=bad_discord), self.assertRaises(ValueError):
                DiscordBotDriver(bad_discord, default_channel_id="123456789012345678")

        for bad_channel in ("123456/../../users/@me", "general", "12345\r\n"):
            with self.subTest(bad_channel=bad_channel), self.assertRaises(ValueError):
                DiscordBotDriver("MTIz.abc.xyz", default_channel_id=bad_channel)

        for bad_gchat_token in ("ya29.abc\r\nX-Evil: 1", "ya29.abc space", ""):
            with self.subTest(bad_gchat_token=bad_gchat_token), self.assertRaises(ValueError):
                GoogleChatBotDriver(bad_gchat_token, default_space_id="AAAA123")

        for bad_space in ("spaces/AAAA/../secret", "AAAA?extra=1", "AAAA\r\n", ""):
            with self.subTest(bad_space=bad_space), self.assertRaises(ValueError):
                GoogleChatBotDriver("ya29.validtoken", default_space_id=bad_space)

    def test_http_transport_enforces_total_timeout_deadline(self):
        transport = HTTPTransport(retry_attempts=3, retry_backoff=2.0, total_timeout=0.05)

        with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")) as mock_open:
            status, detail = transport.post("https://example.com/hook", {"ok": True})

        self.assertEqual(status, 0)
        self.assertIn("timed out", detail)
        # Deadline budget stops retries before sleeping for 2.0s backoff
        self.assertEqual(mock_open.call_count, 1)

    def test_slack_discord_and_google_chat_webhooks_block_insecure_http_by_default(self):
        with self.assertRaises(ValueError):
            SlackWebhookDriver("http://hooks.slack.com/services/T00/B00/X00")

        with self.assertRaises(ValueError):
            SlackWebhookDriver("file:///etc/passwd")

        with self.assertRaises(ValueError):
            DiscordWebhookDriver("http://discord.com/api/webhooks/123/secret")

        with self.assertRaises(ValueError):
            DiscordWebhookDriver("file:///etc/passwd")

        with self.assertRaises(ValueError):
            GoogleChatWebhookDriver(
                "http://chat.googleapis.com/v1/spaces/AAAA/messages?key=K&token=T"
            )

        with self.assertRaises(ValueError):
            GoogleChatWebhookDriver("file:///etc/passwd")

    def test_redact_secrets_masks_all_credential_formats(self):
        raw = (
            "Failed calling https://api.telegram.org/bot12345:TG_SECRET_XYZ/sendMessage "
            "and https://hooks.slack.com/services/T11/B22/WEBHOOK_SECRET "
            "and https://discord.com/api/webhooks/999888/DISCORD_WEBHOOK_SECRET "
            "and https://chat.googleapis.com/v1/spaces/S1/messages?key=GCHAT_KEY&token=GCHAT_TOK "
            "with xoxb-111-222-SLACKSECRET, Bearer MY_BEARER_TOKEN, and Bot DISCORD_BOT_SECRET"
        )
        masked = redact_secrets(raw)

        self.assertNotIn("TG_SECRET_XYZ", masked)
        self.assertNotIn("WEBHOOK_SECRET", masked)
        self.assertNotIn("DISCORD_WEBHOOK_SECRET", masked)
        self.assertNotIn("GCHAT_KEY", masked)
        self.assertNotIn("GCHAT_TOK", masked)
        self.assertNotIn("SLACKSECRET", masked)
        self.assertNotIn("MY_BEARER_TOKEN", masked)
        self.assertNotIn("DISCORD_BOT_SECRET", masked)
        self.assertIn("***REDACTED***", masked)

    def test_manager_send_detailed_redacts_secrets_in_errors_and_dashboard(self):
        class LeakyDriver(BaseDriver):
            name = "leaky"

            def send(self, message):
                raise RuntimeError(
                    "Token xoxb-999-SECRET failed at "
                    "https://hooks.slack.com/services/T1/B2/HOOKSECRET"
                )

            def test_connection(self):
                return False, "leaky"

        manager = AlertManager().register("leaky", LeakyDriver(), as_default=True)
        result = Alert.error("<script>alert(1)</script>").send_detailed(manager=manager)["leaky"]

        self.assertFalse(result.success)
        self.assertNotIn("SECRET", result.error)
        self.assertNotIn("HOOKSECRET", result.error)

        html = render_dashboard(manager, title='<img src=x onerror="alert(1)">')
        self.assertNotIn("<script>", html)
        self.assertNotIn("<img", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("HOOKSECRET", html)

    def test_dashboard_wsgi_enforces_security_headers_csrf_methods_and_paths(self):
        manager = create_preview_dashboard_manager(include_sample=False)
        app = create_dashboard_wsgi_app(manager)

        def call_wsgi(method="GET", path="/", body_bytes=b""):
            captured = {}

            def start_response(status, headers):
                captured["status"] = status
                captured["headers"] = {k.lower(): v for k, v in headers}

            body = b"".join(
                app(
                    {
                        "REQUEST_METHOD": method,
                        "PATH_INFO": path,
                        "CONTENT_LENGTH": str(len(body_bytes)),
                        "wsgi.input": io.BytesIO(body_bytes),
                    },
                    start_response,
                )
            )
            return captured["status"], captured["headers"], body

        status, headers, _ = call_wsgi("GET", "/")
        self.assertEqual(status, "200 OK")
        for key, expected in DASHBOARD_SECURITY_HEADERS.items():
            self.assertEqual(headers[key.lower()], expected)

        csrf_missing_status, _, _ = call_wsgi("POST", "/", b"provider=telegram")
        self.assertEqual(csrf_missing_status, "403 Forbidden")

        bad_method_status, _, _ = call_wsgi("DELETE", "/")
        self.assertEqual(bad_method_status, "405 Method Not Allowed")

        missing_status, _, _ = call_wsgi("GET", "/other")
        self.assertEqual(missing_status, "404 Not Found")


if __name__ == "__main__":
    unittest.main()
