"""Interactive session-scoped web playground for testing Slack and Telegram alerts."""

from __future__ import annotations

import secrets
from functools import lru_cache
from html import escape
from importlib.resources import files
from string import Template
from urllib.parse import parse_qs

from unified_alerts.dashboard import (
    DASHBOARD_SECURITY_HEADERS,
    build_dashboard_view,
    render_delivery_rows,
    render_summary,
)
from unified_alerts.drivers.discord_bot import DiscordBotDriver
from unified_alerts.drivers.discord_webhook import DiscordWebhookDriver
from unified_alerts.drivers.google_chat_bot import GoogleChatBotDriver
from unified_alerts.drivers.google_chat_webhook import GoogleChatWebhookDriver
from unified_alerts.drivers.http import redact_secrets
from unified_alerts.drivers.slack_bot import SlackBotDriver
from unified_alerts.drivers.slack_webhook import SlackWebhookDriver
from unified_alerts.drivers.telegram import TelegramDriver
from unified_alerts.enums import AlertLevel
from unified_alerts.exceptions import ConfigurationError
from unified_alerts.manager import AlertManager
from unified_alerts.message import AlertMessage

MAX_FORM_BYTES = 65_536
_VALID_TABS = (
    "slack_webhook",
    "slack_bot",
    "telegram",
    "discord_webhook",
    "discord_bot",
    "google_chat_webhook",
    "google_chat_bot",
)


def _render_message_fields(prefix: str) -> str:
    options = "".join(
        f'<option value="{escape(lvl.value)}">'
        f"{escape(lvl.emoji)} {escape(lvl.value.title())}</option>"
        for lvl in AlertLevel
    )
    return (
        '<div class="field-row">'
        '<div class="field-group">'
        f'<label for="{prefix}-level">Level</label>'
        f'<select id="{prefix}-level" name="level">{options}</select>'
        "</div>"
        '<div class="field-group">'
        f'<label for="{prefix}-title">Alert Title</label>'
        f'<input id="{prefix}-title" name="title" type="text" required '
        'placeholder="Deployment Succeeded">'
        "</div>"
        "</div>"
        '<div class="field-group">'
        f'<label for="{prefix}-text">Message</label>'
        f'<textarea id="{prefix}-text" name="text" rows="2" '
        'placeholder="Version 1.0.0 deployed cleanly."></textarea>'
        "</div>"
        '<div class="field-row">'
        '<div class="field-group">'
        f'<label for="{prefix}-flabel">Optional Field Label</label>'
        f'<input id="{prefix}-flabel" name="field_label" type="text" placeholder="Environment">'
        "</div>"
        '<div class="field-group">'
        f'<label for="{prefix}-fval">Optional Field Value</label>'
        f'<input id="{prefix}-fval" name="field_value" type="text" placeholder="production">'
        "</div>"
        "</div>"
    )


def _render_header(title: str, *, active_page: str) -> str:
    playground_cls = "nav-link nav-link-active" if active_page == "playground" else "nav-link"
    guide_cls = "nav-link nav-link-active" if active_page == "guide" else "nav-link"
    return (
        "<header>"
        '<div class="header-top">'
        f"<h1>{escape(title)}</h1>"
        '<nav class="top-nav" aria-label="Dashboard navigation">'
        f'<a href="/" class="{playground_cls}">Playground</a>'
        f'<a href="/how-to" class="{guide_cls}">How-To Guide</a>'
        "</nav>"
        "</div>"
        '<p class="subtitle">Local test playground &mdash; credentials stay in memory '
        "for this request only, and results clear when you reset or stop the server.</p>"
        "</header>"
    )


@lru_cache(maxsize=1)
def _load_styles() -> str:
    package = files("unified_alerts")
    base_css = package.joinpath("dashboard.css").read_text(encoding="utf-8")
    playground_css = package.joinpath("playground.css").read_text(encoding="utf-8")
    return f"{base_css}\n{playground_css}"


@lru_cache(maxsize=2)
def _load_template(filename: str) -> Template:
    return Template(files("unified_alerts").joinpath(filename).read_text(encoding="utf-8"))


def render_playground(
    manager: AlertManager,
    *,
    csrf_token: str,
    title: str = "Unified Alerts Playground",
    active_tab: str = "slack_webhook",
    notice: tuple[bool, str] | None = None,
) -> str:
    """Render the tabbed Slack/Telegram/Discord/Google Chat UI and session results."""
    tab = active_tab if active_tab in _VALID_TABS else "slack_webhook"
    slack_checked = "checked" if tab in ("slack_webhook", "slack_bot") else ""
    telegram_checked = "checked" if tab == "telegram" else ""
    discord_checked = "checked" if tab in ("discord_webhook", "discord_bot") else ""
    gchat_checked = "checked" if tab in ("google_chat_webhook", "google_chat_bot") else ""
    webhook_checked = "checked" if tab != "slack_bot" else ""
    bot_checked = "checked" if tab == "slack_bot" else ""
    discord_webhook_checked = "checked" if tab != "discord_bot" else ""
    discord_bot_checked = "checked" if tab == "discord_bot" else ""
    gchat_webhook_checked = "checked" if tab != "google_chat_bot" else ""
    gchat_bot_checked = "checked" if tab == "google_chat_bot" else ""

    notice_html = ""
    if notice is not None:
        ok, text = notice
        css_class = "notice-ok" if ok else "notice-error"
        notice_html = f'<div class="notice {css_class}" role="status">{escape(text)}</div>'

    view = build_dashboard_view(manager.recent_deliveries)
    template = _load_template("playground.html")

    return template.substitute(
        page_title=escape(title),
        header=_render_header(title, active_page="playground"),
        styles=_load_styles(),
        notice=notice_html,
        slack_checked=slack_checked,
        telegram_checked=telegram_checked,
        discord_checked=discord_checked,
        gchat_checked=gchat_checked,
        webhook_checked=webhook_checked,
        bot_checked=bot_checked,
        discord_webhook_checked=discord_webhook_checked,
        discord_bot_checked=discord_bot_checked,
        gchat_webhook_checked=gchat_webhook_checked,
        gchat_bot_checked=gchat_bot_checked,
        csrf_token=escape(csrf_token, quote=True),
        webhook_message_fields=_render_message_fields("sw"),
        bot_message_fields=_render_message_fields("sb"),
        telegram_message_fields=_render_message_fields("tg"),
        discord_webhook_message_fields=_render_message_fields("dw"),
        discord_bot_message_fields=_render_message_fields("db"),
        gchat_webhook_message_fields=_render_message_fields("gcw"),
        gchat_bot_message_fields=_render_message_fields("gcb"),
        summary=render_summary(view),
        rows=render_delivery_rows(view),
    )


def render_how_to_guide(*, title: str = "Unified Alerts Playground") -> str:
    """Render the built-in setup, CLI, and Python integration guide page."""
    template = _load_template("playground_guide.html")
    return template.substitute(
        page_title=escape(title),
        header=_render_header(title, active_page="guide"),
        styles=_load_styles(),
    )


def _read_post_form(environ: dict) -> dict[str, str]:
    raw_len = environ.get("CONTENT_LENGTH") or "0"
    try:
        length = int(raw_len)
    except ValueError as exc:
        raise ValueError("Invalid Content-Length header.") from exc
    if length < 0 or length > MAX_FORM_BYTES:
        raise ValueError("Request body exceeds allowed size limit.")
    stream = environ.get("wsgi.input")
    body_bytes = stream.read(length) if stream and length else b""
    parsed = parse_qs(body_bytes.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {key: values[0] for key, values in parsed.items() if values}


def _dispatch_from_form(
    manager: AlertManager,
    form: dict[str, str],
) -> tuple[str, tuple[bool, str]]:
    provider = (form.get("provider") or "").strip()
    if provider not in _VALID_TABS:
        return "slack_webhook", (False, "Unknown alert platform selected.")

    alert_title = (form.get("title") or "").strip()
    alert_text = (form.get("text") or "").strip()
    if not alert_title and not alert_text:
        return provider, (False, "Alert title or message text is required.")

    raw_level = (form.get("level") or "info").strip().lower()
    try:
        level = AlertLevel(raw_level)
    except ValueError:
        level = AlertLevel.INFO

    message = AlertMessage(title=alert_title or "Test Alert", text=alert_text, level=level)
    field_label = (form.get("field_label") or "").strip()
    field_value = (form.get("field_value") or "").strip()
    if field_label:
        message.field(field_label, field_value)

    try:
        if provider == "slack_webhook":
            webhook_url = (form.get("webhook_url") or "").strip()
            driver = SlackWebhookDriver(webhook_url)
        elif provider == "slack_bot":
            token = (form.get("token") or "").strip()
            channel = (form.get("channel") or "").strip()
            driver = SlackBotDriver(bot_token=token, default_channel=channel)
        elif provider == "discord_webhook":
            webhook_url = (form.get("webhook_url") or "").strip()
            driver = DiscordWebhookDriver(webhook_url)
        elif provider == "discord_bot":
            token = (form.get("token") or "").strip()
            channel_id = (form.get("channel_id") or "").strip()
            driver = DiscordBotDriver(bot_token=token, default_channel_id=channel_id)
        elif provider == "google_chat_webhook":
            webhook_url = (form.get("webhook_url") or "").strip()
            driver = GoogleChatWebhookDriver(webhook_url)
        elif provider == "google_chat_bot":
            token = (form.get("token") or "").strip()
            space_id = (form.get("space_id") or "").strip()
            driver = GoogleChatBotDriver(bot_token=token, default_space_id=space_id)
        else:
            token = (form.get("token") or "").strip()
            chat_id = (form.get("chat_id") or "").strip()
            driver = TelegramDriver(bot_token=token, default_chat_id=chat_id)
    except (ConfigurationError, ValueError) as exc:
        return provider, (False, redact_secrets(str(exc)))

    result = manager.send_ephemeral(provider, driver, message)

    if result.success:
        return provider, (True, f"Alert sent via {provider} ({result.duration_ms:.1f} ms).")
    return provider, (
        False,
        f"Delivery via {provider} failed: {redact_secrets(result.error or 'Unknown error')}",
    )


def create_playground_wsgi_app(
    manager: AlertManager,
    *,
    title: str = "Unified Alerts Playground",
):
    """Build a CSRF-protected WSGI app for testing Slack/Telegram alerts in the browser."""
    csrf_token = secrets.token_urlsafe(32)
    flash_state: dict[str, tuple[bool, str] | None] = {"notice": None}

    def app(environ, start_response):
        method = (environ.get("REQUEST_METHOD") or "GET").upper()
        path = environ.get("PATH_INFO") or "/"
        sec_headers = list(DASHBOARD_SECURITY_HEADERS.items())

        if method == "POST":
            if path not in ("/", "/clear"):
                start_response(
                    "404 Not Found",
                    [("Content-Type", "text/plain; charset=utf-8"), *sec_headers],
                )
                return [b"Not Found"]

            try:
                form = _read_post_form(environ)
            except ValueError as exc:
                start_response(
                    "400 Bad Request",
                    [("Content-Type", "text/plain; charset=utf-8"), *sec_headers],
                )
                return [str(exc).encode("utf-8")]

            submitted_csrf = form.get("csrf_token", "")
            if not secrets.compare_digest(submitted_csrf, csrf_token):
                start_response(
                    "403 Forbidden",
                    [("Content-Type", "text/plain; charset=utf-8"), *sec_headers],
                )
                return [b"Invalid or missing CSRF token."]

            if path == "/clear":
                manager.clear_history()
                flash_state["notice"] = (True, "Session delivery results cleared.")
                redirect_target = "/"
            else:
                active_tab, outcome = _dispatch_from_form(manager, form)
                flash_state["notice"] = outcome
                redirect_target = f"/?tab={active_tab}"

            start_response(
                "303 See Other",
                [("Location", redirect_target), *sec_headers],
            )
            return [b""]

        if method not in ("GET", "HEAD"):
            start_response(
                "405 Method Not Allowed",
                [
                    ("Content-Type", "text/plain; charset=utf-8"),
                    ("Allow", "GET, HEAD, POST"),
                    *sec_headers,
                ],
            )
            return [b"Method Not Allowed"]

        if path == "/how-to":
            body = render_how_to_guide(title=title).encode("utf-8")
            start_response(
                "200 OK",
                [
                    ("Content-Type", "text/html; charset=utf-8"),
                    ("Content-Length", str(len(body))),
                    *sec_headers,
                ],
            )
            return [body] if method == "GET" else [b""]

        if path != "/":
            start_response(
                "404 Not Found",
                [("Content-Type", "text/plain; charset=utf-8"), *sec_headers],
            )
            return [b"Not Found"] if method == "GET" else [b""]

        query = parse_qs(environ.get("QUERY_STRING") or "")
        raw_tab = query.get("tab", ["slack_webhook"])[0]
        active_tab = raw_tab if raw_tab in _VALID_TABS else "slack_webhook"

        notice = flash_state["notice"]
        flash_state["notice"] = None

        body = render_playground(
            manager,
            csrf_token=csrf_token,
            title=title,
            active_tab=active_tab,
            notice=notice,
        ).encode("utf-8")
        start_response(
            "200 OK",
            [
                ("Content-Type", "text/html; charset=utf-8"),
                ("Content-Length", str(len(body))),
                *sec_headers,
            ],
        )
        return [body] if method == "GET" else [b""]

    return app
