import uuid

from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError

from shop import payment_provider
from shop.cart_totals import calculate_cart_total
from shop.db import db
from shop.models import Cart, CartStatus, Payment, PaymentStatus, UserPaymentMethod

ONE_ACTIVE_PAYMENT_PER_CART = "uq_payments_one_active_per_cart"
ALREADY_STARTED_MESSAGE = "Cart already has a pending or succeeded payment."


class PaymentError(Exception):
    pass


class CartNotFound(PaymentError):
    pass


class CartNotPayable(PaymentError):
    pass


class PaymentAlreadyStarted(PaymentError):
    pass


class NothingToPay(PaymentError):
    pass


class NoPaymentMethod(PaymentError):
    pass


def start_payment(cart_id: uuid.UUID, user_id: uuid.UUID) -> Payment:
    cart = _lock_cart(cart_id, user_id)
    if cart.status != CartStatus.ACTIVE:
        raise CartNotPayable(f"Cart is {cart.status} and cannot be paid.")
    if _has_active_payment(cart_id):
        raise PaymentAlreadyStarted(ALREADY_STARTED_MESSAGE)

    payment_method = _find_default_payment_method(user_id)
    total = calculate_cart_total(cart_id)
    if total.amount <= 0:
        raise NothingToPay("Cart total must be greater than zero.")

    payment = Payment(
        cart_id=cart_id,
        payment_method_id=payment_method.id,
        amount=total.amount,
        currency=total.currency,
    )
    _save_pending(payment)

    result = payment_provider.charge(
        provider_token=payment_method.provider_token,
        amount=payment.amount,
        currency=payment.currency,
        idempotency_key=str(payment.id),
    )
    if result.succeeded:
        payment.status = PaymentStatus.SUCCEEDED
        payment.provider_transaction_id = result.transaction_id
        cart.status = CartStatus.CHECKED_OUT
    else:
        payment.status = PaymentStatus.FAILED
        payment.failure_reason = result.failure_reason
    db.session.commit()
    return payment


def _lock_cart(cart_id: uuid.UUID, user_id: uuid.UUID) -> Cart:
    cart = db.session.execute(
        select(Cart).where(Cart.id == cart_id, Cart.user_id == user_id).with_for_update()
    ).scalar_one_or_none()
    if cart is None:
        raise CartNotFound("Cart not found.")
    return cart


def _has_active_payment(cart_id: uuid.UUID) -> bool:
    return db.session.scalar(
        select(
            exists().where(
                Payment.cart_id == cart_id,
                Payment.status.in_([PaymentStatus.PENDING, PaymentStatus.SUCCEEDED]),
            )
        )
    )


def _find_default_payment_method(user_id: uuid.UUID) -> UserPaymentMethod:
    payment_method = db.session.execute(
        select(UserPaymentMethod)
        .where(UserPaymentMethod.user_id == user_id, UserPaymentMethod.is_default)
        .order_by(UserPaymentMethod.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if payment_method is None:
        raise NoPaymentMethod("User has no default payment method.")
    return payment_method


def _save_pending(payment: Payment) -> None:
    db.session.add(payment)
    try:
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        if error.orig.diag.constraint_name == ONE_ACTIVE_PAYMENT_PER_CART:
            raise PaymentAlreadyStarted(ALREADY_STARTED_MESSAGE) from error
        raise
