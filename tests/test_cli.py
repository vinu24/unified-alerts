import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from unified_alerts.__main__ import (
    _can_open_browser,
    build_parser,
    create_dashboard_wsgi_app,
    create_preview_dashboard_manager,
    main,
)


class TestStandaloneCLI(unittest.TestCase):
    def test_help_lists_standalone_modes(self):
        parser = build_parser()

        with (
            patch("sys.argv", ["unified-alerts", "--help"]),
            self.assertRaises(SystemExit) as raised,
        ):
            parser.parse_args(["--help"])

        self.assertEqual(raised.exception.code, 0)

    def test_console_mode_prints_sample_alert(self):
        output = StringIO()

        with (
            patch.dict(os.environ, {}, clear=True),
            redirect_stdout(output),
        ):
            exit_code = main(["console"])
            self.assertNotIn("ALERTS_BACKEND", os.environ)

        self.assertEqual(exit_code, 0)
        self.assertIn("Unified Alerts Console Test", output.getvalue())

    def test_doctor_rejects_console_fallback(self):
        output = StringIO()

        with patch.dict(os.environ, {}, clear=True), redirect_stdout(output):
            exit_code = main(["doctor"])

        self.assertEqual(exit_code, 2)
        self.assertIn("No Slack or Telegram credentials", output.getvalue())

    def test_doctor_requires_slack_channel_for_bot_env(self):
        output = StringIO()

        with (
            patch.dict(os.environ, {"SLACK_BOT_TOKEN": "xoxb-test-token"}, clear=True),
            redirect_stdout(output),
        ):
            exit_code = main(["doctor"])

        self.assertEqual(exit_code, 2)
        self.assertIn("Missing Slack channel", output.getvalue())

    def test_send_rejects_secret_cli_flags(self):
        with self.assertRaises(SystemExit) as raised:
            main([
                "send",
                "--provider",
                "slack_bot",
                "--token",
                "xoxb-test-token",
            ])

        self.assertEqual(raised.exception.code, 2)

    def test_send_rejects_missing_provider(self):
        with self.assertRaises(SystemExit) as raised:
            main([
                "send",
                "--title",
                "CLI Test",
                "--text",
                "Standalone delivery",
            ])

        self.assertEqual(raised.exception.code, 2)

    def test_send_rejects_missing_slack_bot_credentials(self):
        output = StringIO()

        with patch.dict(os.environ, {}, clear=True), redirect_stdout(output):
            exit_code = main([
                "send",
                "--provider",
                "slack_bot",
                "--title",
                "CLI Test",
                "--text",
                "Standalone delivery",
            ])

        self.assertEqual(exit_code, 2)
        self.assertIn("Missing Slack bot token", output.getvalue())

    def test_send_accepts_explicit_slack_bot_inputs(self):
        output = StringIO()

        with (
            patch.dict(os.environ, {"SLACK_BOT_TOKEN": "xoxb-test-token"}, clear=True),
            patch("unified_alerts.drivers.slack_bot.SlackBotDriver.send", return_value=True),
            redirect_stdout(output),
        ):
            exit_code = main([
                "send",
                "--provider",
                "slack_bot",
                "--channel",
                "C123",
                "--title",
                "CLI Test",
                "--text",
                "Standalone delivery",
                "--field",
                "Service=api",
            ])

        self.assertEqual(exit_code, 0)
        self.assertIn("[SENT] slack_bot", output.getvalue())

    def test_send_accepts_prompt_and_stdin_secrets(self):
        output = StringIO()

        with (
            patch.dict(os.environ, {}, clear=True),
            patch("getpass.getpass", return_value="xoxb-prompt-token"),
            patch("unified_alerts.drivers.slack_bot.SlackBotDriver.send", return_value=True),
            redirect_stdout(output),
        ):
            exit_code = main([
                "send",
                "--provider",
                "slack_bot",
                "--prompt",
                "--channel",
                "#alerts",
            ])

        self.assertEqual(exit_code, 0)
        self.assertIn("[SENT] slack_bot", output.getvalue())

        stdin_output = StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("sys.stdin", StringIO("123456:ABC-DEF\n")),
            patch("unified_alerts.drivers.telegram.TelegramDriver.send", return_value=True),
            redirect_stdout(stdin_output),
        ):
            exit_code = main([
                "send",
                "--provider",
                "telegram",
                "--secret-stdin",
                "--chat-id",
                "-100123",
            ])

        self.assertEqual(exit_code, 0)
        self.assertIn("[SENT] telegram", stdin_output.getvalue())

    def test_send_rejects_invalid_token_without_traceback(self):
        output = StringIO()

        with (
            patch.dict(os.environ, {"SLACK_BOT_TOKEN": "bad-token"}, clear=True),
            redirect_stdout(output),
        ):
            exit_code = main([
                "send",
                "--provider",
                "slack_bot",
                "--channel",
                "#alerts",
            ])

        self.assertEqual(exit_code, 2)
        self.assertIn("xoxb-", output.getvalue())

    def test_send_rejects_malformed_field(self):
        output = StringIO()

        with (
            patch.dict(os.environ, {"SLACK_BOT_TOKEN": "xoxb-test-token"}, clear=True),
            redirect_stdout(output),
        ):
            exit_code = main([
                "send",
                "--provider",
                "slack_bot",
                "--channel",
                "#alerts",
                "--field",
                "missing_equals",
            ])

        self.assertEqual(exit_code, 2)
        self.assertIn("Expected KEY=VALUE", output.getvalue())

    def test_dashboard_wsgi_preview_renders_sample_deliveries_and_csp(self):
        manager = create_preview_dashboard_manager(include_sample=True)
        app = create_dashboard_wsgi_app(manager, title="Browser Preview")
        captured: dict[str, object] = {}

        def start_response(status, headers):
            captured["status"] = status
            captured["headers"] = {k.lower(): v for k, v in headers}

        body = b"".join(app({}, start_response)).decode("utf-8")

        self.assertEqual(captured["status"], "200 OK")
        self.assertIn("content-security-policy", captured["headers"])
        self.assertIn("Browser Preview", body)
        self.assertIn("Deployment Succeeded", body)
        self.assertIn("Delivered", body)
        self.assertIn("Failed", body)
        self.assertIn("chat not found (simulated preview)", body)

    def test_dashboard_rejects_invalid_port(self):
        output = StringIO()

        with redirect_stdout(output):
            exit_code = main(["dashboard", "--port", "70000"])

        self.assertEqual(exit_code, 2)
        self.assertIn("Invalid --port", output.getvalue())

    def test_browser_open_respects_headless_and_browser_none(self):
        with patch.dict(os.environ, {"BROWSER": "none"}, clear=True):
            self.assertFalse(_can_open_browser())

        with patch.dict(os.environ, {"SSH_CONNECTION": "1.2.3.4 22"}, clear=True):
            self.assertFalse(_can_open_browser())

        with (
            patch("sys.platform", "linux"),
            patch.dict(os.environ, {}, clear=True),
        ):
            self.assertFalse(_can_open_browser())

        with (
            patch("sys.platform", "linux"),
            patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True),
        ):
            self.assertTrue(_can_open_browser())


if __name__ == "__main__":
    unittest.main()
