import uuid
from http import HTTPStatus

from flask import Blueprint, jsonify, request

from shop.models import PaymentStatus
from shop.payment_service import (
    CartNotFound,
    CartNotPayable,
    NoPaymentMethod,
    NothingToPay,
    PaymentAlreadyStarted,
    PaymentError,
    start_payment,
)

USER_ID_HEADER = "X-User-Id"

ERROR_STATUSES = {
    CartNotFound: HTTPStatus.NOT_FOUND,
    CartNotPayable: HTTPStatus.CONFLICT,
    PaymentAlreadyStarted: HTTPStatus.CONFLICT,
    NothingToPay: HTTPStatus.UNPROCESSABLE_ENTITY,
    NoPaymentMethod: HTTPStatus.UNPROCESSABLE_ENTITY,
}

payments_api = Blueprint("payments", __name__)


@payments_api.post("/carts/<uuid:cart_id>/payments")
def create_payment(cart_id: uuid.UUID):
    user_id = _authenticated_user_id()
    if user_id is None:
        return _error_response(HTTPStatus.UNAUTHORIZED, f"A valid {USER_ID_HEADER} header is required.")

    payment = start_payment(cart_id=cart_id, user_id=user_id)

    status = HTTPStatus.CREATED if payment.status == PaymentStatus.SUCCEEDED else HTTPStatus.PAYMENT_REQUIRED
    return jsonify(payment.to_dict()), status


@payments_api.errorhandler(PaymentError)
def handle_payment_error(error: PaymentError):
    return _error_response(ERROR_STATUSES[type(error)], str(error))


def _authenticated_user_id() -> uuid.UUID | None:
    try:
        return uuid.UUID(request.headers.get(USER_ID_HEADER, ""))
    except ValueError:
        return None


def _error_response(status: HTTPStatus, message: str):
    return jsonify({"error": status.phrase, "message": message}), status
