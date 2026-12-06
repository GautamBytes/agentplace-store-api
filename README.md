# Store API

Backend assessment for [Agentplace](https://agentplace.io/careers/backend-engineer).
All products, orders, customers, and credentials used for testing are synthetic.

## Run locally

Install [uv](https://docs.astral.sh/uv/) and Python 3.12 or later.

```sh
uv sync --frozen
export STORE_CUSTOMER_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export STORE_STOCK_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export STORE_DATABASE=./store.sqlite3
uv run uvicorn store.api:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

The server creates and seeds SQLite on startup. Restarting does not reset existing rows.
`GET /healthz` checks that the database is readable.
OpenAPI is at `/openapi.json`, with interactive documentation at `/docs`.
No credential has a built-in default. Startup fails if tokens are missing, invalid, or identical.

## Read stock and order status

```sh
curl -H "Authorization: Bearer $STORE_CUSTOMER_TOKEN" \
  http://127.0.0.1:8000/v1/products/p_001/stock

curl -H "Authorization: Bearer $STORE_CUSTOMER_TOKEN" \
  http://127.0.0.1:8000/v1/orders/o_003/status
```

The first response contains `product_id`, `name`, `stock`, and `available`.
The second contains `order_id` and `status`. There are no write endpoints.

| Credential | Stock access | Order access |
| --- | --- | --- |
| `STORE_CUSTOMER_TOKEN` | Any sample product | Orders belonging to synthetic customer `c_001` |
| `STORE_STOCK_TOKEN` | Any sample product | Refused with HTTP 403 |
| Missing or invalid | HTTP 401 | HTTP 401 |

Customer identity comes from the server's credential mapping. Tool arguments, headers,
and query parameters cannot choose it. Another customer's order and an unknown order both
return the same HTTP 404 response. Order responses omit customer identifiers and personal data.

| Example | Expected result |
| --- | --- |
| `p_001` | 12 in stock |
| `p_002` | 0 in stock, unavailable |
| `p_999` | HTTP 404, unknown product |
| `o_003` with customer credential | Shipped |
| `o_006` with customer credential | HTTP 404, unavailable to this customer |
| `o_999` | HTTP 404, unknown order |
| `not-an-id` | HTTP 422, invalid ID |
| Order read with stock credential | HTTP 403, refused |

There are exactly 10 products, `p_001` through `p_010`, and 10 orders,
`o_001` through `o_010`. Customer `c_001` owns the first five orders. Customer
`c_002` owns the remaining five. Each group covers processing, packed, shipped,
delivered, and cancelled states.

## Run the checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest -q --junitxml=evidence/pytest.xml
uv run python scripts/verify.py
```

The HTTP script starts Uvicorn on a loopback port with fresh tokens and an isolated,
temporary database. It waits for readiness, exercises success and failure requests,
saves response bodies to `evidence/http-results.json`, and stops its own server.
The report excludes tokens. A failed assertion produces a nonzero exit code.

Tests also cover customer isolation, scope bypass attempts, database failure, read-only
methods, valid OpenAPI operation IDs, and persistence across restart.

## Connect Luna

Follow [the integration guide](docs/luna-setup.md). The API must have an HTTPS address
that Agentplace can reach. Keep its token in Agentplace's server-side environment,
never in a browser bundle, prompt, chat message, or repository.

**Assessment status:** 44 API tests, 11 deployed HTTPS checks, and 12 recorded preview
conversation cases pass. The runtime model is verified as `openai.gpt-6-luna`.
The temporary stock-only credential was restored after the refusal test.
The earlier gateway incident and successful retry remain recorded.
Public sharing and published-agent smoke checks are pending approval.
See [the conversation results](evidence/luna-results.md).

## Design and limits

`store/api.py` owns HTTP validation, credential checks, response contracts, and safe errors.
`store/database.py` owns the schema, fixtures, and read-only database connections.
SQLite fits the small read-only task and keeps setup reproducible. FastAPI supplies OpenAPI
and validation without a separate schema layer. Reads use parameterized SQL.

This is a demo, not a production customer authentication system. A configured customer
credential represents one synthetic customer. Every visitor to an agent using that credential
has that same demo identity. A production deployment needs authenticated user sessions and
server-verified per-user identity before exposing real orders. It also needs credential
rotation, request limits, operational monitoring, and a managed database where appropriate.

The API returns `Cache-Control: no-store`. Database failures return HTTP 503 without SQL,
file paths, or secrets. The agent must treat API failures as failures and never invent stock
or shipping data. API tests alone do not prove agent behavior.

## Container option

```sh
docker build -t agentplace-store-api .
docker run --rm -p 127.0.0.1:8000:8000 \
  -e STORE_CUSTOMER_TOKEN -e STORE_STOCK_TOKEN agentplace-store-api
```

The image runs as an unprivileged user. The Linux ARM64 container passed 10 real HTTP checks
under Python 3.12 with UID 1000. See `evidence/container-results.json`. Regenerate locked production requirements with
`uv export --frozen --no-dev --no-hashes --no-emit-project -o requirements.txt`.

## Vercel preview

`app.py` exports the same FastAPI application for Vercel's Python runtime. Configure both
secret token variables and set `STORE_DATABASE=/tmp/store.sqlite3` in the preview environment.
The database contains synthetic read-only fixtures and is recreated on a fresh runtime.
It is not persistent customer storage. The Docker or normal-server setup remains the option
for persistent SQLite data. Verify the deployment entrypoint locally with:

```sh
uv run python scripts/verify.py --entrypoint app:app --output evidence/entrypoint-results.json
```

Remote API deployment is verified in `evidence/deployed-http-results.json`.
Preview conversation verification is complete as described above; publication is pending approval.
