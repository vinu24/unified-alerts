# unified-alerts 🚀

[![CI](https://github.com/vinu24/unified-alerts/actions/workflows/ci.yml/badge.svg)](https://github.com/vinu24/unified-alerts/actions)
[![Python Version](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue)](https://pypi.org/project/unified-alerts/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A lightweight, zero-dependency Python notification library providing a unified, fluent API for sending structured alerts to **Slack** (Incoming Webhooks and Bot API), **Telegram** (Bot API), **Discord** (Incoming Webhooks and Bot REST API), and **Google Chat** (Space Webhooks and REST API).

Designed to integrate seamlessly into **Django**, **FastAPI**, **Flask**, or any standalone Python service or background worker.

---

## ✨ Features

- **Zero External Dependencies**: Built entirely with Python's standard library (`urllib.request`). No heavy requests/httpx dependencies required.
- **Unified Fluent API**: Construct rich messages with `.field()`, `.action()`, and `.channel()` regardless of destination.
- **Multiple Supported Backends**:
  - **Slack Incoming Webhook**: Simple channel-locked webhooks with structured Block Kit layouts.
  - **Slack Bot Token (`xoxb-`)**: Dynamic multi-channel routing with custom bot authentication (`chat.postMessage`).
  - **Telegram Bot API**: HTML message formatting with inline action URL buttons.
  - **Discord Incoming Webhook**: Rich color-coded embeds with metadata fields and Markdown action links.
  - **Discord Bot API**: Rich embeds + clickable Link Button components (`style: 5`) targeting any numeric channel snowflake ID.
  - **Google Chat Incoming Webhook & REST API**: Rich **Cards v2** payloads with `decoratedText` fields and `openLink` buttons.
  - **Async & Parallel Delivery**: Concurrent fan-out across drivers plus `await Alert.info(...).asend()` for asyncio/FastAPI routes.
  - **Console Driver**: Colorized local terminal output for debugging.
  - **Memory Driver**: In-memory message outbox for fast, isolated unit testing.
- **Multi-Driver Dispatch**: Broadcast alerts to Slack and Telegram simultaneously.
- **Fail-Safe Dispatch**: Delivery errors are reported without crashing host applications.
- **Delivery Diagnostics**: Inspect per-driver success, failure details, and elapsed time.
- **Configurable Dashboard**: View recent delivery outcomes in Django or FastAPI, with host-controlled authentication.
- **First-Class Django Integration**: Ready-to-use Django app with settings auto-loading and `manage.py test_alerts` CLI command.

---

## 📦 Installation

```bash
pip install unified-alerts
```

---

## 🚀 Quickstart

### 1. Fluent Alert Construction

```python
from unified_alerts import Alert

# Broadcast an informational alert
Alert.info("Deployment Succeeded", "Version 2.4.0 successfully deployed.") \
    .field("Service", "payment-gateway") \
    .field("Environment", "production") \
    .action("View Metrics", "https://grafana.example.com/d/payments") \
    .send()
```

### 2. Available Alert Levels

Each alert level includes corresponding emojis and native Slack attachment border colors:

```python
Alert.info("Sync Completed")       # ℹ️ Blue
Alert.success("Order Processed")   # ✅ Green
Alert.warning("High Memory Usage") # ⚠️ Yellow
Alert.error("Payment Failed")      # 🚨 Red
Alert.critical("Database Down")    # 🛑 Dark Red
```

---

## ▶️ Try It Before Integration

Install the package without framework extras:

```bash
pip install unified-alerts
```

Preview an alert in the terminal:

```bash
python -m unified_alerts console --title "Smoke Check" --field Env=local
# or, after installation:
unified-alerts console
```

Open the interactive local test playground in your browser (tabs for Slack Webhook, Slack Bot + Channel, and Telegram—credentials stay in memory per request and session results clear on reset or stop):

```bash
unified-alerts dashboard
# Open http://127.0.0.1:8000 (pass --open to launch your browser automatically)
```

Check which configured providers are available:

```bash
unified-alerts doctor
unified-alerts doctor --driver slack_webhook
```

Send a real provider alert (secrets come from environment variables, `--prompt`, or `--secret-stdin`—never process arguments):

```bash
# Slack bot API
export SLACK_BOT_TOKEN="xoxb-..."
unified-alerts send \
  --provider slack_bot \
  --channel "C09QZ689K5X" \
  --title "Deployment OK" \
  --text "Version 1.0.0 deployed" \
  --field Service=billing \
  --level success

# Slack incoming webhook (interactive masked prompt)
unified-alerts send \
  --provider slack_webhook \
  --prompt \
  --title "Deployment OK" \
  --text "Version 1.0.0 deployed"

# Telegram bot API
export TELEGRAM_BOT_TOKEN="123456789:ABC-DEF..."
unified-alerts send \
  --provider telegram \
  --chat-id "-1001234567890" \
  --title "Deployment OK" \
  --text "Version 1.0.0 deployed"

# Discord incoming webhook (interactive masked prompt)
unified-alerts send \
  --provider discord_webhook \
  --prompt \
  --title "Deployment OK" \
  --text "Version 1.0.0 deployed"

# Discord bot API
export DISCORD_BOT_TOKEN="MTIz..."
unified-alerts send \
  --provider discord_bot \
  --channel-id "123456789012345678" \
  --title "Deployment OK" \
  --text "Version 1.0.0 deployed"

# Google Chat incoming webhook (interactive masked prompt)
unified-alerts send \
  --provider google_chat_webhook \
  --prompt \
  --title "Deployment OK" \
  --text "Version 1.0.0 deployed"

# Google Chat REST API
export GOOGLE_CHAT_BOT_TOKEN="ya29...."
unified-alerts send \
  --provider google_chat_bot \
  --space-id "AAAA123" \
  --title "Deployment OK" \
  --text "Version 1.0.0 deployed"
```

`send` never falls back to console, and `doctor` performs non-destructive credential checks (it does not spam webhook channels). Missing provider credentials or targets return a non-zero exit code.

Optional framework extras do not need to be installed for standalone use:

```bash
pip install "unified-alerts[django]"
pip install "unified-alerts[fastapi]"
```

---

## ⚙️ Configuration

### Option A: Environment Variables (Recommended)

`unified-alerts` automatically detects standard environment variables:

```bash
# Slack Incoming Webhook
export SLACK_WEBHOOK_URL="https://hooks.slack.com/services/T00/B00/X00"

# OR Slack Bot API (Token + Default Channel)
export SLACK_BOT_TOKEN="xoxb-1234567890-..."
export SLACK_CHANNEL="#alerts"

# Telegram Bot API (Token + Chat ID)
export TELEGRAM_BOT_TOKEN="123456789:ABC-DEF..."
export TELEGRAM_CHAT_ID="-1001234567890"

# Discord Incoming Webhook
export DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/123456789/..."

# OR Discord Bot API (Token + Channel Snowflake ID)
export DISCORD_BOT_TOKEN="MTIz..."
export DISCORD_CHANNEL_ID="123456789012345678"

# Google Chat Incoming Webhook
export GOOGLE_CHAT_WEBHOOK_URL="https://chat.googleapis.com/v1/spaces/AAAA.../messages?key=...&token=..."

# OR Google Chat REST API (Bearer Token + Space ID)
export GOOGLE_CHAT_BOT_TOKEN="ya29...."
export GOOGLE_CHAT_SPACE_ID="AAAA123"

# Optional: Force local console mode during development
export ALERTS_BACKEND="console"
```

Once exported, simply invoke `.send()`:

```python
from unified_alerts import Alert

Alert.warning("Queue Depth Exceeded").field("Depth", 450).send()
```

---

### Option B: Programmatic Configuration via `AlertManager`

Configure drivers programmatically or dynamically at application startup:

```python
from unified_alerts import Alert, AlertManager, SlackBotDriver, TelegramDriver

manager = AlertManager()

# Register drivers
manager.register("slack", SlackBotDriver(
    bot_token="xoxb-your-token",
    default_channel="#dev-ops"
), as_default=True)

manager.register("telegram", TelegramDriver(
    bot_token="123456:ABC-DEF...",
    default_chat_id="-100123456789"
), as_default=True)

# Send through custom manager
Alert.critical("Database Out of Memory").send(manager=manager)
```

You can also route an alert to a specific driver or channel on the fly:

```python
# Route only to Telegram
Alert.info("Nightly Backup Finished") \
    .to_driver("telegram") \
    .send()

# Route to a specific Slack channel
Alert.error("Customer Churn Risk") \
    .channel("#account-managers") \
    .send()
```

### Delivery Results and Retries

`.send()` keeps its per-driver `True`/`False` result. Use `.send_detailed()` when you need the failure reason and duration:

```python
results = Alert.error("Payment Failed").send_detailed()
for driver, result in results.items():
    if not result.success:
        print(driver, result.error, result.duration_ms)
```

HTTP drivers retry network errors, HTTP 429 responses, and server errors up to two times by default, using a short exponential delay. Configure this per driver with `retry_attempts` and `retry_backoff` (seconds); use `retry_attempts: 0` to disable retries. Third-party HTTP drivers can inject `HTTPTransport` or any object implementing `post(url, payload, headers=None, timeout=None)`.

Use `AlertManager().configure(config, strict=True)` to reject unknown drivers, invalid constructors, and unknown default names during startup. The default remains permissive for backward compatibility.

```python
UNIFIED_ALERTS = {
    "drivers": {
        "slack": {
            "type": "webhook",
            "url": os.getenv("SLACK_WEBHOOK_URL"),
            "retry_attempts": 3,
            "retry_backoff": 0.25,
        },
    },
}
```

---

## 🎸 Django Integration

### 1. Add to `INSTALLED_APPS`

In your Django `settings.py`:

```python
INSTALLED_APPS = [
    ...,
    "unified_alerts.contrib.django",
]
```

### 2. Configure `UNIFIED_ALERTS` in `settings.py`

```python
UNIFIED_ALERTS = {
    "default": ["slack", "telegram"],
    "drivers": {
        "slack": {
            "type": "bot", # or "webhook"
            "token": os.getenv("SLACK_BOT_TOKEN"),
            "channel": "#django-alerts",
        },
        "telegram": {
            "token": os.getenv("TELEGRAM_BOT_TOKEN"),
            "chat_id": os.getenv("TELEGRAM_CHAT_ID"),
        },
    },
}
```

### 3. Verify Delivery via Django Management Command

Test your integration and token credentials directly from the command line:

```bash
# Verify all configured drivers
python manage.py test_alerts

# Test a specific driver
python manage.py test_alerts --driver slack

# Test targeting a custom channel
python manage.py test_alerts --driver slack --channel "#emergency-alerts"
```

### Dashboard for Django, FastAPI, or Flask

The dashboard displays delivery outcomes held by the current process. History is enabled with a default limit of 100 entries (`history_limit` on `AlertManager` or `UNIFIED_ALERTS_HISTORY_LIMIT` in Django; set to `0` to disable storage). You can customize the heading (`title`), maximum rows rendered (`limit`), summary bar (`show_summary`), and title/error redaction (`redact_titles`, `redact_errors`). The dashboard does not persist alerts or show their message fields. With multiple workers, each worker has its own history.

For Django, include the dashboard URL and keep staff authentication enabled (the default):

```python
# urls.py
from django.urls import include, path

urlpatterns = [
    path("alerts/", include("unified_alerts.contrib.django.urls")),
]

# settings.py
UNIFIED_ALERTS_STRICT = False  # set True to fail startup on invalid driver config
UNIFIED_ALERTS_HISTORY_LIMIT = 100
UNIFIED_ALERTS_DASHBOARD_AUTH_REQUIRED = True
UNIFIED_ALERTS_DASHBOARD_TITLE = "Unified Alerts"
UNIFIED_ALERTS_DASHBOARD_LIMIT = 50
UNIFIED_ALERTS_DASHBOARD_SHOW_SUMMARY = True
UNIFIED_ALERTS_DASHBOARD_REDACT_TITLES = False
UNIFIED_ALERTS_DASHBOARD_REDACT_ERRORS = False
```

Django uses `staff_member_required` and redirects to the host app's `LOGIN_URL`. Set `UNIFIED_ALERTS_DASHBOARD_AUTH_REQUIRED = False` to make this page public.

For FastAPI, install `unified-alerts[fastapi]` and pass a dependency that enforces your application's authorization policy:

```python
from fastapi import Depends, FastAPI, HTTPException
from unified_alerts.contrib.fastapi import create_dashboard_router

app = FastAPI()

def require_dashboard_access(user=Depends(get_current_user)):
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Forbidden")

app.include_router(
    create_dashboard_router(
        auth_dependency=require_dashboard_access,
        title="Service Alerts",
        limit=50,
    ),
    prefix="/alerts",
)
```

For Flask or any custom web framework, call `render_dashboard()` directly inside an authenticated route:

```python
from unified_alerts.dashboard import render_dashboard

@app.route("/alerts")
def alerts_dashboard():
    return render_dashboard(title="Service Alerts", limit=50, redact_errors=False)
```

To intentionally allow public access in FastAPI, use `create_dashboard_router(require_auth=False)`. Public mode exposes alert titles, driver names, timestamps, and delivery error details, so only enable it when that information is safe to disclose. Use `redact_titles=True` or `redact_errors=True` to hide sensitive values. Both Django and FastAPI responses include a restrictive `Content-Security-Policy` header.

### Third-party Drivers

Drivers can register at runtime or be discovered through the `unified_alerts.drivers` entry-point group:

```toml
[project.entry-points."unified_alerts.drivers"]
email = "my_alert_plugin:EmailDriver"
```

A driver class may be constructed from its configuration dictionary. A function entry point receives the full driver configuration dictionary instead:

```python
from unified_alerts import AlertManager, register_driver_factory

register_driver_factory("email", lambda config: EmailDriver(**config))
manager = AlertManager().configure({
    "drivers": {"email": {"type": "email", "address": "ops@example.com"}},
})
```

---

## 🧪 Testing Your Application

When writing unit tests for your application, swap the backend to `memory` to prevent network requests and make assertions against sent alerts:

```python
import unittest
from unified_alerts import Alert, AlertManager, MemoryDriver

class OrderTestCase(unittest.TestCase):
    def setUp(self):
        self.outbox = MemoryDriver()
        self.mgr = AlertManager()
        self.mgr.register("memory", self.outbox, as_default=True)

    def test_order_creation_triggers_alert(self):
        # Your service logic that calls Alert.success(...).send(manager=self.mgr)
        Alert.success("Order Created").field("Order ID", "1042").send(manager=self.mgr)

        self.assertEqual(len(self.outbox.outbox), 1)
        self.assertEqual(self.outbox.outbox[0].title, "Order Created")
        self.assertEqual(self.outbox.outbox[0].fields[0].value, "1042")
```

---

## 🛠️ Development

Run unit tests locally using standard library `unittest`:

```bash
# Run all tests
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

For full local setup, CLI testing, and browser playground instructions, see [docs/running-locally.md](docs/running-locally.md).

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).
