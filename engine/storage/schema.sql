-- Esquema do banco SQLite do motor. Completo: novas tabelas só via nova tarefa.
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS ticks (
    symbol      TEXT    NOT NULL,
    epoch       INTEGER NOT NULL,
    quote       REAL    NOT NULL,
    pip_size    REAL,
    received_ms INTEGER NOT NULL,
    PRIMARY KEY (symbol, epoch)
);
CREATE INDEX IF NOT EXISTS idx_ticks_symbol_epoch ON ticks (symbol, epoch);

CREATE TABLE IF NOT EXISTS candles (
    symbol        TEXT    NOT NULL,
    granularity_s INTEGER NOT NULL,
    epoch         INTEGER NOT NULL,
    open          REAL NOT NULL,
    high          REAL NOT NULL,
    low           REAL NOT NULL,
    close         REAL NOT NULL,
    PRIMARY KEY (symbol, granularity_s, epoch)
);

CREATE TABLE IF NOT EXISTS stats_regime_hour (
    symbol TEXT NOT NULL, regime TEXT NOT NULL, hour_utc INTEGER NOT NULL,
    samples INTEGER NOT NULL, wins INTEGER NOT NULL,
    PRIMARY KEY (symbol, regime, hour_utc)
);

CREATE TABLE IF NOT EXISTS econ_events (
    release_date INTEGER NOT NULL,
    currency     TEXT    NOT NULL,
    event_name   TEXT    NOT NULL,
    impact       INTEGER NOT NULL,
    forecast     TEXT DEFAULT '',
    previous     TEXT DEFAULT '',
    actual       TEXT DEFAULT '',
    PRIMARY KEY (release_date, currency, event_name)
);

CREATE TABLE IF NOT EXISTS signals (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol     TEXT NOT NULL,
    epoch      INTEGER NOT NULL,
    regime     TEXT NOT NULL,
    indicators TEXT NOT NULL,  -- JSON do dict de indicadores
    conta      TEXT NOT NULL DEFAULT 'DEMO' CHECK (conta IN ('DEMO','REAL'))
);

CREATE TABLE IF NOT EXISTS votes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id   INTEGER NOT NULL REFERENCES signals(id),
    agent_name  TEXT NOT NULL,
    approve     INTEGER NOT NULL,  -- 0/1
    confidence  REAL NOT NULL,
    rationale   TEXT NOT NULL,
    conta       TEXT NOT NULL DEFAULT 'DEMO' CHECK (conta IN ('DEMO','REAL'))
);

CREATE TABLE IF NOT EXISTS decisions (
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

CREATE TABLE IF NOT EXISTS orders (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id   INTEGER NOT NULL REFERENCES decisions(id),
    contract_id   INTEGER,
    buy_price     REAL NOT NULL,
    epoch_open    INTEGER NOT NULL,
    duration_s    INTEGER NOT NULL,
    status        TEXT NOT NULL DEFAULT 'open'  -- open, won, lost, sold, error
);

CREATE TABLE IF NOT EXISTS agent_scores (
    agent_name TEXT NOT NULL,
    regime     TEXT NOT NULL,
    wins       INTEGER NOT NULL DEFAULT 0,
    losses     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (agent_name, regime)
);

CREATE TABLE IF NOT EXISTS journal (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      INTEGER NOT NULL,  -- time.time_ns() // 1_000_000
    kind    TEXT NOT NULL,     -- ex.: 'signal', 'vote', 'veto', 'order', 'result', 'error'
    payload TEXT NOT NULL      -- JSON
);

-- Indices parciais aditivos (latencia do /forex/status, decisão registrada):
-- a projecao read-only consulta esses 3 kinds em ordem de id DESC; sem
-- indice o custo cresce com a esparsidade deles no journal. Parciais por
-- igualdade (um por kind) para nao mudar o plano de outras consultas:
-- um indice cobrindo (kind,id) faria SELECTs sem ORDER BY sairem da
-- ordem de insercao (plano SCAN via indice).
CREATE INDEX IF NOT EXISTS idx_journal_fdec ON journal(id) WHERE kind='forex_directional_decision';
CREATE INDEX IF NOT EXISTS idx_journal_fread ON journal(id) WHERE kind='forex_context_readings';
CREATE INDEX IF NOT EXISTS idx_journal_fhold ON journal(id) WHERE kind='forex_directional_hold';

CREATE TABLE IF NOT EXISTS engine_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- Seed inicial: running = 1 (ligado)
INSERT OR IGNORE INTO engine_state (key, value) VALUES ('running', '1');
-- Epoch de corte (sinais com id <= valor = legado em quarentena). Banco novo = 0;
-- banco antigo e migrado por engine.ops.cut_epoch.ensure_cut_epoch ANTES deste seed.
INSERT OR IGNORE INTO engine_state (key, value) VALUES ('cut_epoch_signal_id', '0');
