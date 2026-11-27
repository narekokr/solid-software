import threading
import time
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from shop import payment_provider
from shop.db import db
from tests.conftest import run_sql


def pay(client, cart_id, user_id):
    return client.post(f"/carts/{cart_id}/payments", headers={"X-User-Id": str(user_id)})


def cart_status(cart_id):
    return run_sql("SELECT status FROM carts WHERE id = :id", id=cart_id).scalar_one()


def payment_statuses(cart_id):
    rows = run_sql("SELECT status FROM payments WHERE cart_id = :id ORDER BY created_at", id=cart_id)
    return rows.scalars().all()


def use_card(shop, provider_token):
    run_sql(
        "UPDATE user_payment_methods SET provider_token = :token WHERE id = :id",
        token=provider_token,
        id=shop.payment_method_id,
    )


def test_charges_the_cart_total_and_checks_out_the_cart(client, shop):
    response = pay(client, shop.cart_id, shop.user_id)

    assert response.status_code == 201
    body = response.get_json()
    assert body["status"] == "succeeded"
    assert body["amount"] == "70.00"
    assert body["currency"] == "USD"
    assert body["cart_id"] == str(shop.cart_id)
    assert body["payment_method_id"] == str(shop.payment_method_id)
    assert body["provider_transaction_id"].startswith("mock_txn_")
    assert body["failure_reason"] is None
    assert payment_statuses(shop.cart_id) == ["succeeded"]
    assert cart_status(shop.cart_id) == "checked_out"


def test_sends_token_amount_and_payment_id_to_the_provider(client, shop, monkeypatch):
    calls = []
    real_charge = payment_provider.charge

    def recording_charge(**kwargs):
        calls.append(kwargs)
        return real_charge(**kwargs)

    monkeypatch.setattr(payment_provider, "charge", recording_charge)

    body = pay(client, shop.cart_id, shop.user_id).get_json()

    assert calls == [
        {
            "provider_token": "tok_test_visa",
            "amount": Decimal("70.00"),
            "currency": "USD",
            "idempotency_key": body["id"],
        }
    ]


def test_saves_the_payment_as_pending_before_calling_the_provider(client, shop, monkeypatch):
    statuses_during_charge = []

    def inspecting_charge(**kwargs):
        with db.engine.connect() as connection:
            statuses = connection.execute(text("SELECT status FROM payments")).scalars().all()
        statuses_during_charge.extend(statuses)
        return payment_provider.ChargeResult(succeeded=True, transaction_id="txn_1")

    monkeypatch.setattr(payment_provider, "charge", inspecting_charge)

    pay(client, shop.cart_id, shop.user_id)

    assert statuses_during_charge == ["pending"]


def test_declined_card_records_a_failed_payment_and_keeps_the_cart_active(client, shop):
    use_card(shop, "tok_decline_insufficient_funds")

    response = pay(client, shop.cart_id, shop.user_id)

    assert response.status_code == 402
    body = response.get_json()
    assert body["status"] == "failed"
    assert body["failure_reason"] == "card_declined"
    assert body["provider_transaction_id"] is None
    assert cart_status(shop.cart_id) == "active"


def test_user_can_retry_after_a_declined_payment(client, shop):
    use_card(shop, "tok_decline_insufficient_funds")
    pay(client, shop.cart_id, shop.user_id)
    use_card(shop, "tok_test_visa")

    response = pay(client, shop.cart_id, shop.user_id)

    assert response.status_code == 201
    assert payment_statuses(shop.cart_id) == ["failed", "succeeded"]


def test_rejects_paying_a_cart_twice(client, shop):
    pay(client, shop.cart_id, shop.user_id)

    response = pay(client, shop.cart_id, shop.user_id)

    assert response.status_code == 409
    assert payment_statuses(shop.cart_id) == ["succeeded"]


def test_rejects_a_payment_while_another_is_pending(client, shop):
    run_sql(
        "INSERT INTO payments (cart_id, payment_method_id, amount, currency) "
        "VALUES (:cart_id, :method_id, 70.00, 'USD')",
        cart_id=shop.cart_id,
        method_id=shop.payment_method_id,
    )

    response = pay(client, shop.cart_id, shop.user_id)

    assert response.status_code == 409
    assert response.get_json()["message"] == "Cart already has a pending or succeeded payment."


def test_parallel_requests_charge_the_cart_only_once(app, shop, monkeypatch):
    request_count = 5
    start_together = threading.Barrier(request_count)
    charges = []
    real_charge = payment_provider.charge

    def slow_counting_charge(**kwargs):
        charges.append(kwargs)
        time.sleep(0.05)
        return real_charge(**kwargs)

    monkeypatch.setattr(payment_provider, "charge", slow_counting_charge)
    status_codes = []

    def send_request():
        start_together.wait()
        status_codes.append(pay(app.test_client(), shop.cart_id, shop.user_id).status_code)

    threads = [threading.Thread(target=send_request) for _ in range(request_count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(status_codes) == [201] + [409] * (request_count - 1)
    assert len(charges) == 1


def test_database_allows_only_one_active_payment_per_cart(shop):
    insert_pending = (
        "INSERT INTO payments (cart_id, payment_method_id, amount, currency) "
        "VALUES (:cart_id, :method_id, 70.00, 'USD')"
    )
    run_sql(insert_pending, cart_id=shop.cart_id, method_id=shop.payment_method_id)

    with pytest.raises(IntegrityError, match="uq_payments_one_active_per_cart"):
        run_sql(insert_pending, cart_id=shop.cart_id, method_id=shop.payment_method_id)


@pytest.mark.parametrize("headers", [{}, {"X-User-Id": "not-a-uuid"}])
def test_requires_a_valid_user_id_header(client, shop, headers):
    response = client.post(f"/carts/{shop.cart_id}/payments", headers=headers)

    assert response.status_code == 401
    assert payment_statuses(shop.cart_id) == []


def test_unknown_cart_is_not_found(client, shop):
    response = pay(client, uuid.uuid4(), shop.user_id)

    assert response.status_code == 404


def test_cart_of_another_user_is_not_found(client, shop):
    other_user_id = uuid.uuid4()
    run_sql("INSERT INTO users (id, email, name) VALUES (:id, 'bob@example.com', 'Bob')", id=other_user_id)

    response = pay(client, shop.cart_id, other_user_id)

    assert response.status_code == 404
    assert payment_statuses(shop.cart_id) == []


@pytest.mark.parametrize("status", ["checked_out", "abandoned"])
def test_only_an_active_cart_can_be_paid(client, shop, status):
    run_sql("UPDATE carts SET status = :status WHERE id = :id", status=status, id=shop.cart_id)

    response = pay(client, shop.cart_id, shop.user_id)

    assert response.status_code == 409
    assert response.get_json()["message"] == f"Cart is {status} and cannot be paid."


def test_empty_cart_cannot_be_paid(client, shop):
    run_sql("DELETE FROM cart_items WHERE cart_id = :id", id=shop.cart_id)

    response = pay(client, shop.cart_id, shop.user_id)

    assert response.status_code == 422
    assert payment_statuses(shop.cart_id) == []


def test_user_without_a_default_card_cannot_pay(client, shop):
    run_sql("UPDATE user_payment_methods SET is_default = FALSE WHERE id = :id", id=shop.payment_method_id)

    response = pay(client, shop.cart_id, shop.user_id)

    assert response.status_code == 422
    assert response.get_json()["message"] == "User has no default payment method."
