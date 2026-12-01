-- F16v5: intenção de compra gravada ANTES do buy. Arquivo NOVO (não mexe em schema.sql).
-- Aplicado por install_intent_schema(conn) na partida; o texto TEM de coincidir com
-- INTENT_TABLE_SQL/INTENT_INDEX_SQL do executor (um teste confere). Se o B preferir,
-- pode colar este conteúdo no fim de schema.sql e chamar connect() normalmente.
CREATE TABLE IF NOT EXISTS order_intents (
    idempotency_key TEXT PRIMARY KEY,
    scope           TEXT NOT NULL,
    decision_id     INTEGER NOT NULL,
    proposal_id     TEXT NOT NULL,
    ask_price       REAL NOT NULL,
    created_ms      INTEGER NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('intent', 'unknown',
        'bought_unrecorded', 'bought', 'settled', 'resolved_no_buy')),
    contract_id     INTEGER,
    order_id        INTEGER,
    settle_profit   TEXT,
    settle_status   TEXT,
    settle_epoch    INTEGER,
    settle_digest   TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_intent_per_scope ON order_intents (scope) WHERE state NOT IN ('settled', 'resolved_no_buy');
