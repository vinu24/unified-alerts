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

    def test_doctor_and_send_support_discord(self):
        doctor_out = StringIO()
        with (
            patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "MTIz.abc.xyz"}, clear=True),
            redirect_stdout(doctor_out),
        ):
            exit_code = main(["doctor"])
        self.assertEqual(exit_code, 2)
        self.assertIn("Missing Discord channel ID", doctor_out.getvalue())

        send_out = StringIO()
        with (
            patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "MTIz.abc.xyz"}, clear=True),
            patch("unified_alerts.drivers.discord_bot.DiscordBotDriver.send", return_value=True),
            redirect_stdout(send_out),
        ):
            exit_code = main([
                "send",
                "--provider",
                "discord_bot",
                "--channel-id",
                "123456789012345678",
                "--title",
                "Discord Test",
            ])
        self.assertEqual(exit_code, 0)
        self.assertIn("[SENT] discord_bot", send_out.getvalue())

    def test_doctor_and_send_support_google_chat(self):
        doctor_out = StringIO()
        with (
            patch.dict(os.environ, {"GOOGLE_CHAT_BOT_TOKEN": "ya29.test"}, clear=True),
            redirect_stdout(doctor_out),
        ):
            exit_code = main(["doctor"])
        self.assertEqual(exit_code, 2)
        self.assertIn("Missing Google Chat space ID", doctor_out.getvalue())

        send_out = StringIO()
        with (
            patch.dict(os.environ, {"GOOGLE_CHAT_BOT_TOKEN": "ya29.test"}, clear=True),
            patch(
                "unified_alerts.drivers.google_chat_bot.GoogleChatBotDriver.send",
                return_value=True,
            ),
            redirect_stdout(send_out),
        ):
            exit_code = main([
                "send",
                "--provider",
                "google_chat_bot",
                "--space-id",
                "AAAA111",
                "--title",
                "Google Chat Test",
            ])
        self.assertEqual(exit_code, 0)
        self.assertIn("[SENT] google_chat_bot", send_out.getvalue())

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

    def test_dashboard_wsgi_preview_renders_tabs_empty_by_default_and_handles_send_clear(self):
        import re
        from io import BytesIO
        from urllib.parse import urlencode

        manager = create_preview_dashboard_manager()
        self.assertEqual(manager.recent_deliveries, ())

        app = create_dashboard_wsgi_app(manager, title="Browser Preview")
        captured: dict[str, object] = {}

        def start_response(status, headers):
            captured["status"] = status
            captured["headers"] = {k.lower(): v for k, v in headers}

        body = b"".join(app({}, start_response)).decode("utf-8")

        self.assertEqual(captured["status"], "200 OK")
        self.assertIn("content-security-policy", captured["headers"])
        self.assertIn("Browser Preview", body)
        self.assertIn("No alert deliveries recorded in this process yet.", body)
        self.assertIn("Webhook URL", body)
        self.assertIn("Bot Token + Channel", body)
        self.assertIn("Telegram", body)
        self.assertIn("Discord", body)
        self.assertIn("Google Chat", body)

        match = re.search(r'name="csrf_token" value="([^"]+)"', body)
        self.assertIsNotNone(match)
        csrf_token = match.group(1)

        form_bytes = urlencode({
            "csrf_token": csrf_token,
            "provider": "slack_bot",
            "token": "xoxb-super-secret",
            "channel": "#alerts",
            "level": "success",
            "title": "Playground Send",
            "text": "Hello team",
        }).encode("utf-8")

        post_captured: dict[str, object] = {}

        def post_start_response(status, headers):
            post_captured["status"] = status
            post_captured["headers"] = {k.lower(): v for k, v in headers}

        with patch("unified_alerts.drivers.slack_bot.SlackBotDriver.send", return_value=True):
            app(
                {
                    "REQUEST_METHOD": "POST",
                    "PATH_INFO": "/",
                    "CONTENT_LENGTH": str(len(form_bytes)),
                    "wsgi.input": BytesIO(form_bytes),
                },
                post_start_response,
            )

        self.assertEqual(post_captured["status"], "303 See Other")
        self.assertEqual(post_captured["headers"]["location"], "/?tab=slack_bot")
        self.assertEqual(len(manager.recent_deliveries), 1)
        self.assertEqual(manager.recent_deliveries[0].driver, "slack_bot")
        self.assertEqual(manager.recent_deliveries[0].title, "Playground Send")

        after_html = b"".join(
            app({"QUERY_STRING": "tab=slack_bot"}, start_response)
        ).decode("utf-8")
        self.assertIn("Playground Send", after_html)
        self.assertIn("Delivered", after_html)
        self.assertNotIn("xoxb-super-secret", after_html)

        clear_bytes = urlencode({"csrf_token": csrf_token}).encode("utf-8")
        app(
            {
                "REQUEST_METHOD": "POST",
                "PATH_INFO": "/clear",
                "CONTENT_LENGTH": str(len(clear_bytes)),
                "wsgi.input": BytesIO(clear_bytes),
            },
            post_start_response,
        )
        self.assertEqual(manager.recent_deliveries, ())

        guide_captured: dict[str, object] = {}

        def guide_start_response(status, headers):
            guide_captured["status"] = status
            guide_captured["headers"] = {k.lower(): v for k, v in headers}

        guide_html = b"".join(app({"PATH_INFO": "/how-to"}, guide_start_response)).decode("utf-8")
        self.assertEqual(guide_captured["status"], "200 OK")
        self.assertIn("content-security-policy", guide_captured["headers"])
        self.assertIn("How-To Guide", guide_html)
        self.assertIn("Webhook URL", guide_html)
        self.assertIn("Bot Token + Channel", guide_html)
        self.assertIn("Install &amp; Attach Only One Platform", guide_html)
        self.assertIn("Open Slack Webhook in Playground", guide_html)
        self.assertIn("Open Google Chat Webhook in Playground", guide_html)
        self.assertIn("Attach &amp; Configure the Dashboard", guide_html)
        self.assertIn("Integrate Into Your Python Project", guide_html)
        self.assertIn('href="/how-to"', body)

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
