import unittest
from unittest.mock import patch

from unified_alerts.drivers.telegram import TelegramDriver
from unified_alerts.message import Alert


class TestTelegramDriver(unittest.TestCase):
    def test_telegram_driver_validation(self):
        with self.assertRaises(ValueError):
            TelegramDriver("badtoken", default_chat_id="12345")

    def test_telegram_driver_html_formatting(self):
        driver = TelegramDriver(
            "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
            default_chat_id="-100987654321",
        )
        msg = (
            Alert.error("System Crash")
            .field("Service", "auth <v2>")
            .action("Dashboard", "https://example.com/dash")
        )
        html_text = driver._build_html_text(msg)

        self.assertIn("<b>System Crash</b>", html_text)
        self.assertIn("<b>Service:</b> auth &lt;v2&gt;", html_text)

        markup = driver._build_reply_markup(msg)
        self.assertEqual(
            markup,
            {"inline_keyboard": [[{"text": "Dashboard", "url": "https://example.com/dash"}]]},
        )

    def test_telegram_driver_send(self):
        driver = TelegramDriver(
            "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
            default_chat_id="-100987654321",
        )
        msg = Alert.info("Daily Summary")

        with patch.object(driver, "_http_post", return_value=(200, {"ok": True})) as mock_post:
            self.assertTrue(driver.send(msg))
            mock_post.assert_called_once()
            url, payload = mock_post.call_args[0][:2]
            self.assertTrue(url.endswith("/sendMessage"))
            self.assertEqual(payload["chat_id"], "-100987654321")
            self.assertEqual(payload["parse_mode"], "HTML")

    def test_telegram_test_connection_uses_http_transport(self):
        class Transport:
            def get(self, url, headers=None, timeout=None):
                return 200, {"ok": True, "result": {"username": "ops_alerts_bot"}}

            def post(self, url, payload, headers=None, timeout=None):
                raise AssertionError("Unexpected POST")

        driver = TelegramDriver(
            "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
            default_chat_id="-100987654321",
            transport=Transport(),
        )
        ok, message = driver.test_connection()

        self.assertTrue(ok)
        self.assertIn("@ops_alerts_bot", message)

    def test_redact_url_secrets_masks_telegram_and_slack_tokens(self):
        from unified_alerts.drivers.http import redact_url_secrets

        masked_tg = redact_url_secrets(
            "URLError reaching https://api.telegram.org/bot123456:SECRET_TOKEN/sendMessage"
        )
        self.assertNotIn("SECRET_TOKEN", masked_tg)
        self.assertIn("***REDACTED***", masked_tg)

        masked_slack = redact_url_secrets(
            "Error for https://hooks.slack.com/services/T00/B00/SECRET_KEY"
        )
        self.assertNotIn("SECRET_KEY", masked_slack)
        self.assertIn("***REDACTED***", masked_slack)


if __name__ == "__main__":
    unittest.main()
