"""Dependency-free synchronous HTTP transport for alert drivers."""

from __future__ import annotations

import json
import logging
import math
import re
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger("unified_alerts.drivers.http")

MAX_RESPONSE_BYTES = 1_048_576  # 1 MiB cap for API responses

_TELEGRAM_BOT_URL_RE = re.compile(r"(https://api\.telegram\.org/bot)([^/\s]+)")
_SLACK_WEBHOOK_RE = re.compile(r"(https://hooks\.slack\.com/services/)([^\s\"']+)")
_DISCORD_WEBHOOK_RE = re.compile(
    r"(https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api(?:/v\d+)?/webhooks/\d+/)([^\s\"'?]+)"
)
_GOOGLE_CHAT_URL_RE = re.compile(r"https://chat\.googleapis\.com/[^\s\"']+")
_QUERY_SECRET_RE = re.compile(r"([?&](?:key|token)=)([^&\s\"']+)", re.IGNORECASE)
_SLACK_TOKEN_RE = re.compile(r"\b(xox[baprs])-[A-Za-z0-9-]+")
_AUTH_HEADER_RE = re.compile(r"\b(Bearer|Bot)\s+([^\s\"']+)", re.IGNORECASE)


def redact_secrets(text: str) -> str:
    """Mask webhook URLs, bot tokens, and authorization secrets in diagnostic messages."""
    masked = _TELEGRAM_BOT_URL_RE.sub(r"\1***REDACTED***", text)
    masked = _SLACK_WEBHOOK_RE.sub(r"\1***REDACTED***", masked)
    masked = _DISCORD_WEBHOOK_RE.sub(r"\1***REDACTED***", masked)
    masked = _GOOGLE_CHAT_URL_RE.sub(
        lambda m: _QUERY_SECRET_RE.sub(r"\1***REDACTED***", m.group(0)),
        masked,
    )
    masked = _SLACK_TOKEN_RE.sub(r"\1-***REDACTED***", masked)
    return _AUTH_HEADER_RE.sub(r"\1 ***REDACTED***", masked)


redact_url_secrets = redact_secrets


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def validate_http_url(url: str, *, require_https: bool = False) -> str:
    """Validate that a URL is well-formed http(s) without control characters."""
    cleaned = (url or "").strip()
    if not cleaned or _has_control_chars(cleaned):
        raise ValueError("URL must be a non-empty http(s) URL without control characters")
    parsed = urlsplit(cleaned)
    allowed = ("https",) if require_https else ("https", "http")
    if parsed.scheme not in allowed or not parsed.netloc:
        scheme_msg = "https" if require_https else "http and https"
        raise ValueError(f"Only {scheme_msg} URLs with a valid host are permitted")
    return cleaned


_validate_http_url = validate_http_url


def _validate_headers(headers: dict[str, str]) -> dict[str, str]:
    validated: dict[str, str] = {}
    for key, val in headers.items():
        if _has_control_chars(key) or _has_control_chars(val):
            raise ValueError("HTTP headers must not contain control characters")
        validated[key] = val
    return validated


class HTTPTransport:
    """Send HTTP requests with bounded retries and retry-after support."""

    def __init__(
        self,
        retry_attempts: int = 2,
        retry_backoff: float = 0.5,
        timeout: float = 10.0,
        total_timeout: float | None = None,
    ) -> None:
        if retry_attempts < 0:
            raise ValueError("retry_attempts must be non-negative")
        if retry_backoff < 0:
            raise ValueError("retry_backoff must be non-negative")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be a positive finite number")
        if total_timeout is not None and (not math.isfinite(total_timeout) or total_timeout <= 0):
            raise ValueError("total_timeout must be a positive finite number")
        self.retry_attempts = retry_attempts
        self.retry_backoff = retry_backoff
        self.timeout = timeout
        self.total_timeout = total_timeout

    def get(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, Any]:
        """Execute an HTTP GET request with configured retry semantics."""
        return self._request("GET", url, payload=None, headers=headers, timeout=timeout)

    def post(
        self,
        url: str,
        payload: dict[str, Any] | str,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, Any]:
        """Execute a JSON HTTP POST request with configured retry semantics."""
        return self._request("POST", url, payload=payload, headers=headers, timeout=timeout)

    def _request(
        self,
        method: str,
        url: str,
        *,
        payload: dict[str, Any] | str | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, Any]:
        safe_url = _validate_http_url(url)
        request_timeout = self.timeout if timeout is None else timeout
        if not math.isfinite(request_timeout) or request_timeout <= 0:
            raise ValueError("timeout must be a positive finite number")

        hdrs: dict[str, str] = {}
        data: bytes | None = None
        if payload is not None:
            hdrs["Content-Type"] = "application/json; charset=utf-8"
            data = (
                payload.encode("utf-8")
                if isinstance(payload, str)
                else json.dumps(payload).encode("utf-8")
            )
        if headers:
            hdrs.update(_validate_headers(headers))

        # Scheme validated via validate_http_url above (http/https only).
        request = urllib.request.Request(  # noqa: S310
            safe_url, data=data, headers=hdrs, method=method
        )
        deadline = (
            time.monotonic() + self.total_timeout
            if self.total_timeout is not None
            else None
        )

        def _sleep_for_retry(attempt: int, retry_after: str | None = None) -> bool:
            delay = self._retry_delay(attempt, retry_after)
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or delay >= remaining:
                    return False
            time.sleep(delay)
            return True

        for attempt in range(self.retry_attempts + 1):
            attempt_timeout = request_timeout
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return 0, f"HTTP {method} request exceeded total_timeout"
                attempt_timeout = min(request_timeout, remaining)

            try:
                # Scheme validated via validate_http_url above (http/https only).
                with urllib.request.urlopen(request, timeout=attempt_timeout) as response:  # noqa: S310
                    status = response.status
                    content = response.read(MAX_RESPONSE_BYTES).decode("utf-8", errors="replace")
                    parsed = self._parse_response(content)
                    if self._is_retryable(status) and attempt < self.retry_attempts:
                        if _sleep_for_retry(attempt):
                            continue
                        return status, parsed
                    return status, parsed
            except urllib.error.HTTPError as exc:
                try:
                    content = (
                        exc.read(MAX_RESPONSE_BYTES).decode("utf-8", errors="replace")
                        if exc.fp
                        else ""
                    )
                    parsed = self._parse_response(content) if content else exc.reason
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    code = exc.code
                finally:
                    exc.close()

                if self._is_retryable(code) and attempt < self.retry_attempts:
                    if _sleep_for_retry(attempt, retry_after):
                        continue
                if isinstance(parsed, str):
                    parsed = redact_secrets(parsed)
                return code, parsed
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt < self.retry_attempts and _sleep_for_retry(attempt):
                    continue
                safe_error = redact_secrets(str(exc))
                logger.error("HTTP %s request failed: %s", method, safe_error)
                return 0, safe_error
            except Exception as exc:  # noqa: BLE001
                safe_error = redact_secrets(str(exc))
                logger.error("HTTP %s request failed: %s", method, safe_error)
                return 0, safe_error

        return 0, f"HTTP {method} request exhausted retries"

    @staticmethod
    def _parse_response(content: str) -> Any:
        try:
            return json.loads(content)
        except (json.JSONDecodeError, TypeError):
            return content

    @staticmethod
    def _is_retryable(status: int) -> bool:
        return status == 429 or 500 <= status <= 599

    def _retry_delay(self, attempt: int, retry_after: str | None = None) -> float:
        if retry_after:
            try:
                return min(30.0, max(0.0, float(retry_after)))
            except ValueError:
                pass
        return min(30.0, self.retry_backoff * (2**attempt))
