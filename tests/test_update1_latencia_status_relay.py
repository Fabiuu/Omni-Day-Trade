"""Item 13 rev4 (fase A, ordem 03/12): latencia no status do relay.

Trava o contrato: (1) p50/p95 por etapa + total sinal->preenchimento
com dados sinteticos; (2) alerta quando p95 do total passa da constante
nomeada; (3) so DEMO e so bought/settled (origem separada, item A);
(4) db ausente/falha = None, nunca derruba; (5) cache de 60 s;
(6) chave aditiva em montar_status (None sem db_path).
"""
import sqlite3

import engine.application.forex_demo_relay as relay

_DDL = """
CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT,
 symbol TEXT NOT NULL, epoch INTEGER NOT NULL, regime TEXT NOT NULL,
 indicators TEXT NOT NULL, conta TEXT NOT NULL DEFAULT 'DEMO');
CREATE TABLE decisions(id INTEGER PRIMARY KEY AUTOINCREMENT,
 signal_id INTEGER NOT NULL, direction TEXT NOT NULL, payout REAL NOT NULL,
 duration_s INTEGER NOT NULL, approved INTEGER NOT NULL, stake REAL NOT NULL,
 reasons TEXT NOT NULL, conta TEXT NOT NULL DEFAULT 'DEMO');
CREATE TABLE orders(id INTEGER PRIMARY KEY AUTOINCREMENT,
 decision_id INTEGER NOT NULL, contract_id INTEGER, buy_price REAL NOT NULL,
 epoch_open INTEGER NOT NULL, duration_s INTEGER NOT NULL,
 status TEXT NOT NULL DEFAULT 'open');
CREATE TABLE order_intents(idempotency_key TEXT PRIMARY KEY,
 scope TEXT NOT NULL, decision_id INTEGER NOT NULL, proposal_id TEXT NOT NULL,
 ask_price REAL NOT NULL, created_ms INTEGER NOT NULL, state TEXT NOT NULL,
 contract_id INTEGER, order_id INTEGER, settle_profit TEXT,
 settle_status TEXT, settle_epoch INTEGER, settle_digest TEXT);
"""


def _db(tmp_path, ops):
    """ops: (signal_epoch, intent_ms, fill_epoch, ask, buy, conta, state,
    com_contrato)."""
    p = tmp_path / 'lat.sqlite'
    conn = sqlite3.connect(str(p))
    conn.executescript(_DDL)
    for i, (sig, intent_ms, fill, ask, buy, conta, state,
            com_contrato) in enumerate(ops):
        conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators,"
                     "conta) VALUES('frxEURUSD',?,'lat','{}',?)", (sig, conta))
        sid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute("INSERT INTO decisions(signal_id,direction,payout,"
                     "duration_s,approved,stake,reasons,conta) VALUES"
                     "(?,'CALL',1.9,900,1,1,'[]',?)", (sid, conta))
        did = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        cid = 1000 + i if com_contrato else None
        conn.execute("INSERT INTO order_intents(idempotency_key,scope,"
                     "decision_id,proposal_id,ask_price,created_ms,state,"
                     "contract_id) VALUES(?,?,?,?,?,?,?,?)",
                     ('k%d' % i, 'sc%d' % i, did, 'pr%d' % i, ask, intent_ms,
                      state, cid))
        conn.execute("INSERT INTO orders(decision_id,contract_id,buy_price,"
                     "epoch_open,duration_s,status) VALUES(?,?,?,?,900,'won')",
                     (did, cid, buy, fill))
    conn.commit()
    conn.close()
    return p


def _op(sig, intent_ms, fill, ask=1.0, buy=1.0, conta='DEMO',
        state='settled', com_contrato=True):
    return (sig, intent_ms, fill, ask, buy, conta, state, com_contrato)


def _lat(db_path, agora=100000):
    relay._LAT_CACHE.clear()
    return relay._latencia_cache(db_path, agora)


def test_p50_p95_por_etapa_e_total(tmp_path):
    ops = [_op(1000 + i * 100, (1000 + i * 100) * 1000 + 1500,
               1000 + i * 100 + 3) for i in range(4)]
    out = _lat(str(_db(tmp_path, ops)))
    assert out['janela_ops'] == 4
    for k in ('borda_intencao_s', 'intencao_preenchimento_s',
              'slippage_preco'):
        st = out['por_etapa'][k]
        assert st is not None and st['n'] == 4
        assert 'p50' in st and 'p95' in st
    assert out['por_etapa']['borda_intencao_s']['media'] == 1.5
    assert out['por_etapa']['intencao_preenchimento_s']['media'] == 1.5
    # total = fill - signal = 3 s em todas -> p95 = 3 = limite, sem alerta
    assert out['total']['p50'] == 3.0 and out['total']['p95'] == 3.0
    assert out['alerta'] is False
    assert out['alerta_p95_total_s'] == relay.LATENCIA_P95_TOTAL_ALERTA_S
    assert out['conta'] == 'DEMO'


def test_alerta_quando_p95_total_acima_da_constante(tmp_path):
    out = _lat(str(_db(tmp_path, [_op(1000, 1002000, 1006)])))
    assert out['total']['p95'] == 6.0 > relay.LATENCIA_P95_TOTAL_ALERTA_S
    assert out['alerta'] is True


def test_so_demo_compradas_e_par_por_contrato(tmp_path):
    ops = [
        _op(1000, 1001500, 1003),                          # entra
        _op(2000, 2001500, 2003, conta='REAL'),            # fora: REAL
        _op(3000, 3001500, 3003, state='intent'),          # fora: nao comprou
        _op(4000, 4001500, 4003, state='resolved_no_buy'),  # fora
        _op(5000, 5001500, 5003, com_contrato=False),      # fora: sem par
    ]
    out = _lat(str(_db(tmp_path, ops)))
    assert out['janela_ops'] == 1
    assert out['total']['p50'] == 3.0


def test_db_ausente_none_e_falha_contada_nao_derruba(tmp_path):
    assert _lat(None) is None
    # caminho inexistente: falha de leitura = None, sem excecao
    assert _lat(str(tmp_path / 'nao-existe.sqlite')) is None


def test_cache_60s_devolve_mesmo_resultado(tmp_path):
    db = _db(tmp_path, [_op(1000, 1001500, 1003)])
    relay._LAT_CACHE.clear()
    a = relay._latencia_cache(str(db), 100000)
    db.unlink()  # some o banco: dentro do cache o resultado se mantem
    b = relay._latencia_cache(str(db), 100030)
    assert b == a
    relay._LAT_CACHE.clear()
    assert relay._latencia_cache(str(db), 100030) is None


def test_unidades_ms_vs_s_sem_conversao_errada(tmp_path):
    # Condicao registrada 03/12: created_ms e MILISSEGUNDOS; signals.epoch
    # e epoch_open sao SEGUNDOS. A divisao por 1000 acontece UMA vez,
    # dentro do modulo: 0,5 s de borda->intencao e 1,5 s de
    # intencao->preenchimento sao medidos como segundos, nao como
    # 1000500 nem 1500. Epochs em segundos inteiros = p50 abaixo de
    # ~1 s impreciso (documentado no relay); a fracao visivel aqui vem
    # da precisao de ms da intencao.
    out = _lat(str(_db(tmp_path, [_op(1000, 1000500, 1002)])))
    assert out['por_etapa']['borda_intencao_s']['p50'] == 0.5
    assert out['por_etapa']['intencao_preenchimento_s']['p50'] == 1.5
    assert out['total']['p50'] == 2.0


def test_montar_status_tem_chave_aditiva(tmp_path):
    relay._LAT_CACHE.clear()
    st = relay.montar_status(tmp_path / 'work', db_path=None)
    assert 'latencia' in st and st['latencia'] is None
    db = _db(tmp_path, [_op(1000, 1001500, 1003)])
    relay._LAT_CACHE.clear()
    st = relay.montar_status(tmp_path / 'work', db_path=str(db))
    assert st['latencia'] is not None
    assert st['latencia']['janela_ops'] == 1


class _Resp:
    def __init__(self, dados, status_code=200):
        self._dados = dados
        self.status_code = status_code

    def json(self):
        return self._dados


class _HttpSemColunaLatencia:
    """Base SEM a coluna latencia (migration ainda nao aplicada): todo
    post de odt_status que carrega a chave falha com PGRST204, como o
    PostgREST responde de verdade."""

    def __init__(self, **kw):
        self.posts = []
        self._ultimo = None
        self.tem_coluna = False  # vira True quando a migration e aplicada
        self.coluna = kw.get('coluna', 'latencia')

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        self.posts.append((url, dict(json)))
        if url.endswith('odt_status'):
            if self.coluna in json and not self.tem_coluna:
                return _Resp({'code': 'PGRST204',
                              'message': f"Could not find the '{self.coluna}' "
                                         "column of 'odt_status' in the "
                                         "schema cache"}, status_code=400)
            self._ultimo = json.get('ts_epoch')
        return _Resp({}, status_code=201)

    async def patch(self, url, headers=None, json=None):
        return _Resp({})

    async def get(self, url, headers=None):
        if 'select=ts_epoch' in url:
            return _Resp([{'ts_epoch': self._ultimo}])
        return _Resp([])


def test_status_sobrevive_sem_coluna_latencia(tmp_path, monkeypatch):
    _assert_status_sobrevive_sem_coluna(tmp_path, monkeypatch, 'latencia')


def test_status_sobrevive_sem_coluna_halt_details(tmp_path, monkeypatch):
    _assert_status_sobrevive_sem_coluna(tmp_path, monkeypatch, 'halt_details')


def _assert_status_sobrevive_sem_coluna(tmp_path, monkeypatch, coluna):
    """Condicao registrada 03/12: build novo ANTES da migration - a base
    responde PGRST204 para a chave latencia; o relay refaz o upsert SEM a
    chave, lembra nos offsets e o status NUNCA para de fluir (padrao da
    coluna profit)."""
    import asyncio
    http = _HttpSemColunaLatencia(coluna=coluna)
    if coluna == 'halt_details':
        (tmp_path / 'HALT_SISTEMA').write_text('{"motivo":"rate_limited"}')
    env = {'ODT_RELAY_ENABLED': '1', 'SUPABASE_URL': 'https://x.supabase.co',
           'SUPABASE_RELAY_KEY': 'k', 'ODT_RELAY_HMAC_SECRET': 's' * 64}
    stop = {'stop': False}
    ciclos = {'n': 0}
    fallbacks = []
    monkeypatch.setattr(relay, '_conta_fallback',
                        lambda componente, exc=None: fallbacks.append(
                            componente))

    async def dormir(_s):
        ciclos['n'] += 1
        if ciclos['n'] >= 2:
            stop['stop'] = True

    out = asyncio.run(relay.relay_loop(
        tmp_path, stop, env=env, sleep=dormir,
        agora=lambda: 1000.0, http_factory=lambda **kw: http))
    assert out == 'stopped'
    posts = [j for u, j in http.posts if u.endswith('odt_status')]
    assert len(posts) == 3
    assert coluna in posts[0]
    assert all(coluna not in j for j in posts[1:])
    assert fallbacks == [coluna + '_sem_coluna']
    if coluna == 'halt_details':
        assert posts[0][coluna] is None
        assert all(j['estado_robo'] == 'halt' and j['halt_reason'] == 'rate_limited'
                   for j in posts)
        assert http._ultimo == 1000.0


def test_latencia_sem_coluna_retenta_apos_uma_hora_e_volta(tmp_path):
    """Ajuste da ordem registrada 03/12: a omissao da chave NAO e eterna.
    Passada ~1h (LATENCIA_SEM_COLUNA_RETRY_S) o relay tenta de novo com a
    chave; se a migration ja foi aplicada, o status volta a carrega-la e o
    marcador some dos offsets."""
    import asyncio
    http = _HttpSemColunaLatencia()
    env = {'ODT_RELAY_ENABLED': '1', 'SUPABASE_URL': 'https://x.supabase.co',
           'SUPABASE_RELAY_KEY': 'k', 'ODT_RELAY_HMAC_SECRET': 's' * 64}
    stop = {'stop': False}
    relogio = {'t': 1000.0}
    ciclos = {'n': 0}

    async def dormir(_s):
        ciclos['n'] += 1
        if ciclos['n'] == 2:
            # ~1h depois: migration aplicada entre um ciclo e outro.
            relogio['t'] += relay.LATENCIA_SEM_COLUNA_RETRY_S + 1
            http.tem_coluna = True
        if ciclos['n'] >= 4:
            stop['stop'] = True

    out = asyncio.run(relay.relay_loop(
        tmp_path, stop, env=env, sleep=dormir,
        agora=lambda: relogio['t'], http_factory=lambda **kw: http))
    assert out == 'stopped'
    posts = [j for u, j in http.posts if u.endswith('odt_status')]
    # c1: com chave (400) + retry sem (201); c2 (<1h): sem chave (201);
    # c3 (>=1h, migration aplicada): com chave (201), recupera;
    # c4: com chave (201).
    assert [('latencia' in j) for j in posts] == [
        True, False, False, True, True]
    assert relay.carregar_offsets(tmp_path).get(
        'latencia_sem_coluna') is None
