import uuid
from dataclasses import dataclass
from decimal import Decimal

DECLINED_TOKEN_PREFIX = "tok_decline"


@dataclass(frozen=True)
class ChargeResult:
    succeeded: bool
    transaction_id: str | None = None
    failure_reason: str | None = None


def charge(provider_token: str, amount: Decimal, currency: str, idempotency_key: str) -> ChargeResult:
    if provider_token.startswith(DECLINED_TOKEN_PREFIX):
        return ChargeResult(succeeded=False, failure_reason="card_declined")
    return ChargeResult(succeeded=True, transaction_id=f"mock_txn_{uuid.uuid4().hex}")
