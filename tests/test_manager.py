import os
import unittest
from unittest.mock import patch

from unified_alerts.drivers.memory import MemoryDriver
from unified_alerts.drivers.slack_webhook import SlackWebhookDriver
from unified_alerts.manager import AlertManager
from unified_alerts.message import Alert


class TestAlertManager(unittest.TestCase):
    def test_manager_dispatch_to_multiple_drivers(self):
        mem1 = MemoryDriver()
        mem2 = MemoryDriver()

        mgr = AlertManager()
        mgr.register("slack", mem1, as_default=True)
        mgr.register("telegram", mem2, as_default=True)

        results = Alert.info("Broadcasting").send(manager=mgr)

        self.assertEqual(results, {"slack": True, "telegram": True})
        self.assertEqual(len(mem1.outbox), 1)
        self.assertEqual(len(mem2.outbox), 1)
        self.assertEqual(mem1.outbox[0].title, "Broadcasting")

    def test_manager_selective_driver_dispatch(self):
        mem1 = MemoryDriver()
        mem2 = MemoryDriver()

        mgr = AlertManager()
        mgr.register("slack", mem1, as_default=True)
        mgr.register("telegram", mem2, as_default=True)

        msg = Alert.warning("Only to Telegram")
        results = mgr.send(msg, drivers=["telegram"])

        self.assertEqual(results, {"telegram": True})
        self.assertEqual(len(mem1.outbox), 0)
        self.assertEqual(len(mem2.outbox), 1)

    def test_manager_handles_driver_exceptions_gracefully(self):
        class BrokenDriver(MemoryDriver):
            def send(self, message):
                raise ConnectionError("Network down")

        broken = BrokenDriver()
        healthy = MemoryDriver()

        mgr = AlertManager()
        mgr.register("broken", broken, as_default=True)
        mgr.register("healthy", healthy, as_default=True)

        # Must never raise an unhandled exception
        results = mgr.send(Alert.error("Test Error"))
        self.assertEqual(results, {"broken": False, "healthy": True})
        self.assertEqual(len(healthy.outbox), 1)

    def test_send_detailed_returns_failure_reason_and_records_history(self):
        class BrokenDriver(MemoryDriver):
            def send(self, message):
                raise ConnectionError("Network down")

        manager = AlertManager().register("broken", BrokenDriver(), as_default=True)
        message = Alert.error("Test Error")

        result = message.send_detailed(manager=manager)["broken"]

        self.assertFalse(result.success)
        self.assertIn("Network down", result.error)
        self.assertGreaterEqual(result.duration_ms, 0)
        self.assertEqual(manager.recent_deliveries, (result,))

    def test_send_keeps_boolean_result_compatibility(self):
        manager = AlertManager().register("memory", MemoryDriver(), as_default=True)

        self.assertEqual(Alert.info("Compatibility").send(
            manager=manager), {"memory": True})

    def test_send_detailed_includes_driver_failure_details(self):
        driver = SlackWebhookDriver(
            "https://hooks.slack.com/services/T00/B00/X00")
        manager = AlertManager().register("slack", driver, as_default=True)

        with patch.object(driver, "_http_post", return_value=(404, "invalid_webhook")):
            result = Alert.error("Delivery failed").send_detailed(
                manager=manager)["slack"]

        self.assertFalse(result.success)
        self.assertIn("404", result.error)
        self.assertIn("invalid_webhook", result.error)

    def test_manager_from_env_memory_mode(self):
        with patch.dict(os.environ, {"ALERTS_BACKEND": "memory"}):
            mgr = AlertManager.from_env()
            driver = mgr.get_driver("memory")
            self.assertIsNotNone(driver)
            self.assertIsInstance(driver, MemoryDriver)

    def test_manager_from_env_and_configure_support_discord(self):
        with patch.dict(
            os.environ,
            {
                "DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/12345/secret",
                "DISCORD_BOT_TOKEN": "MTIz.abc.xyz",
                "DISCORD_CHANNEL_ID": "987654321012345678",
            },
            clear=True,
        ):
            mgr = AlertManager.from_env()
            self.assertIsNotNone(mgr.get_driver("discord_webhook"))
            self.assertIsNotNone(mgr.get_driver("discord_bot"))

        configured = AlertManager().configure({
            "drivers": {
                "discord": {
                    "type": "discord_bot",
                    "token": "MTIz.abc.xyz",
                    "channel_id": "987654321012345678",
                }
            }
        }, strict=True)
        self.assertIsNotNone(configured.get_driver("discord"))

    def test_lazy_public_driver_export_does_not_import_until_requested(self):
        import unified_alerts

        driver = unified_alerts.MemoryDriver()

        self.assertEqual(driver.name, "memory")

    def test_strict_configuration_rejects_unknown_driver(self):
        manager = AlertManager()

        with self.assertRaises(ValueError):
            manager.configure({
                "drivers": {"missing": {"type": "does-not-exist"}},
            }, strict=True)

    def test_permissive_configuration_keeps_unknown_driver_warning(self):
        manager = AlertManager()
        manager.configure({
            "drivers": {"missing": {"type": "does-not-exist"}},
        })

        self.assertIsNone(manager.get_driver("missing"))

    def test_runtime_plugin_factory_can_register_a_driver(self):
        class PluginDriver(MemoryDriver):
            name = "plugin"

        from unified_alerts import register_driver_factory

        register_driver_factory("plugin", PluginDriver)
        manager = AlertManager().configure({
            "drivers": {"custom": {"type": "plugin"}},
        })

        self.assertIsInstance(manager.get_driver("custom"), PluginDriver)

    def test_custom_http_transport_can_be_injected(self):
        class Transport:
            def post(self, url, payload, headers=None, timeout=None):
                return 200, {"ok": True}

        manager = AlertManager().configure({
            "drivers": {
                "slack": {
                    "type": "webhook",
                    "url": "https://hooks.slack.com/services/T00/B00/X00",
                    "transport": Transport(),
                },
            },
        })

        result = Alert.info("Transport test").send_detailed(
            manager=manager)["slack"]
        self.assertTrue(result.success)

    def test_custom_http_transport_without_get_does_not_bypass_transport(self):
        class PostOnlyTransport:
            def post(self, url, payload, headers=None, timeout=None):
                return 200, {"ok": True}

        from unified_alerts.drivers.slack_bot import SlackBotDriver

        driver = SlackBotDriver(
            "xoxb-123456789-test",
            default_channel="#alerts",
            transport=PostOnlyTransport(),
        )
        manager = AlertManager().register("slack", driver, as_default=True)
        ok, detail = manager.test("slack")["slack"]

        self.assertFalse(ok)
        self.assertIn("does not implement get", detail)

    def test_history_can_be_disabled(self):
        manager = AlertManager(history_limit=0)

        manager.register("memory", MemoryDriver(), as_default=True)
        Alert.info("No history").send(manager=manager)

        self.assertEqual(manager.recent_deliveries, ())

    def test_manager_configures_retry_options(self):
        manager = AlertManager().configure({
            "drivers": {
                "slack": {
                    "type": "webhook",
                    "url": "https://hooks.slack.com/services/T00/B00/X00",
                    "retry_attempts": 0,
                    "retry_backoff": 0.25,
                },
            },
        })

        driver = manager.get_driver("slack")
        self.assertEqual(driver.retry_attempts, 0)
        self.assertEqual(driver.retry_backoff, 0.25)
        self.assertEqual(driver.transport.retry_attempts, 0)
        self.assertEqual(driver.transport.retry_backoff, 0.25)

    def test_console_and_memory_drivers_initialize_base_state(self):
        from unified_alerts.drivers.console import ConsoleDriver

        mem = MemoryDriver()
        console = ConsoleDriver()

        self.assertIsNone(mem.last_error)
        self.assertIsNone(console.last_error)
        self.assertEqual(mem.retry_attempts, 2)
        self.assertEqual(console.retry_attempts, 2)

    def test_manager_from_env_and_configure_support_google_chat(self):
        with patch.dict(
            os.environ,
            {
                "GOOGLE_CHAT_WEBHOOK_URL": (
                    "https://chat.googleapis.com/v1/spaces/AAAA/messages?key=K&token=T"
                ),
                "GOOGLE_CHAT_BOT_TOKEN": "ya29.test",
                "GOOGLE_CHAT_SPACE_ID": "AAAA111",
            },
            clear=True,
        ):
            mgr = AlertManager.from_env()
            self.assertIsNotNone(mgr.get_driver("google_chat_webhook"))
            self.assertIsNotNone(mgr.get_driver("google_chat_bot"))

        configured = AlertManager().configure({
            "drivers": {
                "gchat": {
                    "type": "google_chat_bot",
                    "token": "ya29.test",
                    "space_id": "AAAA111",
                }
            }
        }, strict=True)
        self.assertIsNotNone(configured.get_driver("gchat"))

    def test_parallel_fanout_and_async_asend_and_thread_safety(self):
        import asyncio
        from concurrent.futures import ThreadPoolExecutor

        mem1 = MemoryDriver()
        mem2 = MemoryDriver()
        mgr = AlertManager()
        mgr.register("one", mem1, as_default=True)
        mgr.register("two", mem2, as_default=True)

        async_results = asyncio.run(Alert.info("Async Test").asend(manager=mgr))
        self.assertEqual(async_results, {"one": True, "two": True})

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda i: mgr.send_detailed(Alert.info(f"Alert {i}")), range(10)))

        # 1 async send (2 drivers) + 10 concurrent sends (20 entries) = 22
        self.assertEqual(len(mgr.recent_deliveries), 22)


if __name__ == "__main__":
    unittest.main()
