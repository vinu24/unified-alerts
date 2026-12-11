"""Alert message data structures and fluent message builder."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from unified_alerts.enums import AlertLevel

if TYPE_CHECKING:
    from unified_alerts.manager import DeliveryResult


@dataclass(frozen=True)
class AlertField:
    """Key-value metadata attached to an alert."""

    label: str
    value: str
    short: bool = True


@dataclass(frozen=True)
class AlertAction:
    """Action button or link attached to an alert."""

    text: str
    url: str

    def __post_init__(self) -> None:
        cleaned_url = self.url.strip()
        parsed = urlsplit(cleaned_url)
        if (
            not cleaned_url
            or parsed.scheme not in ("https", "http")
            or not parsed.netloc
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned_url)
        ):
            raise ValueError("AlertAction url must be a valid http(s) URL")
        object.__setattr__(self, "url", cleaned_url)

    @property
    def label(self) -> str:
        return self.text


@dataclass
class AlertMessage:
    """Data representation of an alert with fluent builder capabilities."""

    title: str
    text: str = ""
    level: AlertLevel = AlertLevel.INFO
    fields: list[AlertField] = field(default_factory=list)
    actions: list[AlertAction] = field(default_factory=list)
    timestamp: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc))
    channels_list: list[str] = field(default_factory=list)
    target_drivers: list[str] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def channels(self) -> list[str]:
        return self.channels_list

    @property
    def target_channel(self) -> str | None:
        return self.channels_list[0] if self.channels_list else None

    @target_channel.setter
    def target_channel(self, value: str | None) -> None:
        if value:
            self.channels_list = [value]
        else:
            self.channels_list = []

    def field(self, label: str, value: Any, short: bool = True) -> AlertMessage:
        """Add a single key-value field to the alert."""
        self.fields.append(AlertField(
            label=str(label), value=str(value), short=short))
        return self

    def add_fields(self, fields: Mapping[str, Any] | list[tuple[str, Any]]) -> AlertMessage:
        """Add multiple key-value fields at once."""
        items = fields.items() if isinstance(fields, Mapping) else fields
        for k, v in items:
            self.field(k, v)
        return self

    def fields_dict(self, fields: Mapping[str, Any]) -> AlertMessage:
        """Add multiple key-value fields from a dictionary."""
        return self.add_fields(fields)

    def action(self, text: str, url: str) -> AlertMessage:
        """Add a clickable action button or URL link."""
        self.actions.append(AlertAction(text=str(text), url=str(url)))
        return self

    def channel(self, *channels: str) -> AlertMessage:
        """Target specific channel(s) or recipient(s) (overriding driver default)."""
        for c in channels:
            if c not in self.channels_list:
                self.channels_list.append(c)
        return self

    def meta(self, key: str, value: Any) -> AlertMessage:
        """Attach custom metadata to the alert message."""
        self.metadata[key] = value
        return self

    def to_driver(self, driver_name: str) -> AlertMessage:
        """Route this specific alert only to the given driver."""
        self.target_drivers = [driver_name]
        return self

    def to_drivers(self, *driver_names: str) -> AlertMessage:
        """Route this specific alert only to the specified drivers."""
        self.target_drivers = list(driver_names)
        return self

    def send(self, manager: Any = None) -> dict[str, bool]:
        """Dispatch the alert through the specified or default AlertManager."""
        if manager is None:
            from unified_alerts.manager import get_default_manager

            manager = get_default_manager()
        return manager.send(self, drivers=self.target_drivers)

    def send_detailed(self, manager: Any = None) -> dict[str, DeliveryResult]:
        """Dispatch the alert and return detailed per-driver delivery outcomes."""
        if manager is None:
            from unified_alerts.manager import get_default_manager

            manager = get_default_manager()
        return manager.send_detailed(self, drivers=self.target_drivers)

    async def asend(self, manager: Any = None) -> dict[str, bool]:
        """Dispatch the alert without blocking the active asyncio event loop."""
        if manager is None:
            from unified_alerts.manager import get_default_manager

            manager = get_default_manager()
        return await manager.asend(self, drivers=self.target_drivers)

    async def asend_detailed(self, manager: Any = None) -> dict[str, DeliveryResult]:
        """Dispatch the alert asynchronously and return per-driver outcomes."""
        if manager is None:
            from unified_alerts.manager import get_default_manager

            manager = get_default_manager()
        return await manager.asend_detailed(self, drivers=self.target_drivers)


class Alert:
    """Static factory for creating fluent AlertMessage instances."""

    @classmethod
    def info(cls, title: str, text: str = "") -> AlertMessage:
        """Create an INFO level alert."""
        return AlertMessage(title=title, text=text, level=AlertLevel.INFO)

    @classmethod
    def success(cls, title: str, text: str = "") -> AlertMessage:
        """Create a SUCCESS level alert."""
        return AlertMessage(title=title, text=text, level=AlertLevel.SUCCESS)

    @classmethod
    def warning(cls, title: str, text: str = "") -> AlertMessage:
        """Create a WARNING level alert."""
        return AlertMessage(title=title, text=text, level=AlertLevel.WARNING)

    @classmethod
    def error(cls, title: str, text: str = "") -> AlertMessage:
        """Create an ERROR level alert."""
        return AlertMessage(title=title, text=text, level=AlertLevel.ERROR)

    @classmethod
    def critical(cls, title: str, text: str = "") -> AlertMessage:
        """Create a CRITICAL level alert."""
        return AlertMessage(title=title, text=text, level=AlertLevel.CRITICAL)

    @classmethod
    def create(
        cls,
        title: str,
        text: str = "",
        level: AlertLevel = AlertLevel.INFO,
    ) -> AlertMessage:
        """Create a custom level alert."""
        return AlertMessage(title=title, text=text, level=level)
