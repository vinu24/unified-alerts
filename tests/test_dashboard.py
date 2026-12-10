import asyncio
import importlib.util
import unittest
from types import SimpleNamespace

from unified_alerts import Alert, AlertManager
from unified_alerts.contrib.fastapi import create_dashboard_router
from unified_alerts.dashboard import render_dashboard
from unified_alerts.drivers.memory import MemoryDriver

FASTAPI_AVAILABLE = importlib.util.find_spec("fastapi") is not None


async def _asgi_get(app):
    messages = []
    received_request = False
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"testserver")],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }

    async def receive():
        nonlocal received_request
        if not received_request:
            received_request = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    status = messages[0]["status"]
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for message in messages
        if message["type"] == "http.response.start"
        for key, value in message.get("headers", [])
    }
    body = b"".join(message.get("body", b"") for message in messages)
    return status, headers, body


class TestDashboard(unittest.TestCase):
    def test_dashboard_renders_escaped_recent_deliveries(self):
        manager = AlertManager().register("memory", MemoryDriver(), as_default=True)
        Alert.info("<deploy>").send(manager=manager)

        html = render_dashboard(manager)

        self.assertIn("&lt;deploy&gt;", html)
        self.assertIn("Recent deliveries", html)
        self.assertIn("Delivered", html)

    def test_dashboard_redacts_titles_and_errors(self):
        class BrokenDriver(MemoryDriver):
            def send(self, message):
                self.last_error = "HTTP 404: channel_not_found"
                return False

        manager = AlertManager().register("broken", BrokenDriver(), as_default=True)
        Alert.error("Secret title").send(manager=manager)

        unredacted = render_dashboard(manager)
        self.assertIn("Secret title", unredacted)
        self.assertIn("HTTP 404: channel_not_found", unredacted)

        redacted = render_dashboard(
            manager,
            redact_titles=True,
            redact_errors=True,
        )

        self.assertNotIn("Secret title", redacted)
        self.assertNotIn("channel_not_found", redacted)
        self.assertIn("[redacted]", redacted)

    def test_dashboard_configuration_options(self):
        manager = AlertManager().register("memory", MemoryDriver(), as_default=True)
        Alert.info("First").send(manager=manager)
        Alert.info("Second").send(manager=manager)

        html = render_dashboard(
            manager,
            title="<Ops Alerts>",
            limit=1,
            show_summary=False,
        )

        self.assertIn("&lt;Ops Alerts&gt;", html)
        self.assertNotIn("First", html)
        self.assertIn("Second", html)
        self.assertNotIn("Recent deliveries", html)

    @unittest.skipUnless(FASTAPI_AVAILABLE, "FastAPI optional dependency is not installed")
    def test_fastapi_router_requires_auth_by_default(self):
        with self.assertRaisesRegex(ValueError, "auth_dependency is required"):
            create_dashboard_router()

    @unittest.skipUnless(FASTAPI_AVAILABLE, "FastAPI optional dependency is not installed")
    def test_fastapi_router_accepts_auth_dependency_or_explicit_public_mode(self):
        from fastapi import FastAPI, HTTPException

        protected_app = FastAPI()

        def deny_access():
            raise HTTPException(status_code=401)

        protected_app.include_router(
            create_dashboard_router(auth_dependency=deny_access))
        status, _, _ = asyncio.run(_asgi_get(protected_app))
        self.assertEqual(status, 401)

        public_app = FastAPI()
        public_app.include_router(create_dashboard_router(require_auth=False))
        status, headers, body = asyncio.run(_asgi_get(public_app))
        self.assertEqual(status, 200)
        self.assertIn("content-security-policy", headers)
        self.assertIn("frame-ancestors 'none'",
                      headers["content-security-policy"])
        self.assertIn(b"Unified Alerts", body)


DJANGO_AVAILABLE = False
urlpatterns = []


def override_settings(**_kwargs):
    """No-op decorator used only when Django is not installed."""
    return lambda func: func


try:
    import django
    from django.conf import settings

    if not settings.configured:
        settings.configure(
            SECRET_KEY="unified-alerts-tests",
            LOGIN_URL="/login/",
            ROOT_URLCONF=__name__,
            ALLOWED_HOSTS=["testserver"],
            INSTALLED_APPS=["django.contrib.auth",
                            "django.contrib.contenttypes"],
            DATABASES={"default": {
                "ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
            MIDDLEWARE=[],
        )
    django.setup()

    from django.test import RequestFactory, override_settings

    from unified_alerts.contrib.django.views import dashboard as django_dashboard

    DJANGO_AVAILABLE = True
except ImportError:
    pass


@unittest.skipUnless(DJANGO_AVAILABLE, "Django optional dependency is not installed")
class TestDjangoDashboard(unittest.TestCase):
    @override_settings(UNIFIED_ALERTS_DASHBOARD_AUTH_REQUIRED=False)
    def test_public_dashboard_can_be_enabled(self):
        response = django_dashboard(RequestFactory().get("/"))

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Unified Alerts", response.content)
        self.assertIn("frame-ancestors 'none'",
                      response["Content-Security-Policy"])

    @override_settings(UNIFIED_ALERTS_DASHBOARD_AUTH_REQUIRED=True)
    def test_dashboard_requires_staff_auth_by_default(self):
        request = RequestFactory().get("/")
        request.user = SimpleNamespace(is_active=True, is_staff=False)

        response = django_dashboard(request)

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])

    @override_settings(UNIFIED_ALERTS={"drivers": {"mem": {"type": "memory"}}})
    def test_django_app_config_replaces_default_manager_cleanly(self):
        from unified_alerts.contrib.django.apps import UnifiedAlertsConfig
        from unified_alerts.manager import get_default_manager, set_default_manager

        stale = AlertManager().register("console", MemoryDriver(), as_default=True)
        set_default_manager(stale)

        config = UnifiedAlertsConfig("unified_alerts", django)
        config.ready()

        active = get_default_manager()
        self.assertIsNot(active, stale)
        self.assertIsNotNone(active.get_driver("mem"))
        self.assertEqual(Alert.info("Django Ready").send(), {"mem": True})

    def test_django_test_alerts_command_accepts_driver_and_channel(self):
        from io import StringIO

        from django.core.management import call_command

        from unified_alerts.contrib.django.management.commands.test_alerts import Command
        from unified_alerts.manager import set_default_manager

        mem = MemoryDriver()
        set_default_manager(AlertManager().register("slack", mem, as_default=True))
        out = StringIO()

        call_command(Command(stdout=out), driver="slack", channel="#ops", send=True)

        self.assertIn("[SENT] slack", out.getvalue())
        self.assertEqual(len(mem.outbox), 1)
        self.assertEqual(mem.outbox[0].target_channel, "#ops")


if __name__ == "__main__":
    unittest.main()
