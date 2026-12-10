"""Django view for the optional Unified Alerts dashboard."""

from __future__ import annotations

from unified_alerts.dashboard import DASHBOARD_SECURITY_HEADERS, render_dashboard
from unified_alerts.manager import get_default_manager


def dashboard(request):
    try:
        from django.conf import settings
        from django.contrib.admin.views.decorators import staff_member_required
        from django.http import HttpResponse
    except ImportError as exc:
        raise ImportError(
            "Django dashboard support requires unified-alerts[django].") from exc

    def render(_request):
        response = HttpResponse(
            render_dashboard(
                get_default_manager(),
                title=getattr(
                    settings, "UNIFIED_ALERTS_DASHBOARD_TITLE", "Unified Alerts"),
                limit=getattr(
                    settings, "UNIFIED_ALERTS_DASHBOARD_LIMIT", None),
                show_summary=getattr(
                    settings, "UNIFIED_ALERTS_DASHBOARD_SHOW_SUMMARY", True),
                redact_titles=getattr(
                    settings, "UNIFIED_ALERTS_DASHBOARD_REDACT_TITLES", False),
                redact_errors=getattr(
                    settings, "UNIFIED_ALERTS_DASHBOARD_REDACT_ERRORS", False),
            ),
            content_type="text/html; charset=utf-8",
        )
        for header, value in DASHBOARD_SECURITY_HEADERS.items():
            response[header] = value
        return response

    if getattr(settings, "UNIFIED_ALERTS_DASHBOARD_AUTH_REQUIRED", True):
        return staff_member_required(render, login_url=settings.LOGIN_URL)(request)
    return render(request)
