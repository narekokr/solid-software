# Payment Endpoint

The payment part of an online shop. It has a SQL schema for payments and an HTTP
endpoint that charges the user's card for a cart.

Built with Python 3.12, Flask, SQLAlchemy 2 and PostgreSQL 16.

## Project layout

```
migrations/
  001_base_schema.sql     the base schema from the task (unchanged)
  002_payments.sql        the payments table (the new migration)
shop/
  api.py                  HTTP endpoint and error mapping
  payment_service.py      the payment flow
  payment_provider.py     mock of the external payment provider
  cart_totals.py          stub of the existing total calculation service
  models.py               SQLAlchemy mappings
tests/                    endpoint tests (run against a real PostgreSQL)
docker/initdb.sh          applies the migrations when the database container starts
```

## How to run

You need Docker and Python 3.12.

```bash
# 1. Start PostgreSQL on localhost:5433. On the first start it applies the
#    migrations to the "shop" database and creates an empty "shop_test" database.
docker compose up -d --wait

# 2. Install the dependencies.
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. Start the app on http://localhost:5000.
flask --app shop run
```

Pay for the sample cart from the base schema (Alice's cart, 70.00 USD):

```bash
curl -i -X POST http://localhost:5000/carts/c1c1c1c1-c1c1-c1c1-c1c1-c1c1c1c1c1c1/payments \
     -H "X-User-Id: 11111111-1111-1111-1111-111111111111"
```

To use another database, set `DATABASE_URL`, for example
`postgresql+psycopg2://user:password@host:5432/shop`. Apply the migrations in order with
`psql -f migrations/001_base_schema.sql` and `psql -f migrations/002_payments.sql`.

To start again with a fresh database: `docker compose down -v && docker compose up -d --wait`.

## How to run the tests

```bash
docker compose up -d --wait
pytest
```

The tests use the `shop_test` database. They drop and rebuild its schema from the
migrations at the start of the run, and empty all tables before each test.
To use another database, set `TEST_DATABASE_URL`.

## The endpoint

`POST /carts/{cart_id}/payments`

Headers: `X-User-Id: <user uuid>`. There is no request body.

The endpoint charges the user's default card for the cart total.

| Status | When |
| ------ | ---- |
| `201 Created` | The card was charged. The cart is now `checked_out`. |
| `402 Payment Required` | The provider declined the card. A `failed` payment is saved. The cart stays `active`, so the user can try again. |
| `401 Unauthorized` | The `X-User-Id` header is missing or is not a UUID. |
| `404 Not Found` | The cart does not exist, or it belongs to another user. |
| `409 Conflict` | The cart is not `active`, or it already has a `pending` or `succeeded` payment. |
| `422 Unprocessable Entity` | The cart total is zero (for example, an empty cart), or the user has no default card. |

The body of a `201` or `402` response is the payment:

```json
{
  "id": "5b0e3a5e-8c1f-4f57-9f39-0d1f6f2c7b71",
  "cart_id": "c1c1c1c1-c1c1-c1c1-c1c1-c1c1c1c1c1c1",
  "payment_method_id": "11111111-2222-3333-4444-555555555555",
  "amount": "70.00",
  "currency": "USD",
  "status": "succeeded",
  "provider_transaction_id": "mock_txn_3f9c...",
  "failure_reason": null,
  "created_at": "2026-11-27T14:50:01.123456+00:00",
  "updated_at": "2026-11-27T14:50:01.234567+00:00"
}
```

Errors have the body `{"error": "Conflict", "message": "..."}`.

## Design

### Schema

`payments` stores one row for each attempt to charge a card for a cart.

- `amount` is `NUMERIC(12, 2)`, the same type as the prices in the base schema. The amount
  and currency are copied onto the payment, so the record stays correct if prices change.
- `status` is `pending`, `succeeded` or `failed`. A `TEXT` column with a `CHECK`, the same
  style the base schema uses for `carts.status`.
- `CHECK` constraints make sure a succeeded payment has a provider transaction id and a
  failed payment has a failure reason.
- A partial unique index allows only one `pending` or `succeeded` payment per cart. A cart
  can have any number of `failed` payments, because the user may retry.
- There is no `user_id` column: the cart already points to the user.

### Payment flow

1. Lock the cart row (`SELECT ... FOR UPDATE`). Parallel requests for the same cart wait
   for each other, so only one of them can create a payment.
2. Check that the cart is `active` and has no `pending` or `succeeded` payment.
3. Find the user's default card and get the cart total.
4. Save the payment as `pending` and commit. If the app crashes while it calls the
   provider, the record of the attempt is not lost.
5. Call the provider. The payment id is the idempotency key, so the same attempt can be
   sent again safely and the card is charged at most once.
6. Save the result: `succeeded` (and set the cart to `checked_out`) or `failed`.

The partial unique index is a second guard: if some other code path skips the lock,
the database still refuses a second active payment.

### Mock payment provider

`shop/payment_provider.py` declines any card token that starts with `tok_decline`
(reason `card_declined`). It charges every other token and returns a random
transaction id. The result is predictable, so tests and manual checks can choose
the outcome by choosing the token.

## Assumptions

- **Authentication** is out of scope. A gateway in front of the service checks the user
  and passes the user id in the `X-User-Id` header.
- **Which card:** the user's default payment method (`is_default = TRUE`). If there is more
  than one, the newest one is used. Choosing a card in the request is not supported.
- **Cart total:** the total calculation service already exists. `shop/cart_totals.py` is a
  stub that sums `quantity * unit_price` of the cart items. It assumes one currency per cart.
- **Payment is synchronous.** The endpoint waits for the provider and returns the result.
  The mock answers at once; there are no webhooks or 3-D Secure steps.
- **Declined is not an error of the request**, but the client must know the card was not
  charged, so the endpoint returns `402` with the failed payment in the body.
- **Provider errors** (timeouts, network errors) are not mocked. If the call raises, the
  payment stays `pending` and the endpoint returns `500`. A reconciliation job (not part of
  this task) would ask the provider about `pending` payments using the payment id as the
  idempotency key. Until then, the cart cannot be paid again, which is the safe choice.
- **Stock** is not reserved or reduced here. That belongs to order and inventory handling.
- **Cart changes during payment:** other parts of the shop should not change a cart that has
  a `pending` payment. This service locks the cart only while it creates the payment.
- **Refunds** and reading payments (`GET`) are out of scope.
- **Migrations** are plain SQL files, as the task asks for a SQL schema. A tool like Alembic
  would fit when the project grows. The base schema file is the one given in the task.
