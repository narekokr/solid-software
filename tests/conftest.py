import os
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from shop import create_app
from shop.db import db

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg2://shop:shop@localhost:5433/shop_test"
)
MIGRATIONS = sorted((Path(__file__).parent.parent / "migrations").glob("*.sql"))
TABLES = "payments, user_payment_methods, cart_items, carts, products, users"


def run_sql(sql: str, **params):
    result = db.session.execute(text(sql), params)
    db.session.commit()
    return result


@pytest.fixture(scope="session")
def app():
    engine = create_engine(TEST_DATABASE_URL)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        for migration in MIGRATIONS:
            connection.exec_driver_sql(migration.read_text())
    engine.dispose()
    return create_app(TEST_DATABASE_URL)


@pytest.fixture(autouse=True)
def clean_database(app):
    with app.app_context():
        run_sql(f"TRUNCATE {TABLES} CASCADE")
        yield


@pytest.fixture
def client(app):
    return app.test_client()


@dataclass(frozen=True)
class ShopData:
    user_id: uuid.UUID
    cart_id: uuid.UUID
    payment_method_id: uuid.UUID


@pytest.fixture
def shop() -> ShopData:
    # Cart total: 1 x 45.00 + 2 x 12.50 = 70.00 USD
    user_id, cart_id, payment_method_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    kettle_id, mug_id = uuid.uuid4(), uuid.uuid4()

    run_sql("INSERT INTO users (id, email, name) VALUES (:id, 'alice@example.com', 'Alice')", id=user_id)
    run_sql(
        "INSERT INTO products (id, name, price, currency, stock_quantity) VALUES "
        "(:kettle, 'Blue Kettle', 45.00, 'USD', 10), (:mug, 'Ceramic Mug', 12.50, 'USD', 100)",
        kettle=kettle_id,
        mug=mug_id,
    )
    run_sql("INSERT INTO carts (id, user_id) VALUES (:id, :user_id)", id=cart_id, user_id=user_id)
    run_sql(
        "INSERT INTO cart_items (cart_id, product_id, quantity, unit_price) VALUES "
        "(:cart_id, :kettle, 1, 45.00), (:cart_id, :mug, 2, 12.50)",
        cart_id=cart_id,
        kettle=kettle_id,
        mug=mug_id,
    )
    run_sql(
        "INSERT INTO user_payment_methods (id, user_id, provider_token, last_four, is_default) "
        "VALUES (:id, :user_id, 'tok_test_visa', '4242', TRUE)",
        id=payment_method_id,
        user_id=user_id,
    )
    return ShopData(user_id=user_id, cart_id=cart_id, payment_method_id=payment_method_id)
