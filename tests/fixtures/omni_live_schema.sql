-- Schema vivo do omni.db (PC de produção), extraido 2026-12-02 (so DDL via sqlite_master, sem dados).
-- Fonte de verdade para fixtures: teste que ler coluna/tabela errada quebra na hora.
-- Regenerar com: SELECT sql FROM sqlite_master WHERE sql IS NOT NULL (somente leitura).
-- Ordem: tabelas, views, indices, triggers (executavel num banco limpo).
CREATE TABLE agent_scores (
    agent_name TEXT NOT NULL,
    regime     TEXT NOT NULL,
    wins       INTEGER NOT NULL DEFAULT 0,
    losses     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (agent_name, regime)
);
CREATE TABLE candles (
    symbol        TEXT    NOT NULL,
    granularity_s INTEGER NOT NULL,
    epoch         INTEGER NOT NULL,
    open          REAL NOT NULL,
    high          REAL NOT NULL,
    low           REAL NOT NULL,
    close         REAL NOT NULL,
    PRIMARY KEY (symbol, granularity_s, epoch)
);
CREATE TABLE decisions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id  INTEGER NOT NULL REFERENCES signals(id),
    direction  TEXT NOT NULL,
    payout     REAL NOT NULL,
    duration_s INTEGER NOT NULL,
    approved   INTEGER NOT NULL,
    stake      REAL NOT NULL,
    reasons    TEXT NOT NULL,  -- JSON da lista de motivos
    conta      TEXT NOT NULL DEFAULT 'DEMO' CHECK (conta IN ('DEMO','REAL'))
);
CREATE TABLE econ_events (
    release_date INTEGER NOT NULL,
    currency     TEXT    NOT NULL,
    event_name   TEXT    NOT NULL,
    impact       INTEGER NOT NULL,
    forecast     TEXT DEFAULT '',
    previous     TEXT DEFAULT '',
    actual       TEXT DEFAULT '',
    PRIMARY KEY (release_date, currency, event_name)
);
CREATE TABLE engine_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE forex_control(session_id TEXT PRIMARY KEY,utc_day INTEGER NOT NULL,kill INTEGER NOT NULL CHECK(kill IN(0,1)),loss_latched INTEGER NOT NULL CHECK(loss_latched IN(0,1)));
CREATE TABLE forex_demo_json_ack (
    intent_key TEXT PRIMARY KEY, settlement_digest TEXT NOT NULL,
    operation_id TEXT NOT NULL UNIQUE, record_digest TEXT NOT NULL);
CREATE TABLE forex_demo_terminal_outbox (
    intent_key TEXT PRIMARY KEY, contract_id INTEGER NOT NULL UNIQUE,
    settlement_digest TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE forex_risk_ready(account_binding TEXT PRIMARY KEY);
CREATE TABLE forex_risk_sessions(
    account_binding TEXT PRIMARY KEY,
    control_session_id TEXT NOT NULL UNIQUE,
    session_start_ms INTEGER NOT NULL,
    pair_scopes_json TEXT NOT NULL);
CREATE TABLE forex_streak_events(session_id TEXT NOT NULL,event_id TEXT NOT NULL,symbol TEXT NOT NULL,settled_ms INTEGER NOT NULL,profit TEXT NOT NULL,ordinal INTEGER NOT NULL,PRIMARY KEY(session_id,event_id),UNIQUE(session_id,ordinal));
CREATE TABLE forex_streak_state(session_id TEXT PRIMARY KEY,streak INTEGER NOT NULL CHECK(streak>=0),pause_until_ms INTEGER NOT NULL CHECK(pause_until_ms>=0));
CREATE TABLE journal (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      INTEGER NOT NULL,  -- time.time_ns() // 1_000_000
    kind    TEXT NOT NULL,     -- ex.: 'signal', 'vote', 'veto', 'order', 'result', 'error'
    payload TEXT NOT NULL      -- JSON
);
CREATE TABLE order_intents (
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
CREATE TABLE orders (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id   INTEGER NOT NULL REFERENCES decisions(id),
    contract_id   INTEGER,
    buy_price     REAL NOT NULL,
    epoch_open    INTEGER NOT NULL,
    duration_s    INTEGER NOT NULL,
    status        TEXT NOT NULL DEFAULT 'open'  -- open, won, lost, sold, error
);
CREATE TABLE signals (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol     TEXT NOT NULL,
    epoch      INTEGER NOT NULL,
    regime     TEXT NOT NULL,
    indicators TEXT NOT NULL,  -- JSON do dict de indicadores
    conta      TEXT NOT NULL DEFAULT 'DEMO' CHECK (conta IN ('DEMO','REAL'))
);
CREATE TABLE stats_regime_hour (
    symbol TEXT NOT NULL, regime TEXT NOT NULL, hour_utc INTEGER NOT NULL,
    samples INTEGER NOT NULL, wins INTEGER NOT NULL,
    PRIMARY KEY (symbol, regime, hour_utc)
);
CREATE TABLE ticks (
    symbol      TEXT    NOT NULL,
    epoch       INTEGER NOT NULL,
    quote       REAL    NOT NULL,
    pip_size    REAL,
    received_ms INTEGER NOT NULL,
    PRIMARY KEY (symbol, epoch)
);
CREATE TABLE votes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id   INTEGER NOT NULL REFERENCES signals(id),
    agent_name  TEXT NOT NULL,
    approve     INTEGER NOT NULL,  -- 0/1
    confidence  REAL NOT NULL,
    rationale   TEXT NOT NULL,
    conta       TEXT NOT NULL DEFAULT 'DEMO' CHECK (conta IN ('DEMO','REAL'))
);
CREATE INDEX idx_journal_fdec ON journal(id) WHERE kind='forex_directional_decision';
CREATE INDEX idx_journal_fhold ON journal(id) WHERE kind='forex_directional_hold';
CREATE INDEX idx_journal_fread ON journal(id) WHERE kind='forex_context_readings';
CREATE INDEX idx_ticks_symbol_epoch ON ticks (symbol, epoch);
CREATE UNIQUE INDEX one_active_intent_per_scope ON order_intents (scope) WHERE state NOT IN ('settled', 'resolved_no_buy');
CREATE TRIGGER forex_demo_json_ack_exige_outbox BEFORE INSERT ON forex_demo_json_ack
    WHEN NOT EXISTS (SELECT 1 FROM forex_demo_terminal_outbox o WHERE o.intent_key=NEW.intent_key
                     AND o.settlement_digest=NEW.settlement_digest)
    BEGIN SELECT RAISE(ABORT,'ack_sem_linha_da_outbox'); END;
CREATE TRIGGER forex_demo_json_ack_imutavel BEFORE UPDATE ON forex_demo_json_ack
    BEGIN SELECT RAISE(ABORT,'ack_imutavel'); END;
CREATE TRIGGER forex_demo_outbox_nao_apaga_com_ack BEFORE DELETE ON forex_demo_terminal_outbox
    WHEN EXISTS (SELECT 1 FROM forex_demo_json_ack a WHERE a.intent_key=OLD.intent_key)
    BEGIN SELECT RAISE(ABORT,'outbox_com_ack_nao_apaga'); END;
