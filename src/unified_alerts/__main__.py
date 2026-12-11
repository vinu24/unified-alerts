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
from unified_alerts.manager import PROVIDER_SPECS, AlertManager, create_driver
from unified_alerts.message import Alert
from unified_alerts.playground import create_playground_wsgi_app

_LIVE_CLI_METADATA: dict[str, dict[str, object]] = {
    "slack_webhook": {
        "secret_label": "Slack incoming webhook URL",
        "secret_desc": "Slack webhook URL",
    },
    "slack_bot": {
        "secret_label": "Slack bot token (xoxb-...)",
        "secret_desc": "Slack bot token",
        "target_label": "Slack channel",
        "target_flags": ("--channel",),
        "target_arg": "channel",
    },
    "telegram": {
        "secret_label": "Telegram bot token",
        "secret_desc": "Telegram bot token",
        "target_label": "Telegram chat ID",
        "target_flags": ("--chat-id",),
        "target_arg": "chat_id",
    },
    "discord_webhook": {
        "secret_label": "Discord incoming webhook URL",
        "secret_desc": "Discord webhook URL",
    },
    "discord_bot": {
        "secret_label": "Discord bot token",
        "secret_desc": "Discord bot token",
        "target_label": "Discord channel ID",
        "target_flags": ("--channel-id", "--channel"),
        "target_arg": "channel_id",
    },
    "google_chat_webhook": {
        "secret_label": "Google Chat incoming webhook URL",
        "secret_desc": "Google Chat webhook URL",
    },
    "google_chat_bot": {
        "secret_label": "Google Chat Bearer token",
        "secret_desc": "Google Chat Bearer token",
        "target_label": "Google Chat space ID",
        "target_flags": ("--space-id", "--channel"),
        "target_arg": "space_id",
    },
}
_LIVE_PROVIDER_NAMES = tuple(_LIVE_CLI_METADATA)
_SPEC_MAP = {spec.name: spec for spec in PROVIDER_SPECS}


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
        choices=_LIVE_PROVIDER_NAMES,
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
    parser.add_argument("--space-id", help="Google Chat space ID (e.g. AAAA... or spaces/AAAA...)")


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


def _instantiate_cli_driver(
    provider_name: str,
    secret: str,
    target: str | None = None,
):
    spec = _SPEC_MAP[provider_name]
    cfg: dict[str, object] = {}
    if spec.url_key:
        cfg[spec.url_key] = secret
    elif spec.auth_kwarg:
        cfg[spec.auth_kwarg] = secret
    if spec.target_key and target is not None:
        cfg[spec.target_key] = target
    return create_driver(provider_name, cfg)


def _build_live_manager(args: argparse.Namespace) -> tuple[AlertManager | None, str | None]:
    manager = AlertManager()
    provider = args.provider
    prompt = getattr(args, "prompt", False)
    from_stdin = getattr(args, "secret_stdin", False)

    try:
        if provider is None:
            for name, meta in _LIVE_CLI_METADATA.items():
                spec = _SPEC_MAP[name]
                secret = os.getenv(spec.env_credential or "")
                if not secret:
                    continue
                target: str | None = None
                if spec.env_target:
                    target = os.getenv(spec.env_target)
                    if not target:
                        target_label = meta["target_label"]
                        return (
                            None,
                            f"Missing {target_label} for {spec.env_credential}. "
                            f"Set {spec.env_target}.",
                        )
                if driver := _instantiate_cli_driver(name, secret, target):
                    manager.register(name, driver, as_default=True)

            has_live = any(manager.get_driver(name) is not None for name in _LIVE_PROVIDER_NAMES)
            return (manager if has_live else None), None

        spec = _SPEC_MAP[provider]
        meta = _LIVE_CLI_METADATA[provider]
        secret = _resolve_secret(
            spec.env_credential or "",
            str(meta["secret_label"]),
            prompt=prompt,
            from_stdin=from_stdin,
        )
        if not secret:
            return None, (
                f"Missing {meta['secret_desc']}. Export {spec.env_credential}, "
                "pass --prompt, or pipe via --secret-stdin."
            )

        target_val: str | None = None
        if spec.target_key:
            target_arg = str(meta["target_arg"])
            target_val = getattr(args, target_arg, None)
            if not target_val and target_arg in ("channel_id", "space_id"):
                target_val = getattr(args, "channel", None)
            if not target_val and spec.env_target:
                target_val = os.getenv(spec.env_target)
            if not target_val:
                primary_flag = tuple(meta["target_flags"])[0]
                return (
                    None,
                    f"Missing {meta['target_label']}. Use {primary_flag} or {spec.env_target}.",
                )

        if driver := _instantiate_cli_driver(provider, secret, target_val):
            manager.register(provider, driver, as_default=True)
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
