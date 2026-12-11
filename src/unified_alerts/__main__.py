"""Standalone command-line entry point for Unified Alerts."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import webbrowser
from wsgiref.simple_server import make_server

from unified_alerts.drivers.base import BaseDriver
from unified_alerts.drivers.console import ConsoleDriver
from unified_alerts.drivers.memory import MemoryDriver
from unified_alerts.exceptions import ConfigurationError
from unified_alerts.manager import AlertManager
from unified_alerts.message import Alert
from unified_alerts.playground import create_playground_wsgi_app


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m unified_alerts",
        description="Preview or test Unified Alerts without integrating it into an application.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    console = subparsers.add_parser(
        "console", help="Print a formatted sample alert locally")
    console.add_argument("--title", default="Unified Alerts Console Test")
    console.add_argument("--text", default="Local preview only")
    console.add_argument(
        "--level",
        choices=("info", "success", "warning", "error", "critical"),
        default="info",
    )
    console.add_argument(
        "--field",
        action="append",
        default=[],
        help="Optional KEY=VALUE metadata field; repeat for multiple fields",
    )

    doctor = subparsers.add_parser(
        "doctor", help="Check configured alert credentials")
    add_provider_arguments(doctor)
    doctor.add_argument(
        "--driver", help="Check only one registered environment driver")

    send = subparsers.add_parser(
        "send", help="Send a real alert to a provider")
    add_provider_arguments(send, provider_required=True)
    send.add_argument("--title", default="Unified Alerts Test")
    send.add_argument(
        "--text", default="Unified Alerts standalone delivery test")
    send.add_argument("--level", choices=("info", "success",
                      "warning", "error", "critical"), default="info")
    send.add_argument(
        "--field",
        action="append",
        default=[],
        help="Optional KEY=VALUE metadata field; repeat for multiple fields",
    )

    dashboard = subparsers.add_parser(
        "dashboard", help="Open interactive Slack/Telegram test playground in a browser")
    dashboard.add_argument(
        "--host", default="127.0.0.1", help="Host interface to bind (default: 127.0.0.1)")
    dashboard.add_argument(
        "--port", type=int, default=8000, help="Port to listen on (default: 8000)")
    dashboard.add_argument(
        "--title", default="Unified Alerts Playground", help="Dashboard page heading")
    dashboard.add_argument(
        "--sample", action="store_true", help="Seed sample deliveries for a demo view")
    dashboard.add_argument(
        "--open", action="store_true", help="Open the preview URL in your default browser")
    return parser


def add_provider_arguments(
    parser: argparse.ArgumentParser,
    *,
    provider_required: bool = False,
) -> None:
    parser.add_argument(
        "--provider",
        choices=("slack_webhook", "slack_bot", "telegram", "discord_webhook", "discord_bot"),
        required=provider_required,
        help="Provider to test",
    )
    parser.add_argument(
        "--prompt",
        action="store_true",
        help="Securely prompt for missing secrets instead of exposing them in process arguments",
    )
    parser.add_argument(
        "--secret-stdin",
        action="store_true",
        help="Read the provider secret from standard input (one line) instead of argv",
    )
    parser.add_argument("--channel", help="Slack channel name or channel ID")
    parser.add_argument("--channel-id", help="Discord numeric channel snowflake ID")
    parser.add_argument("--chat-id", help="Telegram chat ID")


def _level_alert(level: str, title: str, text: str):
    factory = getattr(Alert, level)
    return factory(title, text)


def _apply_fields(message, raw_fields: list[str]) -> str | None:
    for item in raw_fields:
        if "=" not in item:
            return f"Invalid --field '{item}'. Expected KEY=VALUE."
        key, value = item.split("=", 1)
        if not key.strip():
            return f"Invalid --field '{item}'. Key must not be empty."
        message.field(key.strip(), value)
    return None


def _resolve_secret(
    env_name: str,
    label: str,
    *,
    prompt: bool = False,
    from_stdin: bool = False,
) -> str | None:
    value = os.getenv(env_name)
    if value:
        return value.strip()
    if from_stdin:
        stdin_value = sys.stdin.readline().rstrip("\r\n").strip()
        return stdin_value or None
    if prompt:
        entered = getpass.getpass(f"{label}: ").strip()
        return entered or None
    return None


def _build_live_manager(args: argparse.Namespace) -> tuple[AlertManager | None, str | None]:
    manager = AlertManager()
    provider = args.provider
    prompt = getattr(args, "prompt", False)
    from_stdin = getattr(args, "secret_stdin", False)

    try:
        if provider is None:
            webhook_url = os.getenv("SLACK_WEBHOOK_URL")
            bot_token = os.getenv("SLACK_BOT_TOKEN")
            slack_channel = os.getenv("SLACK_CHANNEL")
            telegram_token = os.getenv("TELEGRAM_BOT_TOKEN")
            telegram_chat = os.getenv("TELEGRAM_CHAT_ID")
            discord_webhook = os.getenv("DISCORD_WEBHOOK_URL")
            discord_token = os.getenv("DISCORD_BOT_TOKEN")
            discord_channel_id = os.getenv("DISCORD_CHANNEL_ID")

            if bot_token and not slack_channel:
                return None, "Missing Slack channel for SLACK_BOT_TOKEN. Set SLACK_CHANNEL."
            if discord_token and not discord_channel_id:
                return (
                    None,
                    "Missing Discord channel ID for DISCORD_BOT_TOKEN. Set DISCORD_CHANNEL_ID.",
                )

            if webhook_url:
                from unified_alerts.drivers.slack_webhook import SlackWebhookDriver
                manager.register("slack_webhook", SlackWebhookDriver(
                    webhook_url), as_default=True)
            if bot_token and slack_channel:
                from unified_alerts.drivers.slack_bot import SlackBotDriver
                manager.register("slack_bot", SlackBotDriver(
                    bot_token=bot_token, default_channel=slack_channel), as_default=True)
            if telegram_token and telegram_chat:
                from unified_alerts.drivers.telegram import TelegramDriver
                manager.register("telegram", TelegramDriver(
                    bot_token=telegram_token, default_chat_id=telegram_chat), as_default=True)
            if discord_webhook:
                from unified_alerts.drivers.discord_webhook import DiscordWebhookDriver
                manager.register("discord_webhook", DiscordWebhookDriver(
                    discord_webhook), as_default=True)
            if discord_token and discord_channel_id:
                from unified_alerts.drivers.discord_bot import DiscordBotDriver
                manager.register(
                    "discord_bot",
                    DiscordBotDriver(
                        bot_token=discord_token,
                        default_channel_id=discord_channel_id,
                    ),
                    as_default=True,
                )

            has_live = any(
                manager.get_driver(name) is not None
                for name in (
                    "slack_webhook",
                    "slack_bot",
                    "telegram",
                    "discord_webhook",
                    "discord_bot",
                )
            )
            return (manager if has_live else None), None

        if provider == "slack_webhook":
            webhook_url = _resolve_secret(
                "SLACK_WEBHOOK_URL",
                "Slack incoming webhook URL",
                prompt=prompt,
                from_stdin=from_stdin,
            )
            if not webhook_url:
                return None, (
                    "Missing Slack webhook URL. Export SLACK_WEBHOOK_URL, pass --prompt, "
                    "or pipe via --secret-stdin."
                )
            from unified_alerts.drivers.slack_webhook import SlackWebhookDriver
            manager.register("slack_webhook", SlackWebhookDriver(
                webhook_url), as_default=True)

        elif provider == "slack_bot":
            token = _resolve_secret(
                "SLACK_BOT_TOKEN",
                "Slack bot token (xoxb-...)",
                prompt=prompt,
                from_stdin=from_stdin,
            )
            channel = args.channel or os.getenv("SLACK_CHANNEL")
            if not token:
                return None, (
                    "Missing Slack bot token. Export SLACK_BOT_TOKEN, pass --prompt, "
                    "or pipe via --secret-stdin."
                )
            if not channel:
                return None, "Missing Slack channel. Use --channel or SLACK_CHANNEL."
            from unified_alerts.drivers.slack_bot import SlackBotDriver
            manager.register("slack_bot", SlackBotDriver(
                bot_token=token, default_channel=channel), as_default=True)

        elif provider == "telegram":
            token = _resolve_secret(
                "TELEGRAM_BOT_TOKEN",
                "Telegram bot token",
                prompt=prompt,
                from_stdin=from_stdin,
            )
            chat_id = args.chat_id or os.getenv("TELEGRAM_CHAT_ID")
            if not token:
                return None, (
                    "Missing Telegram bot token. Export TELEGRAM_BOT_TOKEN, pass --prompt, "
                    "or pipe via --secret-stdin."
                )
            if not chat_id:
                return None, "Missing Telegram chat ID. Use --chat-id or TELEGRAM_CHAT_ID."
            from unified_alerts.drivers.telegram import TelegramDriver
            manager.register("telegram", TelegramDriver(
                bot_token=token, default_chat_id=chat_id), as_default=True)

        elif provider == "discord_webhook":
            webhook_url = _resolve_secret(
                "DISCORD_WEBHOOK_URL",
                "Discord incoming webhook URL",
                prompt=prompt,
                from_stdin=from_stdin,
            )
            if not webhook_url:
                return None, (
                    "Missing Discord webhook URL. Export DISCORD_WEBHOOK_URL, pass --prompt, "
                    "or pipe via --secret-stdin."
                )
            from unified_alerts.drivers.discord_webhook import DiscordWebhookDriver
            manager.register("discord_webhook", DiscordWebhookDriver(
                webhook_url), as_default=True)

        elif provider == "discord_bot":
            token = _resolve_secret(
                "DISCORD_BOT_TOKEN",
                "Discord bot token",
                prompt=prompt,
                from_stdin=from_stdin,
            )
            channel_id = args.channel_id or args.channel or os.getenv("DISCORD_CHANNEL_ID")
            if not token:
                return None, (
                    "Missing Discord bot token. Export DISCORD_BOT_TOKEN, pass --prompt, "
                    "or pipe via --secret-stdin."
                )
            if not channel_id:
                return None, (
                    "Missing Discord channel ID. Use --channel-id or DISCORD_CHANNEL_ID."
                )
            from unified_alerts.drivers.discord_bot import DiscordBotDriver
            manager.register("discord_bot", DiscordBotDriver(
                bot_token=token, default_channel_id=channel_id), as_default=True)
    except ConfigurationError as exc:
        return None, str(exc)

    return manager, None


class _SimulatedFailingDriver(BaseDriver):
    """Preview-only driver used to illustrate failed deliveries in the local dashboard."""

    name = "telegram"

    def send(self, message) -> bool:
        self.last_error = "HTTP 400: chat not found (simulated preview)"
        return False

    def test_connection(self) -> tuple[bool, str]:
        return False, "Simulated preview driver"


def create_preview_dashboard_manager(*, include_sample: bool = False) -> AlertManager:
    """Create an isolated AlertManager, empty by default or seeded when include_sample=True."""
    manager = AlertManager()
    if not include_sample:
        return manager

    manager.register("slack_bot", MemoryDriver(), as_default=True)
    manager.register("telegram", _SimulatedFailingDriver(), as_default=True)

    Alert.success("Deployment Succeeded").send(manager=manager)
    Alert.warning("High Memory Usage").to_driver("slack_bot").send(manager=manager)
    return manager


create_dashboard_wsgi_app = create_playground_wsgi_app


def _can_open_browser() -> bool:
    if os.getenv("BROWSER", "").strip().lower() == "none":
        return False
    if os.getenv("SSH_CONNECTION") or os.getenv("SSH_TTY"):
        return False
    if sys.platform.startswith("linux") and not (
        os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")
    ):
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "console":
        manager = AlertManager().register("console", ConsoleDriver(), as_default=True)
        message = _level_alert(args.level, args.title, args.text)
        field_error = _apply_fields(message, args.field)
        if field_error:
            print(field_error)
            return 2
        results = message.send(manager=manager)
        return 0 if all(results.values()) else 1

    if args.command == "dashboard":
        if args.port < 0 or args.port > 65535:
            print(f"Invalid --port '{args.port}'. Expected 0-65535.")
            return 2

        manager = create_preview_dashboard_manager(include_sample=args.sample)
        app = create_playground_wsgi_app(manager, title=args.title)
        if args.host in ("0.0.0.0", "::"):  # noqa: S104  # warn user on wildcard bind
            print(
                "Warning: binding the unauthenticated preview dashboard to all network "
                "interfaces exposes alert titles and errors on your network."
            )
        try:
            with make_server(args.host, args.port, app) as server:
                url = f"http://{args.host}:{server.server_port}/"
                print(f"Unified Alerts dashboard preview running at {url} (Ctrl+C to stop)")
                if args.open:
                    if _can_open_browser():
                        if not webbrowser.open(url):
                            print(f"Could not launch browser automatically; open {url} manually.")
                    else:
                        print(
                            f"Browser auto-open skipped in headless/SSH/BROWSER=none environment; "
                            f"open {url} manually."
                        )
                server.serve_forever()
        except KeyboardInterrupt:
            print("\nDashboard preview stopped.")
            return 0
        except OSError as exc:
            print(f"Could not start dashboard server on {args.host}:{args.port}: {exc}")
            return 1
        return 0

    if args.command == "doctor":
        manager, error = _build_live_manager(args)
        if error:
            print(error)
            return 2
        if manager is None:
            print("No Slack or Telegram credentials are configured.")
            return 2

        results = manager.test(args.driver)
        if not results:
            print("No alert drivers are configured.")
            return 1

        exit_code = 0
        for name, (ok, message) in results.items():
            print(f"{'[OK]' if ok else '[FAIL]'} {name}: {message}")
            if not ok:
                exit_code = 1
        return exit_code

    manager, error = _build_live_manager(args)
    if error:
        print(error)
        return 2
    if manager is None:
        print("No Slack or Telegram credentials are configured.")
        return 2

    if not args.title.strip() and not args.text.strip():
        print("A title or message text is required.")
        return 2

    message = _level_alert(args.level, args.title, args.text)
    field_error = _apply_fields(message, args.field)
    if field_error:
        print(field_error)
        return 2

    results = message.send_detailed(manager=manager)

    exit_code = 0
    for name, result in results.items():
        status = "[SENT]" if result.success else "[FAILED]"
        detail = "" if result.success else f" - {result.error}"
        print(f"{status} {name}{detail}")
        if not result.success:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
