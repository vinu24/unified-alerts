# Optimization Roadmap (`unified-alerts`)

This document tracks optimizations already completed and the remaining improvements planned to keep `unified-alerts` fast, resilient, and lightweight.

---

## Already Implemented

- **Parallel Multi-Driver Fan-out (`ThreadPoolExecutor`)**: Broadcasts across Slack, Telegram, Discord, and Google Chat concurrently (`max(latency)` instead of `sum(latency)`).
- **Asyncio Support (`asend` / `asend_detailed`)**: Runs delivery off the event loop via `asyncio.to_thread` for FastAPI and async workers.
- **Total Deadline Budget (`total_timeout`)**: Caps cumulative HTTP timeout + retry/backoff wait across attempts.
- **Template & CSS Caching (`@lru_cache`)**: Eliminates repeated `importlib.resources` disk reads on dashboard/playground requests.
- **Thread Safety (`threading.RLock`) & `send_ephemeral()`**: Protects driver registration and history reads/writes without mutating `_drivers` per request.
- **Table-Driven Provider Registry (`PROVIDER_SPECS`)**: Centralizes driver config normalization, env auto-loading, and CLI provider wiring.
- **PEP 561 Typing (`py.typed`)**: Exposes inline type hints to downstream `mypy` / `pyright` / IDE checks.

---

## Upcoming Optimizations (What Is Needed & Why)

### 1. Alert Deduplication / Storm Cooldown (`dedupe_window_seconds`)
- **Why it's needed:** If an unhandled exception happens inside a tight loop or a database outage triggers hundreds of requests per second, firing an alert on every failure creates alert fatigue and causes Slack, Discord, Telegram, and Google Chat to return `429 Too Many Requests` bans.
- **What's needed:**
  - Add an optional `dedupe_window_seconds: float = 0.0` parameter on `AlertManager` (disabled by default for predictable testing).
  - Support an optional `dedupe_key` on `AlertMessage` (defaulting to `(level, title)` or `(driver, level, title)`).
  - Suppress duplicate sends within the TTL window under `self._lock` and record a clear `DeliveryResult` / suppressed counter.

---

### 2. Pluggable `HistoryStore` Protocol for Multi-Worker Dashboards
- **Why it's needed:** Currently `AlertManager._recent_deliveries` uses an in-process `deque(maxlen=100)`. In production deployments running multiple Gunicorn or Uvicorn workers, each worker only sees its own deliveries, making the host-app dashboard incomplete across processes.
- **What's needed:**
  - Define a minimal `HistoryStore` `Protocol` (`append(result)`, `recent(limit=None)`, `clear()`).
  - Keep `InMemoryHistoryStore` (`deque`) as the zero-dependency default.
  - Allow Django/FastAPI users to pass an external store (such as Redis or a database table) without adding third-party dependencies to the core package.

---

### 3. Bounded Background Dispatcher (`send_background` / `flush`)
- **Why it's needed:** Synchronous web frameworks (`Flask`, sync `Django` views) still wait for the HTTP call (plus any retry delays) when calling `.send()`. Adding a non-blocking queue lets request handlers return immediately without stalling end users.
- **What's needed:**
  - Opt-in bounded background worker (`queue.Queue(maxsize=...)` + daemon worker thread) using standard library only.
  - Explicit `flush(timeout=...)` and `atexit` hook so queued alerts are drained cleanly on shutdown without unbounded memory growth under traffic spikes.

---

### 4. Entity-Safe Payload Truncation Across All Drivers
- **Why it's needed:** Each provider enforces strict byte/character limits (Slack Block Kit `150`/`3000`, Telegram `4096` HTML, Discord Embed `256`/`4096`/`1024`, Google Chat Cards v2 `4000`). Naive slicing after HTML/Markdown escaping can split an entity (such as `&lt;` becoming `&l`) and trigger HTTP `400` rejections on long stack traces.
- **What's needed:**
  - Extract a shared text truncation helper that truncates cleanly *before* escaping (or preserves complete entities) and respects UTF-8 / provider field caps.
  - Add boundary tests with oversized titles, descriptions, and multi-byte/escaped characters across all 4 platforms.

---

### 5. Static Type Checking (`mypy`) in CI
- **Why it's needed:** The package now ships `py.typed`, so downstream users rely on accurate annotations. Running static type checks automatically prevents subtle type drift inside the library itself.
- **What's needed:**
  - Add `mypy` to `[project.optional-dependencies].dev` in `pyproject.toml`.
  - Add a `mypy src` step in `.github/workflows/ci.yml` alongside `ruff check src tests` and `pytest -v`.

---

### 6. Connection Reuse / Optional Persistent HTTP Pool
- **Why it's needed:** Standard-library `urllib.request.urlopen()` opens a fresh TCP + TLS connection on every alert delivery. Under steady alert volume, TLS handshakes dominate latency.
- **What's needed:**
  - Evaluate `http.client.HTTPSConnection` keep-alive pooling per `(scheme, host, port)` inside `HTTPTransport` (zero dependencies, thread-safe connection pool with idle eviction) while preserving strict `total_timeout` and `validate_http_url` checks.
