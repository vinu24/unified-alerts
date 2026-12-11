"""Framework-neutral dashboard rendering for recent alert deliveries."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from html import escape
from importlib.resources import files
from string import Template

from unified_alerts.manager import AlertManager, DeliveryResult, get_default_manager

DASHBOARD_SECURITY_HEADERS: dict[str, str] = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; "
        "img-src 'none'; script-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


@dataclass(frozen=True)
class DashboardDelivery:
    """Escaped, presentation-ready view of one delivery result."""

    time: str
    title: str
    driver: str
    status: str
    status_class: str
    duration_ms: str
    error: str


@dataclass(frozen=True)
class DashboardView:
    """Presentation data for the dashboard page."""

    deliveries: tuple[DashboardDelivery, ...]
    delivered: int
    failed: int


def _redact(value: str, replacement: str = "[redacted]") -> str:
    return replacement if value else ""


def _format_error(error: str | None, *, redact_errors: bool) -> str:
    if not error:
        return ""
    if redact_errors:
        return _redact(error)
    return error


def build_dashboard_view(
    deliveries: tuple[DeliveryResult, ...],
    *,
    redact_titles: bool = False,
    redact_errors: bool = False,
    limit: int | None = None,
) -> DashboardView:
    """Convert delivery records into escaped dashboard view data."""
    if limit is not None:
        if limit < 0:
            raise ValueError("limit must be non-negative")
        deliveries = deliveries[-limit:] if limit > 0 else ()

    rows = tuple(
        DashboardDelivery(
            time=escape(delivery.created_at.astimezone().strftime(
                "%Y-%m-%d %H:%M:%S %Z")),
            title=escape(_redact(delivery.title)
                         if redact_titles else delivery.title),
            driver=escape(delivery.driver),
            status="Delivered" if delivery.success else "Failed",
            status_class="success" if delivery.success else "failure",
            duration_ms=f"{delivery.duration_ms:.1f} ms",
            error=escape(_format_error(delivery.error, redact_errors=redact_errors)),
        )
        for delivery in reversed(deliveries)
    )
    delivered = sum(delivery.success for delivery in deliveries)
    return DashboardView(rows, delivered, len(deliveries) - delivered)


def _render_row(delivery: DashboardDelivery) -> str:
    return (
        "<tr>"
        f"<td>{delivery.time}</td>"
        f"<td>{delivery.title}</td>"
        f"<td>{delivery.driver}</td>"
        f'<td><span class="status {delivery.status_class}">{delivery.status}</span></td>'
        f"<td>{delivery.duration_ms}</td>"
        f"<td>{delivery.error}</td>"
        "</tr>"
    )


def render_delivery_rows(view: DashboardView) -> str:
    """Render HTML table rows for a DashboardView, or a clean empty-state row."""
    table_rows = "".join(_render_row(delivery) for delivery in view.deliveries)
    if not table_rows:
        return (
            '<tr><td class="empty" colspan="6">'
            "No alert deliveries recorded in this process yet."
            "</td></tr>"
        )
    return table_rows


def render_summary(view: DashboardView) -> str:
    """Render the recent delivery summary strip."""
    return (
        '<section class="summary" aria-label="Recent delivery totals">'
        f"<p><strong>{len(view.deliveries)}</strong>Recent deliveries</p>"
        f"<p><strong>{view.delivered}</strong>Delivered</p>"
        f"<p><strong>{view.failed}</strong>Failed</p>"
        "</section>"
    )


@lru_cache(maxsize=1)
def _load_dashboard_assets() -> tuple[Template, str]:
    package = files("unified_alerts")
    template = Template(package.joinpath("dashboard.html").read_text(encoding="utf-8"))
    styles = package.joinpath("dashboard.css").read_text(encoding="utf-8")
    return template, styles


def render_dashboard(
    manager: AlertManager | None = None,
    *,
    title: str = "Unified Alerts",
    limit: int | None = None,
    show_summary: bool = True,
    redact_titles: bool = False,
    redact_errors: bool = False,
) -> str:
    """Render recent delivery outcomes without exposing message fields or credentials."""
    active_manager = manager or get_default_manager()
    view = build_dashboard_view(
        active_manager.recent_deliveries,
        redact_titles=redact_titles,
        redact_errors=redact_errors,
        limit=limit,
    )
    table_rows = render_delivery_rows(view)
    template, styles = _load_dashboard_assets()
    return template.substitute(
        page_title=escape(title),
        styles=styles,
        summary=render_summary(view) if show_summary else "",
        rows=table_rows,
    )
