from __future__ import annotations

import asyncio
import inspect
import logging
import os
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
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


@dataclass(frozen=True)
class ProviderSpec:
    """Declarative metadata for a built-in alert provider."""

    name: str
    module_path: str
    class_name: str
    aliases: tuple[str, ...] = ()
    url_key: str | None = None
    auth_kwarg: str | None = None
    target_key: str | None = None
    target_aliases: tuple[str, ...] = ()
    env_credential: str | None = None
    env_target: str | None = None
    env_target_default: str | None = None


PROVIDER_SPECS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        name="console",
        module_path="unified_alerts.drivers.console",
        class_name="ConsoleDriver",
    ),
    ProviderSpec(
        name="memory",
        module_path="unified_alerts.drivers.memory",
        class_name="MemoryDriver",
    ),
    ProviderSpec(
        name="slack_webhook",
        module_path="unified_alerts.drivers.slack_webhook",
        class_name="SlackWebhookDriver",
        aliases=("webhook",),
        url_key="webhook_url",
        env_credential="SLACK_WEBHOOK_URL",
    ),
    ProviderSpec(
        name="slack_bot",
        module_path="unified_alerts.drivers.slack_bot",
        class_name="SlackBotDriver",
        aliases=("bot", "slack"),
        auth_kwarg="bot_token",
        target_key="default_channel",
        env_credential="SLACK_BOT_TOKEN",
        env_target="SLACK_CHANNEL",
        env_target_default="#alerts",
    ),
    ProviderSpec(
        name="telegram",
        module_path="unified_alerts.drivers.telegram",
        class_name="TelegramDriver",
        auth_kwarg="bot_token",
        target_key="default_chat_id",
        target_aliases=("chat_id",),
        env_credential="TELEGRAM_BOT_TOKEN",
        env_target="TELEGRAM_CHAT_ID",
    ),
    ProviderSpec(
        name="discord_webhook",
        module_path="unified_alerts.drivers.discord_webhook",
        class_name="DiscordWebhookDriver",
        url_key="webhook_url",
        env_credential="DISCORD_WEBHOOK_URL",
    ),
    ProviderSpec(
        name="discord_bot",
        module_path="unified_alerts.drivers.discord_bot",
        class_name="DiscordBotDriver",
        aliases=("discord",),
        auth_kwarg="bot_token",
        target_key="default_channel_id",
        target_aliases=("channel_id", "channel"),
        env_credential="DISCORD_BOT_TOKEN",
        env_target="DISCORD_CHANNEL_ID",
    ),
    ProviderSpec(
        name="google_chat_webhook",
        module_path="unified_alerts.drivers.google_chat_webhook",
        class_name="GoogleChatWebhookDriver",
        url_key="webhook_url",
        env_credential="GOOGLE_CHAT_WEBHOOK_URL",
    ),
    ProviderSpec(
        name="google_chat_bot",
        module_path="unified_alerts.drivers.google_chat_bot",
        class_name="GoogleChatBotDriver",
        aliases=("google_chat",),
        auth_kwarg="bot_token",
        target_key="default_space_id",
        target_aliases=("space_id", "channel"),
        env_credential="GOOGLE_CHAT_BOT_TOKEN",
        env_target="GOOGLE_CHAT_SPACE_ID",
    ),
)

_SPEC_BY_NAME: dict[str, ProviderSpec] = {spec.name: spec for spec in PROVIDER_SPECS}
_DRIVER_ALIASES: dict[str, str] = {
    alias: spec.name
    for spec in PROVIDER_SPECS
    for alias in (spec.name, *spec.aliases)
}
_DRIVER_FACTORIES: dict[str, Callable[..., BaseDriver]] = {}


def _builtin_factory(name: str) -> Callable[..., BaseDriver]:
    spec = _SPEC_BY_NAME[name]
    module = import_module(spec.module_path)
    return getattr(module, spec.class_name)


def get_driver_factory(name: str) -> Callable[..., BaseDriver] | None:
    """Resolve a built-in or third-party driver factory by name."""
    normalized = _DRIVER_ALIASES.get(name.lower(), name.lower())
    if normalized in _DRIVER_FACTORIES:
        return _DRIVER_FACTORIES[normalized]

    if normalized in _SPEC_BY_NAME:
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


def _normalize_driver_config(normalized_name: str, config: dict[str, Any]) -> dict[str, Any]:
    driver_config = {key: value for key, value in config.items() if key != "type"}
    spec = _SPEC_BY_NAME.get(normalized_name)
    if spec is None:
        return driver_config

    if spec.url_key:
        driver_config.setdefault(spec.url_key, driver_config.pop("url", None))
    if spec.auth_kwarg:
        driver_config.setdefault(spec.auth_kwarg, driver_config.pop("token", None))
    if spec.target_key:
        target_val = driver_config.get(spec.target_key)
        for alias in spec.target_aliases:
            popped = driver_config.pop(alias, None)
            if target_val is None and popped is not None:
                target_val = popped
        if target_val is not None:
            driver_config[spec.target_key] = target_val

    return {key: value for key, value in driver_config.items() if value is not None}


def create_driver(name: str, config: dict[str, Any]) -> BaseDriver | None:
    """Create a driver using class constructor kwargs or a factory(config)."""
    factory = get_driver_factory(name)
    if factory is None:
        return None

    normalized_name = _DRIVER_ALIASES.get(name.lower(), name.lower())
    driver_config = _normalize_driver_config(normalized_name, config)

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
        self._lock = threading.RLock()
        self._drivers: dict[str, BaseDriver] = {}
        self._default_drivers: list[str] = []
        self._recent_deliveries: deque[DeliveryResult] = deque(maxlen=history_limit)

    def register(self, name: str, driver: BaseDriver, as_default: bool = False) -> AlertManager:
        with self._lock:
            self._drivers[name] = driver
            if as_default and name not in self._default_drivers:
                self._default_drivers.append(name)
        return self

    def set_defaults(self, *names: str, strict: bool = False) -> AlertManager:
        with self._lock:
            missing = [name for name in names if name not in self._drivers]
            if missing and strict:
                raise ConfigurationError(
                    "Unknown default alert driver(s): " + ", ".join(missing)
                )
            self._default_drivers = [name for name in names if name in self._drivers]
        return self

    def get_driver(self, name: str) -> BaseDriver | None:
        with self._lock:
            return self._drivers.get(name)

    @property
    def recent_deliveries(self) -> tuple[DeliveryResult, ...]:
        """Return the latest in-process delivery outcomes, oldest first."""
        with self._lock:
            return tuple(self._recent_deliveries)

    def clear_history(self) -> None:
        """Clear in-process delivery history."""
        with self._lock:
            self._recent_deliveries.clear()

    def _record_delivery(self, result: DeliveryResult) -> None:
        with self._lock:
            if self._recent_deliveries.maxlen:
                self._recent_deliveries.append(result)

    def configure(self, config: dict[str, Any], *, strict: bool = False) -> AlertManager:
        """Configure drivers from a settings dictionary."""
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

        with self._lock:
            if default_list:
                unknown_defaults = [
                    name for name in default_list if name not in self._drivers
                ]
                if unknown_defaults and strict:
                    raise ConfigurationError(
                        "Unknown default alert driver(s): " + ", ".join(unknown_defaults)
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
        if mode in ("console", "memory"):
            cfg = {"use_color": True} if mode == "console" else {}
            if driver := create_driver(mode, cfg):
                manager.register(mode, driver, as_default=True)
            return manager

        for spec in PROVIDER_SPECS:
            if not spec.env_credential:
                continue
            secret = os.getenv(spec.env_credential)
            if not secret:
                continue

            driver_cfg: dict[str, Any] = {}
            if spec.url_key:
                driver_cfg[spec.url_key] = secret
            elif spec.auth_kwarg:
                driver_cfg[spec.auth_kwarg] = secret

            if spec.env_target and spec.target_key:
                target_val = os.getenv(spec.env_target) or spec.env_target_default
                if not target_val:
                    continue
                driver_cfg[spec.target_key] = target_val

            if driver := create_driver(spec.name, driver_cfg):
                manager.register(spec.name, driver, as_default=True)

        # If nothing configured, default to console for safe local operation.
        if not manager._drivers:
            if driver := create_driver("console", {"use_color": True}):
                manager.register("console", driver, as_default=True)

        return manager

    @staticmethod
    def _execute_driver(
        name: str,
        driver: BaseDriver | None,
        message: AlertMessage,
    ) -> DeliveryResult:
        started_at = perf_counter()
        created_at = datetime.now(timezone.utc)
        if driver is None:
            logger.error("Alert driver '%s' not registered.", name)
            return DeliveryResult(
                driver=name,
                title=message.title,
                success=False,
                duration_ms=0.0,
                created_at=created_at,
                error=f"Driver '{name}' is not registered.",
            )

        try:
            success = driver.send(message)
            raw_error = None if success else (
                driver.last_error or "Driver reported delivery failure."
            )
            return DeliveryResult(
                driver=name,
                title=message.title,
                success=bool(success),
                duration_ms=(perf_counter() - started_at) * 1000,
                created_at=created_at,
                error=redact_secrets(raw_error) if raw_error else None,
            )
        except Exception as exc:
            logger.exception("Driver '%s' raised unexpected exception while sending", name)
            return DeliveryResult(
                driver=name,
                title=message.title,
                success=False,
                duration_ms=(perf_counter() - started_at) * 1000,
                created_at=created_at,
                error=redact_secrets(f"{type(exc).__name__}: {exc}"),
            )

    def send_ephemeral(
        self,
        name: str,
        driver: BaseDriver,
        message: AlertMessage,
    ) -> DeliveryResult:
        """Dispatch through a one-off driver and record history without registering it."""
        result = self._execute_driver(name, driver, message)
        self._record_delivery(result)
        return result

    def send(
        self,
        message: AlertMessage,
        drivers: list[str] | None = None,
        *,
        parallel: bool = True,
    ) -> dict[str, bool]:
        """Dispatch an alert, preserving the legacy per-driver boolean result."""
        return {
            name: result.success
            for name, result in self.send_detailed(
                message, drivers=drivers, parallel=parallel
            ).items()
        }

    def send_detailed(
        self,
        message: AlertMessage,
        drivers: list[str] | None = None,
        *,
        parallel: bool = True,
    ) -> dict[str, DeliveryResult]:
        """Dispatch an alert and return per-driver status, timing, and failure details."""
        with self._lock:
            target_names = list(drivers or self._default_drivers)
            driver_map = {name: self._drivers.get(name) for name in target_names}

        if not target_names:
            logger.warning(
                "No alert drivers configured or specified. Message not sent: %s", message.title)
            return {}

        if parallel and len(target_names) > 1:
            workers = min(len(target_names), 8)
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {
                    name: pool.submit(self._execute_driver, name, driver_map[name], message)
                    for name in target_names
                }
                results = {name: futures[name].result() for name in target_names}
        else:
            results = {
                name: self._execute_driver(name, driver_map[name], message)
                for name in target_names
            }

        with self._lock:
            if self._recent_deliveries.maxlen:
                for result in results.values():
                    self._recent_deliveries.append(result)

        return results

    async def asend(
        self,
        message: AlertMessage,
        drivers: list[str] | None = None,
        *,
        parallel: bool = True,
    ) -> dict[str, bool]:
        """Async wrapper around send() that runs off the event loop thread."""
        return await asyncio.to_thread(self.send, message, drivers=drivers, parallel=parallel)

    async def asend_detailed(
        self,
        message: AlertMessage,
        drivers: list[str] | None = None,
        *,
        parallel: bool = True,
    ) -> dict[str, DeliveryResult]:
        """Async wrapper around send_detailed() that runs off the event loop thread."""
        return await asyncio.to_thread(
            self.send_detailed, message, drivers=drivers, parallel=parallel
        )

    def test(self, driver_name: str | None = None) -> dict[str, tuple[bool, str]]:
        with self._lock:
            targets = [driver_name] if driver_name else list(self._drivers.keys())
            snapshot = {name: self._drivers.get(name) for name in targets}

        results = {}
        for name, driver in snapshot.items():
            if not driver:
                results[name] = (False, f"Driver '{name}' not found.")
                continue
            try:
                results[name] = driver.test_connection()
            except Exception as exc:  # noqa: BLE001
                results[name] = (False, redact_secrets(f"Exception during test: {exc}"))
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
