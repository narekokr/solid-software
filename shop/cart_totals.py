import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select

from shop.db import db
from shop.models import CartItem, Product

DEFAULT_CURRENCY = "USD"


@dataclass(frozen=True)
class CartTotal:
    amount: Decimal
    currency: str


def calculate_cart_total(cart_id: uuid.UUID) -> CartTotal:
    row = db.session.execute(
        select(func.sum(CartItem.quantity * CartItem.unit_price), Product.currency)
        .join(Product, Product.id == CartItem.product_id)
        .where(CartItem.cart_id == cart_id)
        .group_by(Product.currency)
    ).one_or_none()

    if row is None:
        return CartTotal(amount=Decimal("0.00"), currency=DEFAULT_CURRENCY)
    amount, currency = row
    return CartTotal(amount=amount, currency=currency)
