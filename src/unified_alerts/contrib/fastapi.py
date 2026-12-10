"""FastAPI adapter for the optional Unified Alerts dashboard."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from unified_alerts.dashboard import DASHBOARD_SECURITY_HEADERS, render_dashboard
from unified_alerts.manager import AlertManager, get_default_manager


def create_dashboard_router(
    manager: AlertManager | None = None,
    *,
    auth_dependency: Callable[..., Any] | None = None,
    require_auth: bool = True,
    title: str = "Unified Alerts",
    limit: int | None = None,
    show_summary: bool = True,
    redact_titles: bool = False,
    redact_errors: bool = False,
):
    """Create a FastAPI router for the dashboard.

    When authentication is enabled, provide a FastAPI dependency that enforces
    the host application's authorization policy. Public access must be enabled
    explicitly with ``require_auth=False``.
    """
    try:
        from fastapi import APIRouter, Depends
        from fastapi.responses import HTMLResponse
    except ImportError as exc:
        raise ImportError(
            "FastAPI dashboard support requires the optional 'fastapi' dependency. "
            "Install unified-alerts[fastapi]."
        ) from exc

    if require_auth and auth_dependency is None:
        raise ValueError("auth_dependency is required when require_auth=True")

    dependencies = [Depends(auth_dependency)] if require_auth else []
    router = APIRouter(dependencies=dependencies)

    @router.get("/", response_class=HTMLResponse)
    async def dashboard() -> HTMLResponse:
        active_manager = manager or get_default_manager()
        content = render_dashboard(
            active_manager,
            title=title,
            limit=limit,
            show_summary=show_summary,
            redact_titles=redact_titles,
            redact_errors=redact_errors,
        )
        return HTMLResponse(
            content,
            headers=dict(DASHBOARD_SECURITY_HEADERS),
        )

    return router
