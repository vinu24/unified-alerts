try:
    from django.apps import AppConfig
    from django.conf import settings
except ImportError:
    AppConfig = object  # type: ignore


class UnifiedAlertsConfig(AppConfig):
    name = "unified_alerts.contrib.django"
    label = "unified_alerts"
    verbose_name = "Unified Alerts"

    def ready(self):
        from unified_alerts.manager import AlertManager, set_default_manager

        if hasattr(settings, "UNIFIED_ALERTS"):
            strict = getattr(settings, "UNIFIED_ALERTS_STRICT", False)
            history_limit = getattr(settings, "UNIFIED_ALERTS_HISTORY_LIMIT", 100)
            manager = AlertManager(history_limit=history_limit).configure(
                settings.UNIFIED_ALERTS,
                strict=strict,
            )
            set_default_manager(manager)
