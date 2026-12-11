# Running `unified-alerts` Locally

Quick reference for setting up, previewing, testing, and developing `unified-alerts` on your local machine.

---

## 1. Local Environment Setup

```bash
cd /home/vrnair24/Documents/PProjects/unified-alerts

# Create virtual environment (first time only)
python3 -m venv .venv

# Option A: Minimal zero-dependency editable install (core + CLI + Web Playground)
.venv/bin/pip install -e .

# Option B: Full install with dev tools and optional Django/FastAPI adapters
.venv/bin/pip install -e ".[dev,django,fastapi]"
```

*(Note: After activating `source .venv/bin/activate`, you can run `unified-alerts`, `pytest`, and `ruff` directly without the `.venv/bin/` prefix.)*

---

## 2. Run the Web Playground in Your Browser

Launch the built-in zero-dependency Web UI (`Slack`, `Telegram`, `Discord`, and `Google Chat` tabs + `/how-to` guide):

```bash
.venv/bin/unified-alerts dashboard
```

- Open **`http://127.0.0.1:8000/`** for the interactive test playground.
- Open **`http://127.0.0.1:8000/how-to`** for the built-in setup & framework guide.
- Optional flags:
  - `--port 8080` — use a different local port
  - `--open` — auto-open browser (skips safely in headless/SSH/`BROWSER=none` environments)
  - `--sample` — pre-seed sample demo deliveries (default starts empty at `0`)
  - Press `Ctrl+C` in the terminal to stop the server (all session results clear automatically).

---

## 3. Run Terminal Preview (`console`)

Preview alert formatting locally without any credentials:

```bash
.venv/bin/unified-alerts console
.venv/bin/unified-alerts console --title "Smoke Check" --text "Worker healthy" --level success --field Env=local
```

---

## 4. Validate Credentials (`doctor`) & Send Live Tests (`send`)

Export credentials in your shell (or use `--prompt` / `--secret-stdin` so secrets never enter shell history or process args):

```bash
# Slack Incoming Webhook
export SLACK_WEBHOOK_URL="https://hooks.slack.com/services/..."
.venv/bin/unified-alerts doctor --provider slack_webhook
.venv/bin/unified-alerts send --provider slack_webhook --title "Local Test" --text "Slack webhook works"

# Slack Bot + Channel
export SLACK_BOT_TOKEN="xoxb-..."
export SLACK_CHANNEL="#alerts"
.venv/bin/unified-alerts doctor --provider slack_bot
.venv/bin/unified-alerts send --provider slack_bot --channel "#alerts" --title "Local Test"

# Telegram Bot
export TELEGRAM_BOT_TOKEN="123456789:ABC-DEF..."
export TELEGRAM_CHAT_ID="-1001234567890"
.venv/bin/unified-alerts doctor --provider telegram
.venv/bin/unified-alerts send --provider telegram --chat-id "-1001234567890" --title "Local Test"

# Discord Incoming Webhook
export DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
.venv/bin/unified-alerts doctor --provider discord_webhook
.venv/bin/unified-alerts send --provider discord_webhook --title "Local Test"

# Discord Bot + Channel ID
export DISCORD_BOT_TOKEN="MTIz..."
export DISCORD_CHANNEL_ID="123456789012345678"
.venv/bin/unified-alerts doctor --provider discord_bot
.venv/bin/unified-alerts send --provider discord_bot --channel-id "123456789012345678" --title "Local Test"

# Google Chat Webhook
export GOOGLE_CHAT_WEBHOOK_URL="https://chat.googleapis.com/v1/spaces/AAAA.../messages?key=...&token=..."
.venv/bin/unified-alerts doctor --provider google_chat_webhook
.venv/bin/unified-alerts send --provider google_chat_webhook --title "Local Test"

# Google Chat REST API (Bearer Token + Space ID)
export GOOGLE_CHAT_BOT_TOKEN="ya29...."
export GOOGLE_CHAT_SPACE_ID="AAAA123"
.venv/bin/unified-alerts doctor --provider google_chat_bot
.venv/bin/unified-alerts send --provider google_chat_bot --space-id "AAAA123" --title "Local Test"
```

---

## 5. Run Tests, Security Lint & Package Build

```bash
# Static lint & security checks (E, F, B, S, UP rules)
.venv/bin/ruff check src tests

# Full pytest suite (includes Django & FastAPI optional tests)
.venv/bin/pytest -v

# Zero-dependency standard-library test check
PYTHONPATH=src python3 -m unittest discover -s tests -v

# Verify wheel packaging
.venv/bin/python -m build --wheel
```
