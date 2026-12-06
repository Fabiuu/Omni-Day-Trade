"""Item 16 (fase 2): montar_status publica a chave aditiva
'exposicao_moeda' (mapa {moeda: exposicao liquida} das abertas DEMO)
quando recebe db_path; None quando nao recebe (instalado antigo) ou a
leitura falha. A UI nao mostra a secao sem a chave, nunca inventa numero.
"""
from engine.application import forex_demo_relay as relay
from tests.helpers.db_real import abre_db_real

_seq = iter(range(1, 1000))


def _db(tmp_path, contratos):
    """Cria sqlite tmp com o schema real e as ordens dadas."""
    db_path = tmp_path / f"test_{next(_seq)}.db"
    conn = abre_db_real(db_path)
    cursor = conn.cursor()
    for n, contrato in enumerate(contratos, start=1):
        cursor.execute(
            "INSERT INTO order_intents (idempotency_key, scope, decision_id,"
            " proposal_id, ask_price, created_ms, state, contract_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (f"k{n}", f"scope-{n}", contrato.get('decision_id', 0), 'p',
             1.0, 1701388800000, contrato['state'],
             contrato['contract_id']))
        if 'decision_id' in contrato:
            cursor.execute(
                "INSERT INTO decisions (id, signal_id, direction, payout,"
                " duration_s, approved, stake, reasons, conta)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (contrato['decision_id'], contrato.get('signal_id'),
                 contrato['direction'], 0.8, 60, 1, 1, '[]',
                 contrato['conta']))
        if 'signal_id' in contrato:
            cursor.execute(
                "INSERT INTO signals (id, symbol, epoch, regime, indicators,"
                " conta) VALUES (?, ?, ?, ?, ?, ?)",
                (contrato['signal_id'], contrato['symbol'], 1701388800000,
                 'test', '{}', contrato['conta']))
    conn.commit()
    conn.close()
    return str(db_path)


def test_status_com_db_publica_exposicao(tmp_path):
    relay._ACERTO_CACHE.clear()
    db = _db(tmp_path, [{
        'contract_id': 1, 'state': 'bought', 'decision_id': 1,
        'signal_id': 1, 'symbol': 'frxEURUSD', 'direction': 'CALL',
        'conta': 'DEMO'}])
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0,
                             db_path=str(db))
    assert st['exposicao_moeda'] == {'EUR': 1, 'USD': -1}


def test_status_com_db_sem_abertas_publica_mapa_vazio(tmp_path):
    relay._ACERTO_CACHE.clear()
    db = _db(tmp_path, [])
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0,
                             db_path=str(db))
    assert st['exposicao_moeda'] == {}


def test_status_sem_db_exposicao_none(tmp_path):
    relay._ACERTO_CACHE.clear()
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0)
    assert st['exposicao_moeda'] is None


def test_status_db_ruim_exposicao_none_sem_derrubar(tmp_path):
    relay._ACERTO_CACHE.clear()
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0,
                             db_path=str(tmp_path / 'nao.sqlite'))
    assert st['exposicao_moeda'] is None
    assert st['ts_epoch'] == 1795411200  # status segue montado


class _Resp:
    def __init__(self, dados, status_code=200):
        self._dados = dados
        self.status_code = status_code

    def json(self):
        return self._dados


class _HttpSemColunaExposicao:
    """Base SEM a coluna exposicao_moeda (migration ainda nao aplicada):
    todo post de odt_status que carrega a chave falha com PGRST204, como
    o PostgREST responde de verdade. A coluna latencia existe (isola o
    caminho da chave nova)."""

    def __init__(self, **kw):
        self.posts = []
        self._ultimo = None
        self.tem_coluna = False  # vira True quando a migration e aplicada

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        self.posts.append((url, dict(json)))
        if url.endswith('odt_status'):
            if 'exposicao_moeda' in json and not self.tem_coluna:
                return _Resp({'code': 'PGRST204',
                              'message': "Could not find the "
                                         "'exposicao_moeda' column of "
                                         "'odt_status' in the schema "
                                         "cache"}, status_code=400)
            self._ultimo = json.get('ts_epoch')
        return _Resp({}, status_code=201)

    async def patch(self, url, headers=None, json=None):
        return _Resp({})

    async def get(self, url, headers=None):
        if 'select=ts_epoch' in url:
            return _Resp([{'ts_epoch': self._ultimo}])
        return _Resp([])


def test_status_sobrevive_sem_coluna_exposicao_moeda(tmp_path, monkeypatch):
    """Build novo ANTES da migration - a base responde PGRST204 para a
    chave exposicao_moeda; o relay refaz o upsert SEM a chave, lembra
    nos offsets e o status NUNCA para de fluir (mesmo padrao da latencia)."""
    import asyncio
    http = _HttpSemColunaExposicao()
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
    assert 'exposicao_moeda' in posts[0]
    assert all('exposicao_moeda' not in j for j in posts[1:])
    assert fallbacks == ['exposicao_moeda_sem_coluna']


def test_exposicao_sem_coluna_retenta_apos_uma_hora_e_volta(tmp_path):
    """A omissao da chave NAO e eterna. Passada ~1h o relay tenta de novo
    com a chave; se a migration ja foi aplicada, o status volta a
    carrega-la e o marcador some dos offsets."""
    import asyncio
    http = _HttpSemColunaExposicao()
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
    assert [('exposicao_moeda' in j) for j in posts] == [
        True, False, False, True, True]
    assert relay.carregar_offsets(tmp_path).get(
        'exposicao_moeda_sem_coluna') is None
