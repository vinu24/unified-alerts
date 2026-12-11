from __future__ import annotations

import inspect
import logging
import os
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import import_module
from importlib.metadata import entry_points
from time import perf_counter
from typing import Any

from unified_alerts.drivers.base import BaseDriver
from unified_alerts.drivers.http import redact_secrets
from unified_alerts.exceptions import ConfigurationError
from unified_alerts.message import AlertMessage

logger = logging.getLogger("unified_alerts")


_BUILTIN_DRIVERS = {
    "console": ("unified_alerts.drivers.console", "ConsoleDriver"),
    "discord_bot": ("unified_alerts.drivers.discord_bot", "DiscordBotDriver"),
    "discord_webhook": ("unified_alerts.drivers.discord_webhook", "DiscordWebhookDriver"),
    "memory": ("unified_alerts.drivers.memory", "MemoryDriver"),
    "slack_bot": ("unified_alerts.drivers.slack_bot", "SlackBotDriver"),
    "slack_webhook": ("unified_alerts.drivers.slack_webhook", "SlackWebhookDriver"),
    "telegram": ("unified_alerts.drivers.telegram", "TelegramDriver"),
}

_DRIVER_ALIASES = {
    "bot": "slack_bot",
    "discord": "discord_bot",
    "discord_bot": "discord_bot",
    "discord_webhook": "discord_webhook",
    "slack": "slack_bot",
    "slack_bot": "slack_bot",
    "webhook": "slack_webhook",
    "slack_webhook": "slack_webhook",
}

_DRIVER_FACTORIES: dict[str, Callable[..., BaseDriver]] = {}


def _builtin_factory(name: str) -> Callable[..., BaseDriver]:
    module_name, class_name = _BUILTIN_DRIVERS[name]
    module = import_module(module_name)
    return getattr(module, class_name)


def get_driver_factory(name: str) -> Callable[..., BaseDriver] | None:
    """Resolve a built-in or third-party driver factory by name."""
    normalized = _DRIVER_ALIASES.get(name.lower(), name.lower())
    if normalized in _DRIVER_FACTORIES:
        return _DRIVER_FACTORIES[normalized]

    if normalized in _BUILTIN_DRIVERS:
        factory = _builtin_factory(normalized)
        _DRIVER_FACTORIES[normalized] = factory
        return factory

    discovered = entry_points()
    eps = discovered.select(group="unified_alerts.drivers") if hasattr(
        discovered, "select") else []
    if not eps:
        eps = [ep for ep in discovered if getattr(
            ep, "group", None) == "unified_alerts.drivers"]

    for ep in eps:
        if ep.name.lower() != normalized:
            continue
        factory = ep.load()
        _DRIVER_FACTORIES[normalized] = factory
        return factory

    return None


def register_driver_factory(name: str, factory: Callable[..., BaseDriver]) -> None:
    """Register a third-party driver factory at runtime."""
    _DRIVER_FACTORIES[name.lower()] = factory


def create_driver(name: str, config: dict[str, Any]) -> BaseDriver | None:
    """Create a driver using class constructor kwargs or a factory(config)."""
    factory = get_driver_factory(name)
    if factory is None:
        return None

    normalized_name = _DRIVER_ALIASES.get(name.lower(), name.lower())
    driver_config = {key: value for key,
                     value in config.items() if key != "type"}
    if normalized_name in ("slack_webhook", "discord_webhook"):
        driver_config.setdefault("webhook_url", driver_config.pop("url", None))
        driver_config = {key: value for key,
                         value in driver_config.items() if value is not None}
    elif normalized_name == "slack_bot":
        driver_config.setdefault("bot_token", driver_config.pop("token", None))
        driver_config = {key: value for key,
                         value in driver_config.items() if value is not None}
    elif normalized_name == "discord_bot":
        driver_config.setdefault("bot_token", driver_config.pop("token", None))
        channel_val = driver_config.pop("channel_id", None)
        if channel_val is None:
            channel_val = driver_config.pop("channel", None)
        driver_config.setdefault("default_channel_id", channel_val)
        driver_config = {key: value for key,
                         value in driver_config.items() if value is not None}
    elif normalized_name == "telegram":
        driver_config.setdefault("bot_token", driver_config.pop("token", None))
        driver_config.setdefault(
            "default_chat_id", driver_config.pop("chat_id", None))
        driver_config = {key: value for key,
                         value in driver_config.items() if value is not None}

    if inspect.isclass(factory):
        return factory(**driver_config)
    return factory(driver_config)


@dataclass(frozen=True)
class DeliveryResult:
    """Outcome and timing for delivery of one alert through one driver."""

    driver: str
    title: str
    success: bool
    duration_ms: float
    created_at: datetime
    error: str | None = None


class AlertManager:
    """Orchestrates configuration and message dispatching to one or more alert drivers."""

    def __init__(self, history_limit: int = 100):
        if history_limit < 0:
            raise ValueError("history_limit must be non-negative")
        self._drivers: dict[str, BaseDriver] = {}
        self._default_drivers: list[str] = []
        self._recent_deliveries: deque[DeliveryResult] = deque(
            maxlen=history_limit)

    def register(self, name: str, driver: BaseDriver, as_default: bool = False) -> AlertManager:
        self._drivers[name] = driver
        if as_default and name not in self._default_drivers:
            self._default_drivers.append(name)
        return self

    def set_defaults(self, *names: str, strict: bool = False) -> AlertManager:
        missing = [name for name in names if name not in self._drivers]
        if missing and strict:
            raise ConfigurationError(
                "Unknown default alert driver(s): " + ", ".join(missing)
            )
        self._default_drivers = [
            name for name in names if name in self._drivers]
        return self

    def get_driver(self, name: str) -> BaseDriver | None:
        return self._drivers.get(name)

    @property
    def recent_deliveries(self) -> tuple[DeliveryResult, ...]:
        """Return the latest in-process delivery outcomes, oldest first."""
        return tuple(self._recent_deliveries)

    def clear_history(self) -> None:
        """Clear in-process delivery history."""
        self._recent_deliveries.clear()

    def configure(self, config: dict[str, Any], *, strict: bool = False) -> AlertManager:
        """
        Configure drivers from a dictionary structure:
        {
            "default": ["slack", "telegram"],
            "drivers": {
                "slack": {
                    "type": "bot",  # or "webhook"
                    "token": "xoxb-...",
                    "channel": "#alerts",
                },
                "telegram": {
                    "token": "123:ABC...",
                    "chat_id": "-100123...",
                },
            }
        }
        """
        drivers_cfg = config.get("drivers", {})
        for name, cfg in drivers_cfg.items():
            driver_type = cfg.get("type", name).lower()
            try:
                driver = create_driver(driver_type, cfg)
            except (TypeError, ValueError) as exc:
                message = f"Invalid configuration for alert driver '{name}': {exc}"
                if strict:
                    raise ConfigurationError(message) from exc
                logger.warning("%s", message)
                continue

            if driver is None:
                message = f"Unknown alert driver type '{driver_type}' for '{name}'"
                if strict:
                    raise ConfigurationError(message)
                logger.warning("%s", message)
                continue

            self.register(name, driver)

        default_list = config.get("default", [])
        if isinstance(default_list, str):
            default_list = [default_list]

        if default_list:
            unknown_defaults = [
                name for name in default_list if name not in self._drivers]
            if unknown_defaults and strict:
                raise ConfigurationError(
                    "Unknown default alert driver(s): " +
                    ", ".join(unknown_defaults)
                )
            self.set_defaults(*default_list)
        elif self._drivers and not self._default_drivers:
            self._default_drivers = list(self._drivers.keys())

        return self

    @classmethod
    def from_env(cls) -> AlertManager:
        """Load configuration automatically from standard environment variables."""
        manager = cls()

        mode = os.getenv("ALERTS_BACKEND", "").lower()
        if mode:
            config = {"use_color": True}
            if mode == "console":
                driver = create_driver("console", config)
                if driver:
                    manager.register("console", driver, as_default=True)
                return manager
            if mode == "memory":
                driver = create_driver("memory", {})
                if driver:
                    manager.register("memory", driver, as_default=True)
                return manager

        if webhook_url := os.getenv("SLACK_WEBHOOK_URL"):
            driver = create_driver(
                "slack_webhook", {"webhook_url": webhook_url})
            if driver:
                manager.register("slack_webhook", driver, as_default=True)

        slack_token = os.getenv("SLACK_BOT_TOKEN")
        slack_channel = os.getenv("SLACK_CHANNEL", "#alerts")
        if slack_token:
            driver = create_driver("slack_bot", {
                "token": slack_token,
                "default_channel": slack_channel,
            })
            if driver:
                manager.register("slack_bot", driver, as_default=True)

        tg_token = os.getenv("TELEGRAM_BOT_TOKEN")
        tg_chat_id = os.getenv("TELEGRAM_CHAT_ID")
        if tg_token and tg_chat_id:
            driver = create_driver("telegram", {
                "bot_token": tg_token,
                "default_chat_id": tg_chat_id,
            })
            if driver:
                manager.register("telegram", driver, as_default=True)

        if discord_webhook := os.getenv("DISCORD_WEBHOOK_URL"):
            driver = create_driver(
                "discord_webhook", {"webhook_url": discord_webhook})
            if driver:
                manager.register("discord_webhook", driver, as_default=True)

        discord_token = os.getenv("DISCORD_BOT_TOKEN")
        discord_channel_id = os.getenv("DISCORD_CHANNEL_ID")
        if discord_token and discord_channel_id:
            driver = create_driver("discord_bot", {
                "bot_token": discord_token,
                "default_channel_id": discord_channel_id,
            })
            if driver:
                manager.register("discord_bot", driver, as_default=True)

        # If nothing configured, default to console for safe local operation
        if not manager._drivers:
            driver = create_driver("console", {"use_color": True})
            if driver:
                manager.register("console", driver, as_default=True)

        return manager

    def send(self, message: AlertMessage, drivers: list[str] | None = None) -> dict[str, bool]:
        """Dispatch an alert, preserving the legacy per-driver boolean result."""
        return {
            name: result.success
            for name, result in self.send_detailed(message, drivers=drivers).items()
        }

    def send_detailed(
        self, message: AlertMessage, drivers: list[str] | None = None
    ) -> dict[str, DeliveryResult]:
        """Dispatch an alert and return per-driver status, timing, and failure details."""
        target_names = drivers or self._default_drivers
        if not target_names:
            logger.warning(
                "No alert drivers configured or specified. Message not sent: %s", message.title)
            return {}

        results: dict[str, DeliveryResult] = {}
        for name in target_names:
            started_at = perf_counter()
            created_at = datetime.now(timezone.utc)
            driver = self._drivers.get(name)
            if not driver:
                logger.error("Alert driver '%s' not registered.", name)
                result = DeliveryResult(
                    driver=name,
                    title=message.title,
                    success=False,
                    duration_ms=0.0,
                    created_at=created_at,
                    error=f"Driver '{name}' is not registered.",
                )
                results[name] = result
                if self._recent_deliveries.maxlen:
                    self._recent_deliveries.append(result)
                continue

            try:
                success = driver.send(message)
                raw_error = None if success else (
                    driver.last_error or "Driver reported delivery failure."
                )
                result = DeliveryResult(
                    driver=name,
                    title=message.title,
                    success=bool(success),
                    duration_ms=(perf_counter() - started_at) * 1000,
                    created_at=created_at,
                    error=redact_secrets(raw_error) if raw_error else None,
                )
            except Exception as exc:
                logger.exception(
                    "Driver '%s' raised unexpected exception while sending", name)
                result = DeliveryResult(
                    driver=name,
                    title=message.title,
                    success=False,
                    duration_ms=(perf_counter() - started_at) * 1000,
                    created_at=created_at,
                    error=redact_secrets(f"{type(exc).__name__}: {exc}"),
                )
            results[name] = result
            if self._recent_deliveries.maxlen:
                self._recent_deliveries.append(result)

        return results

    def test(self, driver_name: str | None = None) -> dict[str, tuple[bool, str]]:
        targets = [driver_name] if driver_name else list(self._drivers.keys())
        results = {}
        for name in targets:
            driver = self._drivers.get(name)
            if not driver:
                results[name] = (False, f"Driver '{name}' not found.")
                continue
            try:
                results[name] = driver.test_connection()
            except Exception as exc:  # noqa: BLE001
                results[name] = (False, f"Exception during test: {exc}")
        return results


_default_manager: AlertManager | None = None


def get_default_manager() -> AlertManager:
    global _default_manager
    if _default_manager is None:
        _default_manager = AlertManager.from_env()
    return _default_manager


def set_default_manager(manager: AlertManager) -> None:
    global _default_manager
    _default_manager = manager
