import io
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from unified_alerts.drivers.slack_bot import SlackBotDriver
from unified_alerts.drivers.slack_webhook import SlackWebhookDriver, escape_slack
from unified_alerts.message import Alert


class TestSlackDrivers(unittest.TestCase):
    def test_http_post_retries_rate_limit(self):
        driver = SlackWebhookDriver(
            "https://hooks.slack.com/services/T00/B00/X00")
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = b"ok"
        error = urllib.error.HTTPError(
            "https://example.com", 429, "Too Many Requests", {
                "Retry-After": "0"},
            io.BytesIO(b"rate_limited"),
        )

        with (
            patch("urllib.request.urlopen", side_effect=[error, response]) as open_url,
            patch("unified_alerts.drivers.http.time.sleep") as sleep,
        ):
            self.assertTrue(driver.send(Alert.info("Retry test")))

        self.assertEqual(open_url.call_count, 2)
        sleep.assert_called_once_with(0.0)

    def test_escape_slack(self):
        self.assertEqual(
            escape_slack("User <user@example.com> & 'Company'"),
            "User &lt;user@example.com&gt; &amp; 'Company'",
        )

    def test_slack_webhook_payload(self):
        driver = SlackWebhookDriver(
            "https://hooks.slack.com/services/T00/B00/X00")
        msg = (
            Alert.error("Payment Failed")
            .field("Amount", "$99")
            .action("Retry", "https://example.com/retry")
        )
        payload = driver._build_payload(msg)

        self.assertIn("blocks", payload)
        self.assertFalse(payload["unfurl_links"])
        self.assertEqual(payload["blocks"][0]["type"], "header")
        self.assertIn("Payment Failed", payload["blocks"][0]["text"]["text"])
        self.assertEqual(payload["blocks"][1]["fields"]
                         [0]["text"], "*Amount:*\n$99")
        self.assertEqual(payload["blocks"][2]["elements"]
                         [0]["url"], "https://example.com/retry")

    def test_slack_webhook_send_success(self):
        driver = SlackWebhookDriver(
            "https://hooks.slack.com/services/T00/B00/X00")
        msg = Alert.info("Deploy OK")

        with patch.object(driver, "_http_post", return_value=(200, "ok")):
            self.assertTrue(driver.send(msg))

    def test_slack_webhook_send_failure(self):
        driver = SlackWebhookDriver(
            "https://hooks.slack.com/services/T00/B00/X00")
        msg = Alert.info("Deploy OK")

        with patch.object(driver, "_http_post", return_value=(404, "channel_not_found")):
            self.assertFalse(driver.send(msg))
        self.assertIn("channel_not_found", driver.last_error)

    def test_slack_bot_driver_send(self):
        driver = SlackBotDriver("xoxb-123456789-test",
                                default_channel="#alerts")
        msg = Alert.warning("Warning alert").channel("#custom-channel")

        with patch.object(driver, "_http_post", return_value=(200, {"ok": True})) as mock_post:
            self.assertTrue(driver.send(msg))
            mock_post.assert_called_once()
            _, payload = mock_post.call_args[0][:2]
            self.assertEqual(payload["channel"], "custom-channel")

    def test_slack_bot_invalid_token(self):
        with self.assertRaises(ValueError):
            SlackBotDriver("invalid-token", default_channel="alerts")

    def test_slack_bot_test_connection_uses_http_transport(self):
        class Transport:
            def get(self, url, headers=None, timeout=None):
                return 200, {"ok": True, "team": "Engineering"}

            def post(self, url, payload, headers=None, timeout=None):
                raise AssertionError("Unexpected POST")

        driver = SlackBotDriver(
            "xoxb-123456789-test",
            default_channel="#alerts",
            transport=Transport(),
        )
        ok, message = driver.test_connection()

        self.assertTrue(ok)
        self.assertIn("Engineering", message)

    def test_slack_bot_preserves_channel_ids_and_validates_empty_hash(self):
        driver = SlackBotDriver("xoxb-123456789-test", default_channel="C09QZ689K5X")
        self.assertEqual(driver.default_channel, "C09QZ689K5X")

        with self.assertRaises(ValueError):
            SlackBotDriver("xoxb-123456789-test", default_channel="#")

    def test_slack_webhook_requires_https_unless_explicitly_allowed(self):
        with self.assertRaises(ValueError):
            SlackWebhookDriver("http://localhost:9000/webhook")

        local_driver = SlackWebhookDriver(
            "http://localhost:9000/webhook",
            allow_insecure_http=True,
        )
        self.assertEqual(local_driver.webhook_url, "http://localhost:9000/webhook")

    def test_slack_webhook_test_connection_is_non_destructive_by_default(self):
        driver = SlackWebhookDriver("https://hooks.slack.com/services/T00/B00/X00")
        with patch.object(driver, "_http_post") as mock_post:
            ok, message = driver.test_connection()

        self.assertTrue(ok)
        self.assertIn("non-destructive", message)
        mock_post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
