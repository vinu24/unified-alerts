"""Unit tests for Discord Webhook and Discord Bot drivers."""

import unittest
from unittest.mock import patch

from unified_alerts.drivers.discord_bot import DiscordBotDriver
from unified_alerts.drivers.discord_webhook import DiscordWebhookDriver, build_discord_payload
from unified_alerts.message import Alert


class TestDiscordDrivers(unittest.TestCase):
    def test_discord_webhook_payload_uses_embed_and_markdown_links(self):
        driver = DiscordWebhookDriver(
            "https://discord.com/api/webhooks/123456789012345678/abcDEF_token",
            username="DeployBot",
        )
        msg = (
            Alert.error("Payment Failed", "Stripe charge declined")
            .field("Amount", "$99")
            .action("Retry", "https://example.com/retry")
        )
        payload = driver._build_payload(msg)

        self.assertEqual(payload["username"], "DeployBot")
        self.assertNotIn("components", payload)
        embed = payload["embeds"][0]
        self.assertIn("Payment Failed", embed["title"])
        self.assertEqual(embed["description"], "Stripe charge declined")
        self.assertEqual(embed["color"], int("DC2626", 16))
        self.assertEqual(embed["fields"][0]["name"], "Amount")
        self.assertEqual(embed["fields"][0]["value"], "$99")
        self.assertEqual(embed["fields"][1]["name"], "Links")
        self.assertIn("[Retry](https://example.com/retry)", embed["fields"][1]["value"])

    def test_discord_bot_payload_uses_link_button_components(self):
        payload = build_discord_payload(
            Alert.success("Deploy Complete").action("Open App", "https://app.example.com"),
            allow_components=True,
        )

        self.assertIn("components", payload)
        button = payload["components"][0]["components"][0]
        self.assertEqual(button["type"], 2)
        self.assertEqual(button["style"], 5)
        self.assertEqual(button["label"], "Open App")
        self.assertEqual(button["url"], "https://app.example.com")

    def test_discord_webhook_send_and_non_destructive_test_connection(self):
        driver = DiscordWebhookDriver(
            "https://discord.com/api/webhooks/123456789012345678/abcDEF_token"
        )

        with patch.object(driver, "_http_post", return_value=(204, "")) as mock_post:
            self.assertTrue(driver.send(Alert.info("Ping")))
            mock_post.assert_called_once()

        with patch.object(
            driver,
            "_http_get",
            return_value=(200, {"id": "123", "name": "Ops Hook", "channel_id": "999"}),
        ) as mock_get:
            ok, msg = driver.test_connection()
            self.assertTrue(ok)
            self.assertIn("Ops Hook", msg)
            mock_get.assert_called_once()

    def test_discord_webhook_send_failure_sets_last_error(self):
        driver = DiscordWebhookDriver(
            "https://discord.com/api/webhooks/123456789012345678/abcDEF_token"
        )
        with patch.object(driver, "_http_post", return_value=(404, {"message": "Unknown Webhook"})):
            self.assertFalse(driver.send(Alert.error("Fail")))

        self.assertIn("404", driver.last_error)
        self.assertIn("Unknown Webhook", driver.last_error)

    def test_discord_bot_send_targets_override_channel_and_diagnoses_errors(self):
        driver = DiscordBotDriver(
            bot_token="MTIz.abc.xyz",
            default_channel_id="111111111111111111",
        )
        msg = Alert.warning("Disk Full").channel("222222222222222222")

        with patch.object(driver, "_http_post", return_value=(200, {"id": "m1"})) as mock_post:
            self.assertTrue(driver.send(msg))
            url, payload = mock_post.call_args[0][:2]
            headers = mock_post.call_args.kwargs["headers"]
            self.assertTrue(url.endswith("/channels/222222222222222222/messages"))
            self.assertEqual(headers["Authorization"], "Bot MTIz.abc.xyz")
            self.assertIn("embeds", payload)

        with patch.object(
            driver,
            "_http_post",
            return_value=(403, {"code": 50013, "message": "Missing Permissions"}),
        ):
            self.assertFalse(driver.send(msg))
            self.assertIn("Send Messages", driver.last_error)

    def test_discord_bot_test_connection_uses_users_me(self):
        class Transport:
            def get(self, url, headers=None, timeout=None):
                self.url = url
                return 200, {"id": "999", "username": "AlertBot"}

            def post(self, url, payload, headers=None, timeout=None):
                raise AssertionError("Unexpected POST")

        transport = Transport()
        driver = DiscordBotDriver(
            bot_token="MTIz.abc.xyz",
            default_channel_id="111111111111111111",
            transport=transport,
        )
        ok, message = driver.test_connection()

        self.assertTrue(ok)
        self.assertIn("AlertBot", message)
        self.assertTrue(transport.url.endswith("/users/@me"))


if __name__ == "__main__":
    unittest.main()
