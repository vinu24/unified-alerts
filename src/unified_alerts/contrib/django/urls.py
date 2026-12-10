"""URL patterns for the optional Unified Alerts dashboard."""

try:
    from django.urls import path
except ImportError as exc:
    raise ImportError(
        "Django dashboard support requires unified-alerts[django].") from exc

from unified_alerts.contrib.django.views import dashboard

app_name = "unified_alerts"

urlpatterns = [path("", dashboard, name="dashboard")]
