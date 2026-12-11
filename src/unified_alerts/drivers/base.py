"""Base alert driver interface."""

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from unified_alerts.drivers.http import HTTPTransport

if TYPE_CHECKING:
    from unified_alerts.message import AlertMessage


class BaseDriver(ABC):
    """Abstract interface that all alert notification drivers must implement."""

    name: str

    def __init__(self, **kwargs: Any) -> None:
        self.retry_attempts = int(kwargs.pop("retry_attempts", 2))
        self.retry_backoff = float(kwargs.pop("retry_backoff", 0.5))
        raw_total_timeout = kwargs.pop("total_timeout", None)
        self.total_timeout = float(raw_total_timeout) if raw_total_timeout is not None else None
        if self.retry_attempts < 0 or self.retry_backoff < 0:
            raise ValueError(
                "retry_attempts and retry_backoff must be non-negative")
        transport = kwargs.pop("transport", None)
        self.config = kwargs
        self.last_error: str | None = None
        if transport is not None:
            self.transport = transport
        else:
            self.transport = HTTPTransport(
                retry_attempts=self.retry_attempts,
                retry_backoff=self.retry_backoff,
                total_timeout=self.total_timeout,
            )

    def _http_post(
        self,
        url: str,
        payload: dict[str, Any] | str,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
    ) -> tuple[int, Any]:
        """Execute an HTTP POST request via configured transport."""
        return self.transport.post(url, payload, headers=headers, timeout=timeout)

    def _http_get(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
    ) -> tuple[int, Any]:
        """Execute an HTTP GET request via configured transport."""
        if not hasattr(self.transport, "get"):
            raise NotImplementedError(
                f"{type(self.transport).__name__} does not implement "
                "get(url, headers=None, timeout=None)"
            )
        return self.transport.get(url, headers=headers, timeout=timeout)

    @abstractmethod
    def send(self, message: "AlertMessage") -> bool:
        """Send an alert message.

        Returns:
            True if delivered successfully, False otherwise.
        """
        raise NotImplementedError

    @abstractmethod
    def test_connection(self) -> tuple[bool, str]:
        """Verify driver credentials and connectivity.

        Returns:
            A (success, diagnostic_message) tuple.
        """
        raise NotImplementedError
