"""Unit tests for Google Chat Webhook and REST API drivers."""

import unittest
from unittest.mock import patch

from unified_alerts.drivers.google_chat_bot import GoogleChatBotDriver
from unified_alerts.drivers.google_chat_webhook import (
    GoogleChatWebhookDriver,
    build_google_chat_payload,
)
from unified_alerts.message import Alert


class TestGoogleChatDrivers(unittest.TestCase):
    def test_google_chat_cards_v2_payload_builds_widgets_and_escapes_html(self):
        msg = (
            Alert.critical("Database Failover", "Primary <node-1> unavailable")
            .field("Region", "us-central1 & eu-west1")
            .action("Runbook", "https://runbooks.example.com/db")
        )
        payload = build_google_chat_payload(msg)

        card_entry = payload["cardsV2"][0]
        self.assertEqual(card_entry["cardId"], "unified-alert-critical")
        card = card_entry["card"]
        self.assertEqual(card["header"]["title"], "Database Failover")
        self.assertIn("CRITICAL", card["header"]["subtitle"])

        widgets = card["sections"][0]["widgets"]
        self.assertEqual(widgets[0]["textParagraph"]["text"], "Primary &lt;node-1&gt; unavailable")
        self.assertEqual(widgets[1]["decoratedText"]["topLabel"], "Region")
        self.assertEqual(widgets[1]["decoratedText"]["text"], "us-central1 &amp; eu-west1")
        button = widgets[2]["buttonList"]["buttons"][0]
        self.assertEqual(button["text"], "Runbook")
        self.assertEqual(button["onClick"]["openLink"]["url"], "https://runbooks.example.com/db")

    def test_google_chat_webhook_send_and_non_destructive_check(self):
        url = "https://chat.googleapis.com/v1/spaces/AAAA123/messages?key=K1&token=T1"
        driver = GoogleChatWebhookDriver(url)

        ok, msg = driver.test_connection()
        self.assertTrue(ok)
        self.assertIn("non-destructive", msg)

        with patch.object(
            driver,
            "_http_post",
            return_value=(200, {"name": "spaces/AAAA123/messages/m1"}),
        ) as mock_post:
            self.assertTrue(driver.send(Alert.info("Deploy OK")))
            mock_post.assert_called_once()

    def test_google_chat_webhook_failure_masks_secrets_in_last_error(self):
        url = "https://chat.googleapis.com/v1/spaces/AAAA123/messages?key=K1&token=TOPSECRET"
        driver = GoogleChatWebhookDriver(url)

        with patch.object(
            driver,
            "_http_post",
            return_value=(400, f"Invalid token at {url}"),
        ):
            self.assertFalse(driver.send(Alert.error("Fail")))

        self.assertNotIn("TOPSECRET", driver.last_error)
        self.assertIn("***REDACTED***", driver.last_error)

    def test_google_chat_bot_normalizes_spaces_and_uses_bearer_auth(self):
        driver = GoogleChatBotDriver(
            bot_token="ya29.test-token",
            default_space_id="spaces/AAAA111",
        )
        self.assertEqual(driver.default_space_id, "AAAA111")

        msg = Alert.warning("Queue Lag").channel("spaces/BBBB222")
        with patch.object(driver, "_http_post", return_value=(200, {"name": "m1"})) as mock_post:
            self.assertTrue(driver.send(msg))
            post_url = mock_post.call_args[0][0]
            headers = mock_post.call_args.kwargs["headers"]
            self.assertEqual(post_url, "https://chat.googleapis.com/v1/spaces/BBBB222/messages")
            self.assertEqual(headers["Authorization"], "Bearer ya29.test-token")

    def test_google_chat_bot_test_connection_checks_space_endpoint(self):
        class Transport:
            def get(self, url, headers=None, timeout=None):
                self.url = url
                return 200, {"name": "spaces/AAAA111", "displayName": "SRE Alerts"}

            def post(self, url, payload, headers=None, timeout=None):
                raise AssertionError("Unexpected POST")

        transport = Transport()
        driver = GoogleChatBotDriver(
            bot_token="ya29.test-token",
            default_space_id="AAAA111",
            transport=transport,
        )
        ok, message = driver.test_connection()

        self.assertTrue(ok)
        self.assertIn("SRE Alerts", message)
        self.assertEqual(transport.url, "https://chat.googleapis.com/v1/spaces/AAAA111")


if __name__ == "__main__":
    unittest.main()
