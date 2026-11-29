# llm-gateway

An authenticated HTTP gateway that fronts an LLM provider (OpenRouter) behind a
stable request/response contract, so client applications depend on this
service's schema rather than provider-specific payloads and error shapes.

Deployed on Railway and currently used by two in-development applications.

## Why

Applications that call an LLM provider directly end up coupled to that
provider's payload format, error semantics, and credentials. This service owns
that boundary instead:

- clients authenticate to the gateway with their own per-app key; only the
  gateway holds provider credentials
- each key can be limited to a set of models and revoked on its own
- clients send gateway model aliases, not provider model IDs
- provider responses are normalized to a fixed response model
- most provider failures are mapped to a consistent error envelope (see
  [Known limitations](#known-limitations) for the ones that are not)
- each invocation is logged with model, outcome, status, latency, app name and
  key id

## API

Apps that call the gateway should start with
[`GATEWAY_INTEGRATION.md`](GATEWAY_INTEGRATION.md). Reference:

| Endpoint       | Auth                     | Purpose                                   |
| -------------- | ------------------------ | ----------------------------------------- |
| `GET /health`  | none                     | Liveness check. Returns `{"status":"ok"}` |
| `GET /models`  | `Authorization: Bearer`  | Aliases this key may use                  |
| `POST /invoke` | `Authorization: Bearer`  | Run a chat completion                     |

The static frontend in `frontend/` is mounted at `/` and is not authenticated
(see [Known limitations](#known-limitations): it is currently out of date).

### Authentication

```
Authorization: Bearer gw_...
```

The key is looked up by its SHA-256 hash. The `Bearer ` prefix is
case-sensitive. A missing header, a wrong prefix, an unknown key and a revoked
key all return `401 unauthorized` (the message differs: `Missing gateway
credentials.` vs `Invalid gateway credentials.`). Every authenticated request
updates the key's `last_used_at`.

### `GET /models`

Returns the catalog entries this key may use. Listing a model means the gateway
will accept the alias; it does not prove the provider is serving it.

```json
{
  "models": [
    { "alias": "qwen-3.7-flash", "provider_model": "qwen/qwen3.7-flash" }
  ]
}
```

### `POST /invoke`

```json
{
  "model": "qwen-3.7-flash",
  "messages": [
    { "role": "system", "content": "Reply in one word." },
    { "role": "user", "content": "Say hi" }
  ]
}
```

`model` is a gateway alias (see [Models](#models)). `role` is one of `system`,
`user` or `assistant`. No other fields are accepted (no `temperature`,
`max_tokens`, or streaming). Response `200`:

```json
{
  "model": "qwen-3.7-flash",
  "content": "Hi",
  "finish_reason": "stop",
  "provider_model": "qwen/qwen3.7-flash"
}
```

`model` echoes the alias you sent. `provider_model` is the model OpenRouter
reports it used, falling back to the catalog value if the provider omits it.

### Error contract

Errors raised by the gateway use one envelope:

```json
{ "detail": { "error": { "code": "provider_timeout", "message": "..." } } }
```

| Status | `code`             | When                                                                                  |
| ------ | ------------------ | ------------------------------------------------------------------------------------- |
| 400    | `unsupported_model`| Alias is not in the catalog (checked before the key's allowlist)                      |
| 401    | `unauthorized`     | Missing, malformed, unknown or revoked key                                            |
| 403    | `model_forbidden`  | Alias exists but this key's allowlist does not include it                             |
| 502    | `provider_error`   | Provider returned an HTTP error status, or its body failed response validation (also what a missing `OPENROUTER_API_KEY` produces) |
| 504    | `provider_timeout` | An httpx timeout (connect, read, write or pool) while calling the provider            |

Two responses are not in the envelope:

- `422`: the request body failed validation. `detail` is FastAPI's list of
  validation errors.
- `500` with the plain-text body `Internal Server Error`: a provider failure the
  gateway does not map. See [Known limitations](#known-limitations).

For `502`, the two causes share the code `provider_error` and differ only in
`message` (`...returned an error.` vs `...returned an unexpected response.`).
The log outcome `invalid_provider_response` is a log label only; it is never
returned to clients.

Prompts, credentials and raw provider bodies are not logged. Logs record
message counts, input character counts, and (for malformed provider responses)
the structure of the response, not its content.

## API keys

Keys are per client. The raw key (`gw_...`) is shown once at creation; the
database stores only its SHA-256 hash and a 12-character `key_prefix` for
identification. A lost key cannot be recovered; create a new one.

### Provision a key

The `gateway_api_keys` table must exist first (see
[Database and migrations](#database-and-migrations)). The script writes to
whichever database `DATABASE_URL` points at.

```bash
python -m scripts.create_api_key --app-name my-app
python -m scripts.create_api_key --app-name my-app \
    --allowed-models qwen-3.7-flash mimo-v2.5 \
    --requests-per-minute 60
```

It prints `id`, `app` and `key`. Copy the key into the client's secrets
immediately. Unknown aliases are rejected before anything is written.

### Model allowlist

`allowed_models` on a key is either `NULL` (any model in the catalog) or a JSON
list of aliases (only those). It is checked on every `/invoke` and applied by
`/models`, and it is read from the database per request, so a change takes
effect on the key's next request with no redeploy. The script above sets it at
creation. To change it on an existing key, update the column in the database.

### Revoke a key

Set `is_active` to false. The next request with that key returns `401`:

```sql
UPDATE gateway_api_keys SET is_active = false WHERE id = <id>;
```

To find the id: `SELECT id, app_name, key_prefix, allowed_models, is_active FROM
gateway_api_keys;`. The `key_prefix` matches the first 12 characters of the
key. (On SQLite use `0` instead of `false`.)

`requests_per_minute` is stored on each key but is **not enforced yet**.

## Models

The catalog is `SUPPORTED_MODELS` in `app/model_catalog.py`, a dict of
`gateway alias -> OpenRouter model ID`. Clients send the alias; the gateway
sends the OpenRouter ID to the provider. Sending an OpenRouter ID returns
`400 unsupported_model`.

To add a model, add one line to the dict and deploy:

```python
"qwen-3.8-27b": "qwen/qwen3.8-27b",
```

The catalog is code, so the new alias is only accepted once the deploy is live.
Keys with an explicit allowlist also need the alias added to their
`allowed_models`. Keys with `NULL` pick it up automatically.

## Configuration

| Variable             | Required                 | Notes                                                                                      |
| -------------------- | ------------------------ | ------------------------------------------------------------------------------------------ |
| `OPENROUTER_API_KEY` | for `/invoke`            | Read on each `/invoke`, not at startup                                                     |
| `DATABASE_URL`       | in production            | Defaults to `sqlite:///./gateway.db` if unset. `postgres://` and `postgresql://` URLs are rewritten to `postgresql+psycopg://` automatically |

Both are also read from a `.env` file in the working directory. See
`.env.example`.

## Running locally

```bash
python -m venv .venv && .venv/Scripts/activate   # or: source .venv/bin/activate
pip install -e ".[dev]"                          # app + pytest + ruff
cp .env.example .env                             # then set OPENROUTER_API_KEY
alembic upgrade head                             # creates ./gateway.db
python -m scripts.create_api_key --app-name local-dev
make run                                         # uvicorn app.app:app --reload
```

Run `make` and `uvicorn` from the repo root: the `frontend/` directory is
mounted by relative path, so starting from elsewhere fails on import.

```bash
curl http://127.0.0.1:8000/health
curl -H "Authorization: Bearer gw_..." http://127.0.0.1:8000/models
curl -H "Authorization: Bearer gw_..." -H "Content-Type: application/json" \
     -d '{"model":"qwen-3.7-flash","messages":[{"role":"user","content":"Say hi"}]}' \
     http://127.0.0.1:8000/invoke
```

## Database and migrations

Schema changes go through Alembic (`alembic/versions/`). `alembic/env.py` takes
the database URL from `app.database`, so Alembic uses the same `DATABASE_URL`
(and the same `postgres://` rewrite) as the app. The `sqlalchemy.url` in
`alembic.ini` is overridden and not used.

```bash
alembic upgrade head      # apply all migrations
alembic current           # show the revision the database is at
alembic downgrade -1      # step back one revision
```

Locally this targets `./gateway.db` unless `DATABASE_URL` is set.

**Against production:** nothing in this repo runs migrations on deploy, so run
them yourself before deploying code that needs them. Point `DATABASE_URL` at
the production database for that one shell, using Railway's **public**
connection string (`DATABASE_PUBLIC_URL` on the Postgres service; the
`postgres.railway.internal` hostname only resolves inside Railway):

```powershell
$env:DATABASE_URL = "<DATABASE_PUBLIC_URL>"   # PowerShell; this shell only
alembic current
alembic upgrade head
Remove-Item Env:DATABASE_URL
```

```bash
DATABASE_URL="<DATABASE_PUBLIC_URL>" alembic upgrade head    # bash
```

The same applies to `scripts/create_api_key.py`: it writes to production only
if `DATABASE_URL` points there. Check `alembic current` first, and clear the
variable afterwards so a later command does not hit production by accident.

`alembic revision --autogenerate` currently proposes dropping
`gateway_api_keys` because `env.py` never imports the models (see
[Known limitations](#known-limitations)). Write migrations by hand, or read the
generated file before applying it.

## Deployment

Hosted on Railway, which deploys `main`. Anything merged to `main` goes live.

- **Services:** the gateway (this repo) and a Railway Postgres service.
- **Variables on the gateway service:**
  - `OPENROUTER_API_KEY`: your OpenRouter key
  - `DATABASE_URL`: `${{Postgres.DATABASE_URL}}` (reference to the Postgres
    service)
- **Start command:** not in the repo (no `Procfile` or `railway.json`), so it
  is presumably set in the Railway dashboard:
  `uvicorn app.app:app --host 0.0.0.0 --port $PORT`. *Confirm this matches the
  dashboard.*
- **Order for a change that needs a migration:** run the migration against
  production first (above), then deploy.
- **Check a deploy:** `GET /health` returns 200 once the app is up. It does not
  touch the database, so also call `GET /models` with a real key.

## Development

```bash
make check    # ruff format --check ., ruff check ., pytest
make run      # uvicorn app.app:app --reload
```

Tests use in-memory SQLite and mock the provider; they need no API keys.
GitHub Actions (`.github/workflows/ci.yml`) runs `ruff format --check`,
`ruff check` and `python -m pytest` on every push and pull request, on Python
3.12.

`pip install -r requirements.txt` installs only runtime dependencies. For
`make check`, use `pip install -e ".[dev]"`.

## Layout

```
app/
  app.py              FastAPI routes, error mapping, invocation logging
  dependencies.py     require_gateway_key: API-key authentication
  database.py         DATABASE_URL handling, engine, session
  models.py           request/response schemas
  model_catalog.py    SUPPORTED_MODELS: gateway alias -> provider model ID
  observability.py    per-invocation logging
  settings.py         OPENROUTER_API_KEY (pydantic-settings)
  db/models.py        GatewayApiKey table
  security/
    api_keys.py       key generation and SHA-256 hashing
    model_permissions.py   allowlist checks
  providers/
    openrouter.py     payload construction, HTTP call, response normalization
alembic/              migrations
scripts/              create_api_key.py, gateway_smoke_client.py
tests/
frontend/             static pages served at / (see Known limitations)
```

## Known limitations

Each of these was checked against the code (and, for the error paths, by
exercising the endpoint).

- **No total-duration timeout on the provider call.** `httpx.post(...,
  timeout=30.0)` bounds connect, read, write and pool waits separately, not the
  whole call. Clients should enforce their own timeout.
- **Some provider failures return a bare `500`, not the envelope:**
  non-timeout transport errors (`httpx.ConnectError`,
  `httpx.RemoteProtocolError`), a `200` from the provider with no or empty
  `choices`, and a `200` with a non-JSON body.
- **Missing `OPENROUTER_API_KEY` surfaces as `502 provider_error`** ("unexpected
  response"), and only on the first `/invoke`, not at startup.
- **Silent SQLite fallback.** If `DATABASE_URL` is unset the app uses
  `sqlite:///./gateway.db` without any warning. In production that is a
  misconfiguration, not a working setup.
- **`/health` does not check the database** (or the provider).
- **`requests_per_minute` is stored but not enforced.** There is no rate limiter
  and no `429`.
- **Dependencies are unpinned.** `requirements.txt` and `pyproject.toml` use
  `>=` ranges and there is no lockfile.
- **`alembic revision --autogenerate` is unsafe.** `alembic/env.py` imports
  `Base` but not `app.db.models`, so the metadata is empty and autogenerate
  proposes dropping `gateway_api_keys` (confirmed with `alembic check`).
- **No script to revoke a key or change its allowlist** on `main`; both are a
  direct database update (see [API keys](#api-keys)).
- **`scripts/gateway_smoke_client.py` is out of date.** It sends the provider
  ID `deepseek/deepseek-v4.1-flash` (now a `400 unsupported_model`), hardcodes
  `http://127.0.0.1:8000`, and reads the key from `LLM_GATEWAY_API_KEY`.
- **The bundled frontend is out of date.** The demo page at `/` sends no
  `Authorization` header and uses provider IDs, so its requests fail with `401`.
  `/sandbox.html` sends a Bearer key but defaults to a provider ID, which
  returns `400`. Both would need to send gateway aliases.
- **Not built:** generation parameters (temperature, max_tokens), streaming,
  per-request correlation IDs, token usage accounting, a second provider.
  `ROADMAP.md` holds planning notes and is not kept in step with the code.
