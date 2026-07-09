# API Gateway SaaS

A multi-tenant API gateway that gives indie developers auth, rate limiting,
and usage-based billing for their own backend APIs — without them having to
build any of it.

A tenant registers their upstream API URL, gets an API key to hand to their
own users, and every request flows through this gateway first:

```
caller → [this gateway: auth, rate limit, log usage] → tenant's real backend
```

## Why this is sellable

Indie devs building their own SaaS constantly reinvent: API key issuance,
per-key rate limiting, and usage metering for billing. This packages all
three behind one URL prefix (`/gw/{tenant_slug}/...`) so they change one
line in their client SDK and get it for free.

## Architecture

| Component | Tech | Role |
|---|---|---|
| Gateway API | FastAPI + httpx | Auth, rate limit, reverse-proxy every request |
| Rate limiter | Redis (sorted sets) | Atomic sliding-window counter per API key |
| Usage events | Kafka (aiokafka) | Fire-and-forget event per request, decoupled from the request path |
| Billing aggregator | Standalone Kafka consumer | Rolls events into per-minute usage rows for invoicing |
| Metadata store | Postgres (SQLite for local dev) | Tenants, API keys, plans, aggregated usage |

**Key design decisions:**
- **Rate limiting is atomic** via Redis `MULTI/EXEC`, not a Lua script —
  this keeps it portable across managed Redis providers/clusters that
  restrict `EVAL`, and fully unit-testable with `fakeredis`.
- **Billing never blocks serving traffic.** If Kafka is unreachable, the
  gateway logs the usage event and keeps serving requests rather than
  failing the caller's request over a telemetry problem.
- **API keys are hashed with SHA-256**, not bcrypt — they're high-entropy
  random tokens (not user passwords), so we need fast deterministic lookup
  by hash rather than slow salted hashing.
- **The billing aggregator runs as a separate process** (`app/billing/consumer.py`),
  so a slow consumer or DB never adds latency to the request path.

## Monetization model

- **Free**: e.g. 10k requests/mo, 60 req/min cap — lead generation.
- **Starter / Pro / Enterprise**: higher `rate_limit_per_minute` per key,
  metered overage billed from the `usage_logs` table (already aggregated
  per tenant/key/minute — sum by billing period and feed into Stripe usage
  records).
- Charge per proxied request above plan quota, or flat monthly + overage —
  the `UsageLog` schema supports either without changes.

## Dashboard UI

Open `http://localhost:8000/` in a browser. It's a single-page console
(vanilla HTML/CSS/JS, no build step, no external dependencies) that lets you:

- Create tenants
- Issue and revoke API keys per tenant
- See a live rate-limit gauge per key (green → amber → red as usage
  approaches the per-minute cap)

It's a thin client over the same `/admin/*` and `/billing/*` endpoints
shown in the curl walkthrough below — nothing it does can't also be done
via the API directly.

**Known gap:** `/admin/*` has no login yet, so don't expose this publicly
without adding auth first (see "What's intentionally left as next steps").

## Running locally

```bash
cp .env.example .env
docker compose up --build
```

This starts Postgres, Redis, Kafka, the gateway (`:8000`), and the billing
worker. Or run without Docker:

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
# in a second terminal:
python -m app.billing.consumer
```

By default `DATABASE_URL` falls back to SQLite and `KAFKA_ENABLED` can be
set to `false` for a dependency-free local run (usage events are just
logged instead of published).

## Usage walkthrough

```bash
# 1. Register a tenant
curl -X POST localhost:8000/admin/tenants -H "Content-Type: application/json" -d '{
  "name": "Acme Inc", "slug": "acme", "email": "ops@acme.com",
  "upstream_base_url": "https://api.acme-backend.com"
}'
# -> {"id": "...", ...}

# 2. Issue an API key for that tenant
curl -X POST localhost:8000/admin/tenants/{tenant_id}/api-keys -H "Content-Type: application/json" -d '{
  "label": "prod", "rate_limit_per_minute": 100
}'
# -> {"plaintext_key": "agw_...", ...}   <- shown ONLY this once

# 3. Callers now hit the gateway instead of Acme's backend directly
curl localhost:8000/gw/acme/v1/whatever -H "X-API-Key: agw_..."
# gateway authenticates, rate-limits, forwards to
# https://api.acme-backend.com/v1/whatever, logs usage, returns the response

# 4. Check aggregated usage for billing
curl localhost:8000/billing/tenants/{tenant_id}/usage
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest -v
```

12 tests covering: rate-limiter correctness/isolation (fakeredis), tenant
CRUD, full proxy round-trip through a mocked upstream (respx), auth
rejection paths (missing/invalid/revoked/wrong-tenant key), end-to-end
429 rate-limit enforcement, and 502 handling when the upstream is down.

## What's intentionally left as next steps

- Alembic migrations (currently `create_all` — fine for MVP, not for
  schema changes in production).
- Admin-panel auth (JWT secret is scaffolded in config but no login route
  yet — add one before exposing `/admin/*` publicly).
- Stripe integration to turn `usage_logs` rows into invoices automatically.
- Per-plan quota enforcement (monthly caps), not just per-minute rate limits.
