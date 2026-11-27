-- One row per attempt to charge a card for a cart.

CREATE TABLE payments (
    id                      UUID           PRIMARY KEY DEFAULT gen_random_uuid(),
    cart_id                 UUID           NOT NULL REFERENCES carts(id),
    payment_method_id       UUID           NOT NULL REFERENCES user_payment_methods(id),
    amount                  NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    currency                CHAR(3)        NOT NULL,
    status                  TEXT           NOT NULL DEFAULT 'pending'
                                           CHECK (status IN ('pending', 'succeeded', 'failed')),
    provider_transaction_id TEXT           UNIQUE,
    failure_reason          TEXT,
    created_at              TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ    NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_payments_succeeded_has_transaction
        CHECK (status <> 'succeeded' OR provider_transaction_id IS NOT NULL),
    CONSTRAINT chk_payments_failed_has_reason
        CHECK (status <> 'failed' OR failure_reason IS NOT NULL)
);

CREATE INDEX idx_payments_cart_id ON payments(cart_id);

CREATE UNIQUE INDEX uq_payments_one_active_per_cart
    ON payments(cart_id)
    WHERE status IN ('pending', 'succeeded');
