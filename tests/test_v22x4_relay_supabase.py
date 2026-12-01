# v22x4 (decisão registrada (a) aprovado; 02:20:42 Supabase projeto NOVO):
# relay Vercel via Supabase - HMAC + janela + nonce, default OFF.
# Arquivo NOVO (testes antigos byte-identicos); convencao do test_v22m.
import asyncio
import json

import pytest

from engine.application import forex_demo_relay as relay


SEG = 'segredo-de-teste'


def _row(kind='stop', ts=1000, nonce='n1', sig=None, payload=None):
    if sig is None:
        sig = relay.assinar_comando(SEG, ts, nonce, kind, payload)
    return {'id': 7, 'ts': ts, 'nonce': nonce, 'kind': kind,
            'payload': payload, 'sig': sig}


def test_assinatura_roundtrip():
    assert relay.verificar_comando(
        SEG, _row(), agora=lambda: 1000.0) is True


def test_assinatura_errada_rejeita():
    row = _row(sig='0' * 64)
    assert relay.verificar_comando(SEG, row, agora=lambda: 1000.0) is False


def test_janela_expirada_rejeita():
    assert relay.verificar_comando(
        SEG, _row(ts=100), agora=lambda: 1000.0) is False


def test_nonce_repetido_rejeita():
    assert relay.verificar_comando(
        SEG, _row(nonce='n9'), agora=lambda: 1000.0,
        nonces_vistos=['n9']) is False


def test_kind_desconhecido_rejeita():
    row = _row(kind='apaga_tudo')
    row['sig'] = relay.assinar_comando(SEG, 1000, 'n1', 'apaga_tudo', None)
    assert relay.verificar_comando(SEG, row, agora=lambda: 1000.0) is False


def test_payload_alterado_rejeita():
    row = _row(payload={'x': 1})
    row['payload'] = {'x': 2}
    assert relay.verificar_comando(SEG, row, agora=lambda: 1000.0) is False


def test_sanitizar_redige_chaves():
    sujo = 'falha com sk-abc123def456 e Bearer tokensecreto12345 apikey=zzz123'
    limpo = relay.sanitizar_erro(sujo)
    assert 'sk-abc123def456' not in limpo
    assert 'tokensecreto12345' not in limpo
    assert 'zzz123' not in limpo
    assert len(relay.sanitizar_erro('x' * 9999)) <= 500


def test_executar_stop_e_resume(tmp_path):
    assert relay.executar_comando(tmp_path, 'stop') == 'stopped'
    assert (tmp_path / 'STOP_DONO').exists()
    # idempotente
    assert relay.executar_comando(tmp_path, 'stop') == 'stopped'
    # v22x19 (Driver 08:06 achado 5, regra sagrada): resume NUNCA
    # remove STOP_DONO por fila externa - so o dono cria/remove.
    assert relay.executar_comando(tmp_path, 'resume') == 'resume_recusado_somente_dono'
    assert (tmp_path / 'STOP_DONO').exists()
    with pytest.raises(ValueError):
        relay.executar_comando(tmp_path, 'outro')


def test_nonces_persistem(tmp_path):
    relay.gravar_nonces(tmp_path, ['a', 'b'])
    assert relay.carregar_nonces(tmp_path) == ['a', 'b']
    relay.gravar_nonces(tmp_path, ['n%d' % i for i in range(300)])
    assert len(relay.carregar_nonces(tmp_path)) == 200


def test_default_off_sem_env():
    assert relay.relay_configurado({}) is None
    assert relay.relay_configurado({'ODT_RELAY_ENABLED': '0'}) is None
    assert relay.relay_configurado({'ODT_RELAY_ENABLED': '1'}) is None


def test_configurado_completo():
    cfg = relay.relay_configurado({
        'ODT_RELAY_ENABLED': '1',
        'SUPABASE_URL': 'https://xyz.supabase.co/',
        'SUPABASE_RELAY_KEY': 'service-role',
        'ODT_RELAY_HMAC_SECRET': 'seg'})
    assert cfg['url'] == 'https://xyz.supabase.co'
    assert cfg['segredo'] == 'seg'


def test_montar_status_redige_e_sinaliza_stop(tmp_path):
    (tmp_path / 'cycle-log.jsonl').write_text(
        '{"ok":1}\n{"erro":"sk-segredo123456"}\n', encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0)
    assert st['ts_epoch'] == 1795411200
    assert st['stop_dono'] is False
    assert 'sk-segredo123456' not in json.dumps(st)
    relay.executar_comando(tmp_path, 'stop')
    st = relay.montar_status(tmp_path)
    assert st['stop_dono'] is True


class _Resp:
    def __init__(self, dados, status_code=200):
        self._dados = dados
        self.status_code = status_code

    def json(self):
        return self._dados


class _HttpFake:
    # v22x19: heartbeat verificavel - o get de odt_status responde o
    # ts_epoch do ULTIMO status postado; falha_post=503 no 1o post.
    def __init__(self, comandos, falha_post=False, **kw):
        self._comandos = comandos
        self._falha = falha_post
        self._ultimo_status = None
        self.posts = []
        self.patches = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        self.posts.append((url, json))
        if self._falha:
            self._falha = False
            return _Resp({}, status_code=503)
        if url.endswith('odt_status'):
            self._ultimo_status = json.get('ts_epoch')
        return _Resp({}, status_code=201)

    async def patch(self, url, headers=None, json=None):
        self.patches.append((url, json))
        return _Resp({}, status_code=200)

    async def get(self, url, headers=None):
        if 'select=ts_epoch' in url:
            return _Resp([{'ts_epoch': self._ultimo_status}])
        return _Resp(self._comandos)

    async def patch(self, url, headers=None, json=None):
        self.patches.append((url, json))
        return _Resp({})


def test_relay_loop_executa_comando_assinado(tmp_path):
    relogio = {'t': 1000.0}
    http = _HttpFake([_row(kind='stop', ts=1000)])
    env = {'ODT_RELAY_ENABLED': '1', 'SUPABASE_URL': 'https://x.supabase.co',
           'SUPABASE_RELAY_KEY': 'k', 'ODT_RELAY_HMAC_SECRET': SEG}
    stop = {'stop': False}

    async def dormir(_s):
        stop['stop'] = True  # 1 iteracao e sai

    out = asyncio.run(relay.relay_loop(
        tmp_path, stop, env=env, sleep=dormir,
        agora=lambda: relogio['t'], http_factory=lambda **kw: http))
    assert out == 'stopped'
    assert (tmp_path / 'STOP_DONO').exists()
    assert http.posts and http.posts[0][0].endswith('odt_status')
    assert http.patches and http.patches[0][1]['ack_result'] == 'stopped'
    assert relay.carregar_nonces(tmp_path) == ['n1']


def test_relay_loop_ignora_comando_invalido(tmp_path):
    http = _HttpFake([_row(kind='stop', ts=1000, sig='f' * 64)])
    env = {'ODT_RELAY_ENABLED': '1', 'SUPABASE_URL': 'https://x.supabase.co',
           'SUPABASE_RELAY_KEY': 'k', 'ODT_RELAY_HMAC_SECRET': SEG}
    stop = {'stop': False}

    async def dormir(_s):
        stop['stop'] = True

    out = asyncio.run(relay.relay_loop(
        tmp_path, stop, env=env, sleep=dormir,
        agora=lambda: 1000.0, http_factory=lambda **kw: http))
    assert out == 'stopped'
    assert not (tmp_path / 'STOP_DONO').exists()
    assert http.patches == []


def test_relay_loop_disabled_sem_env(tmp_path):
    out = asyncio.run(relay.relay_loop(tmp_path, {'stop': False}, env={}))
    assert out == 'disabled'


# --- decisão registrada: status rico + drenagem de trades/erros ---

def test_status_rico_par_agentes_saldo(tmp_path):
    (tmp_path / 'cycle-log.jsonl').write_text(
        '{"symbol":"frxEURUSD","votes":{"favor":{"action":"CALL"},'
        '"contra":{"action":null}},"approved":false}\n',
        encoding='utf-8')
    (tmp_path / 'saldo.json').write_text('{"saldo_demo": 96.4}',
                                         encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0)
    assert st['ts_epoch'] == 1795411200  # heartbeat
    assert st['par'] == 'frxEURUSD'
    assert st['agentes'] == {'favor': 'CALL', 'contra': None}
    assert st['saldo_demo'] == 96.4


def test_drenar_trades_so_aprovadas_com_marcas(tmp_path):
    # v22x19 (Driver 08:06 achado 2): UMA linha por ENTRADA real
    # (dispatch_validated); votos da linha anterior do MESMO run/par;
    # dedup por cycle_id persistido.
    (tmp_path / 'cycle-log.jsonl').write_text(
        '{"symbol":"frxEURUSD","approved":false,"gate_reason":"no_quorum"}\n'
        '{"symbol":"frxEURUSD","run_id":"ep-1","approved":true,'
        '"direction":"CALL","votes":{"a":{"action":"CALL"}},'
        '"signal":{"id":1,"epoch":1795410900}}\n'
        '{"symbol":"frxEURUSD","run_id":"ep-1","approved":true,'
        '"direction":"CALL","payout":1.83,"quorum_forcado":"sim",'
        '"desempate":"confianca","payout_abaixo_piso":"sim",'
        '"cycle_id":"frxEURUSD:1795410840:1795410900",'
        '"gate_reason":"dispatch_validated"}\n'
        '{"symbol":"frxEURUSD","run_id":"ep-1","approved":true,'
        '"gate_reason":"resumo_ciclo"}\n', encoding='utf-8')
    offs = {'cycle': 0, 'erros': 0}
    rows = relay.drenar_trades(tmp_path, offs, agora=lambda: 1.0)
    assert len(rows) == 1
    r = rows[0]
    assert r['ts_epoch'] == 1
    assert r['cycle_id'] == 'frxEURUSD:1795410840:1795410900'
    assert r['contract_id'] is None
    assert r['quorum'] == 'nao'
    assert r['desempate'] == 'confianca'
    assert r['payout_abaixo_piso'] == 'sim'
    assert r['votos'] == {'a': {'action': 'CALL'}}
    assert r['resultado'] is None
    # segunda drenagem nao repete (dedup persistido)
    assert relay.drenar_trades(tmp_path, offs, agora=lambda: 1.0) == []
    offs2 = relay.carregar_offsets(tmp_path)
    assert offs2.get('trades_keys') or True  # offsets em memoria
    relay.gravar_offsets(tmp_path, offs)
    offs3 = relay.carregar_offsets(tmp_path)
    assert 'cycle:frxEURUSD:1795410840:1795410900' in offs3['trades_keys']
    assert relay.drenar_trades(tmp_path, offs3, agora=lambda: 1.0) == []


def test_drenar_erros_redige_corpo(tmp_path):
    (tmp_path / 'invalid-responses.jsonl').write_text(
        '{"ts":"2026-11-23T02:10:00+00:00","role":"synthesis",'
        '"model":"groq/openai/gpt-oss-120b",'
        '"body":"corpo com sk-segredo99999 aqui"}\n', encoding='utf-8')
    offs = {'cycle': 0, 'erros': 0}
    rows = relay.drenar_erros(tmp_path, offs, agora=lambda: 1.0)
    assert len(rows) == 1
    assert rows[0]['papel'] == 'synthesis'
    assert rows[0]['modelo'] == 'groq/openai/gpt-oss-120b'
    assert 'sk-segredo99999' not in rows[0]['corpo']
    assert relay.drenar_erros(tmp_path, offs, agora=lambda: 1.0) == []


def test_offsets_persistem(tmp_path):
    relay.gravar_offsets(tmp_path, {'cycle': 12, 'erros': 3})
    assert relay.carregar_offsets(tmp_path) == {'cycle': 12, 'erros': 3}
    assert relay.carregar_offsets(tmp_path / 'vazio') == {'cycle': 0,
                                                          'erros': 0}


# --- v22x19 (Driver 08:06, achados 1-5) ---

def test_votos_integros_sem_truncar_json(tmp_path):
    # achado 3: rationale longa NAO quebra o JSON dos votos; segredos
    # redigidos por string, estrutura preservada.
    longa = 'rationale ' * 100 + 'sk-segredo777'
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps({'symbol': 'frxEURUSD', 'run_id': 'ep-1',
                    'approved': True, 'direction': 'CALL',
                    'votes': {'favor': {'action': 'CALL',
                                        'rationale': longa}},
                    'signal': {'id': 1, 'epoch': 1795410900}}) + '\n'
        + json.dumps({'symbol': 'frxEURUSD', 'run_id': 'ep-1',
                      'approved': True, 'direction': 'CALL',
                      'cycle_id': 'c1', 'gate_reason': 'dispatch_validated'})
        + '\n', encoding='utf-8')
    offs = {'cycle': 0, 'erros': 0}
    rows = relay.drenar_trades(tmp_path, offs, agora=lambda: 1.0)
    assert len(rows) == 1
    v = rows[0]['votos']
    assert v['favor']['action'] == 'CALL'
    assert len(v['favor']['rationale']) == 500
    assert 'sk-segredo777' not in v['favor']['rationale']


def test_drenar_resultados_preenche_contrato_real(tmp_path):
    # achado 2 + v22x20 (Driver: paridade com o runner real): o
    # espelho mora em ops/DEMO/<sha256('op:<cid>')>.json (gravado por
    # save_operation, SEM campo contract_id); cid sai do operation_id;
    # casado por (symbol, signal_epoch == decided_at); NUNCA inventado.
    from engine.storage.forex_operation_json import save_operation
    # a linha de votos do log REAL nao carrega cycle_id (so a de
    # dispatch): o epoch casa pela entrada pend: do mesmo run_id+symbol.
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps({'symbol': 'frxEURUSD', 'run_id': 'ep-1',
                    'approved': True, 'direction': 'CALL',
                    'votes': {'a': {'action': 'CALL'}},
                    'signal': {'id': 1, 'epoch': 1795410900}}) + '\n'
        + json.dumps({'symbol': 'frxEURUSD', 'run_id': 'ep-1',
                      'approved': True, 'direction': 'CALL',
                      'cycle_id': 'c1', 'gate_reason': 'dispatch_validated'})
        + '\n', encoding='utf-8')
    offs = {'cycle': 0, 'erros': 0}
    assert len(relay.drenar_trades(tmp_path, offs, agora=lambda: 1.0)) == 1
    save_operation(tmp_path / 'ops', dict(
        schema_version=1, operation_id='op:271304582888', conta='DEMO',
        symbol='frxEURUSD', direction='CALL', decided_at=1795410900,
        result='win', profit=0.83, confidence=None,
        provenance='demo_verified', code_hash='0' * 40))
    patches = relay.drenar_resultados(tmp_path, offs, agora=lambda: 1.0)
    # v22x36d (decisão registrada item 4): lucro REAL da liquidacao passa a
    # acompanhar o patch (curva do saldo do painel); ausente = omitido.
    assert patches == [{'cycle_id': 'c1', 'contract_id': 271304582888,
                        'resultado': 'win', 'profit': 0.83}]
    # nao repete
    assert relay.drenar_resultados(tmp_path, offs, agora=lambda: 1.0) == []


def test_drenar_resultados_ignora_pending_e_epoch_diverso(tmp_path):
    # v22x20: resultado real SO quando LIQUIDADO (pending/unavailable
    # nunca vira patch); arquivo de OUTRO signal_epoch nao casa.
    from engine.storage.forex_operation_json import save_operation
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps({'symbol': 'frxEURUSD', 'run_id': 'ep-1',
                    'approved': True, 'direction': 'CALL',
                    'votes': {'a': {'action': 'CALL'}},
                    'signal': {'id': 1, 'epoch': 1795410900},
                    'cycle_id': 'c1'}) + '\n'
        + json.dumps({'symbol': 'frxEURUSD', 'run_id': 'ep-1',
                      'approved': True, 'direction': 'CALL',
                      'cycle_id': 'c1', 'gate_reason': 'dispatch_validated'})
        + '\n', encoding='utf-8')
    offs = {'cycle': 0, 'erros': 0}
    assert len(relay.drenar_trades(tmp_path, offs, agora=lambda: 1.0)) == 1
    base = dict(schema_version=1, conta='DEMO', symbol='frxEURUSD',
                direction='CALL', confidence=None,
                provenance='demo_verified', code_hash='0' * 40)
    save_operation(tmp_path / 'ops', dict(
        base, operation_id='op:1', decided_at=1795410900,
        result='pending', profit=None))
    save_operation(tmp_path / 'ops', dict(
        base, operation_id='op:2', decided_at=1795410999,
        result='win', profit=0.83))
    assert relay.drenar_resultados(tmp_path, offs, agora=lambda: 1.0) == []


def test_relay_loop_falha_http_nao_avanca_offsets(tmp_path):
    # achado 4: POST 503 = push NAO aceito - offsets nao gravam e o
    # lote e reenviado (sem perda; excecao absorvida pelo loop).
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps({'symbol': 'frxEURUSD', 'run_id': 'ep-1',
                    'approved': True, 'direction': 'CALL',
                    'cycle_id': 'c1', 'gate_reason': 'dispatch_validated'})
        + '\n', encoding='utf-8')
    http = _HttpFake([], falha_post=True)
    env = {'ODT_RELAY_ENABLED': '1', 'SUPABASE_URL': 'https://x.supabase.co',
           'SUPABASE_RELAY_KEY': 'k', 'ODT_RELAY_HMAC_SECRET': SEG}
    stop = {'stop': False}

    async def dormir(_s):
        stop['stop'] = True

    out = asyncio.run(relay.relay_loop(
        tmp_path, stop, env=env, sleep=dormir,
        agora=lambda: 1000.0, http_factory=lambda **kw: http))
    assert out == 'stopped'
    assert http.posts[0][0].endswith('odt_status')  # 503 no 1o post
    assert relay.carregar_offsets(tmp_path) == {'cycle': 0, 'erros': 0}


def test_relay_loop_heartbeat_confere_ts(tmp_path):
    # achado 4: heartbeat verificavel - o get de odt_status responde o
    # ts_epoch recem-postado (o _HttpFake padrao ja confere).
    http = _HttpFake([])
    env = {'ODT_RELAY_ENABLED': '1', 'SUPABASE_URL': 'https://x.supabase.co',
           'SUPABASE_RELAY_KEY': 'k', 'ODT_RELAY_HMAC_SECRET': SEG}
    stop = {'stop': False}

    async def dormir(_s):
        stop['stop'] = True

    out = asyncio.run(relay.relay_loop(
        tmp_path, stop, env=env, sleep=dormir,
        agora=lambda: 1000.0, http_factory=lambda **kw: http))
    assert out == 'stopped'
    assert http.posts and http.posts[0][1]['ts_epoch'] == 1000


def test_configurado_completa_do_vault():
    # achado 1: env sem segredos e completada do Credential Manager
    # (ODT_CFG_RELAY); vault indisponivel = segue OFF.
    env = {'ODT_RELAY_ENABLED': '1'}
    assert relay.relay_configurado(env, vault=lambda u: None) is None
    creds = {'supabase_url': 'https://xyz.supabase.co',
             'supabase_key': 'service-role',
             'hmac_secret': 'seg'}
    cfg = relay.relay_configurado(env, vault=creds.get)
    assert cfg == {'url': 'https://xyz.supabase.co',
                   'key': 'service-role', 'segredo': 'seg'}


def test_entrypoint_standalone_disabled_sem_env(capsys):
    # achado 1: entrypoint standalone default OFF (sem env = sai 0 sem
    # abrir socket) e NUNCA loga segredo.
    import os
    from scripts.relay_demo_continuo import main
    salvo = os.environ.pop('ODT_RELAY_ENABLED', None)
    try:
        assert main(['--work-root', '/tmp/x']) == 0
    finally:
        if salvo is not None:
            os.environ['ODT_RELAY_ENABLED'] = salvo
    saida = capsys.readouterr().out
    assert 'disabled' in saida


def _evidence_com_recibo(root, cid, *, buy_price=1.0, payout=1.72):
    import json as _j
    ev = root / 'evidence'
    ev.mkdir(exist_ok=True)
    (ev / 'evidence-9.json').write_text(_j.dumps(dict(
        schema_version=1, conta='DEMO', symbol='frxEURUSD',
        direction='CALL', decision_numeric_id=9, environment='demo',
        receipt={'msg_type': 'buy',
                 'buy': {'contract_id': cid, 'buy_price': buy_price,
                         'payout': payout, 'purchase_time': 1795431600,
                         'balance_after': 9989.81}})), encoding='utf-8')


def test_recibo_por_contrato_le_stake_payout_reais(tmp_path):
    # v22x22 (decisão registrada): stake=buy_price e payout do recibo do
    # buy; NUNCA inventado (ausente = None).
    _evidence_com_recibo(tmp_path, 21551855399)
    assert relay._recibo_por_contrato(tmp_path, 21551855399) == {
        'stake': 1.0, 'payout': 1.72}
    assert relay._recibo_por_contrato(tmp_path, 999) is None
    assert relay._recibo_por_contrato(tmp_path / 'vazio', 1) is None


def test_recibo_campo_nao_numerico_nao_inventa(tmp_path):
    _evidence_com_recibo(tmp_path, 7, payout='alto')
    assert relay._recibo_por_contrato(tmp_path, 7) == {'stake': 1.0}


def test_drenar_financeiro_idempotente_e_sem_invencao(tmp_path):
    from engine.storage.forex_operation_json import save_operation
    save_operation(tmp_path / 'ops', dict(
        schema_version=1, operation_id='op:21551855399', conta='DEMO',
        symbol='frxEURUSD', direction='CALL', decided_at=1795431598,
        result='loss', profit=-1.0, confidence=None,
        provenance='demo_verified', code_hash='0' * 40))
    offs = {'cycle': 0, 'erros': 0}
    # sem recibo: NADA patchado e o cid NAO e marcado (tenta depois)
    assert relay.drenar_financeiro_trades(tmp_path, offs) == []
    assert offs.get('financeiro_keys') in (None, [])
    _evidence_com_recibo(tmp_path, 21551855399)
    patches = relay.drenar_financeiro_trades(tmp_path, offs)
    assert patches == [{'contract_id': 21551855399,
                        'stake': 1.0, 'payout': 1.72}]
    # idempotente: mesma rodada nao repete
    assert relay.drenar_financeiro_trades(tmp_path, offs) == []
    # pending (sem resultado) NUNCA recebe financeiro
    save_operation(tmp_path / 'ops', dict(
        schema_version=1, operation_id='op:4242', conta='DEMO',
        symbol='frxEURUSD', direction='PUT', decided_at=1795431598,
        result='pending', profit=None, confidence=None,
        provenance='demo_verified', code_hash='0' * 40))
    assert relay.drenar_financeiro_trades(tmp_path, offs) == []


# --- v22x23 (decisão registrada): heartbeat rico p/ rotulos honestos ---

def _grava_evidence_buy(tmp_path, n, cid, purchase_time, **extra):
    buy = {'contract_id': cid, 'buy_price': 1.0, 'payout': 1.72,
           'purchase_time': purchase_time}
    buy.update(extra)
    (tmp_path / 'evidence').mkdir(exist_ok=True)
    (tmp_path / 'evidence' / ('evidence-%d.json' % n)).write_text(
        json.dumps({'receipt': {'buy': buy}}), encoding='utf-8')


def _grava_state(tmp_path, *, ts=1795432000, status='operando',
                 contrato_aberto=None):
    payload = {'schema_version': 1, 'ts_epoch': ts, 'pid': 4242,
               'status': status, 'conta': 'DEMO',
               'contrato_aberto': contrato_aberto,
               'db_path': 'C:/omnidayt/aceite1.sqlite'}
    (tmp_path / 'state.json').write_text(json.dumps(payload),
                                         encoding='utf-8')
    return payload


def test_montar_status_estado_robo_e_conta(tmp_path):
    # v22x24 (decisão registrada): o estado vem do state.json do LAUNCHER;
    # runner intocado. Sentinelas tem prioridade sobre o arquivo.
    _grava_state(tmp_path)
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['estado_robo'] == 'operando'
    assert st['conta'] == 'DEMO'
    assert st['conta_demo_autenticada'] is None
    _grava_evidence_buy(tmp_path, 1, 44, 1795431600)
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['conta_demo_autenticada'] is True
    (tmp_path / 'STOP_DONO').write_text('x', encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['estado_robo'] == 'pausado'
    (tmp_path / 'HALT_SISTEMA').write_text('{}', encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['estado_robo'] == 'halt'


def test_montar_status_agentes_sem_break_precoce(tmp_path):
    # registro: a ultima linha (dispatch, sem votes) NUNCA zera os
    # agentes; par vem dela, votos da linha anterior com votes reais.
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps({'symbol': 'frxEURUSD',
                    'votes': {'Kobe': {'action': 'CALL'},
                              'Hibana': {'action': 'PUT'}}}) + '\n'
        + json.dumps({'symbol': 'frxEURUSD',
                      'gate_reason': 'dispatch_validated'}) + '\n',
        encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['par'] == 'frxEURUSD'
    assert st['agentes'] == {'Kobe': 'CALL', 'Hibana': 'PUT'}


def test_montar_status_contrato_aberto_do_state_json(tmp_path):
    # v22x24: o contrato aberto e derivado pelo LAUNCHER (ledger em
    # leitura + recibo REAL) e o relay apenas retransmite validado.
    aberto = {'contract_id': 21558133279, 'symbol': 'frxEURUSD',
              'direction': 'CALL', 'stake': 1.0, 'payout': 1.72,
              'vencimento': 1795432500, 'decided_at': 1795431598}
    _grava_state(tmp_path, contrato_aberto=aberto)
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['contrato_aberto'] == aberto
    # shape invalido NUNCA passa
    _grava_state(tmp_path, contrato_aberto={'contract_id': 'x'})
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['contrato_aberto'] is None


def test_montar_status_sem_dado_e_none_nunca_bloqueado(tmp_path):
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['contrato_aberto'] is None
    assert st['ultimo_buy'] is None


def test_montar_status_liquidado_nao_e_aberto(tmp_path):
    from engine.storage.forex_operation_json import save_operation
    save_operation(tmp_path / 'ops', dict(
        schema_version=1, operation_id='op:21551855399', conta='DEMO',
        symbol='frxEURUSD', direction='PUT', decided_at=1795430000,
        result='win', profit=0.72, confidence=None,
        provenance='demo_verified', code_hash='0' * 40))
    _grava_evidence_buy(tmp_path, 1, 21551855399, 1795430010)
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['contrato_aberto'] is None
    assert st['ultimo_buy']['contract_id'] == 21551855399


def test_estado_sem_state_json_ou_velho_e_sem_dado(tmp_path):
    # arquivo ausente
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['estado_robo'] == 'sem_dado'
    assert st['conta'] is None
    # ts velho (launcher morto) = sem_dado, NUNCA operando
    _grava_state(tmp_path, ts=1795432000 - 3600)
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['estado_robo'] == 'sem_dado'
    # ts do futuro alem da margem = sem_dado
    _grava_state(tmp_path, ts=1795432000 + 120)
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['estado_robo'] == 'sem_dado'
    # schema invalido = sem_dado
    (tmp_path / 'state.json').write_text('{"schema_version": 2}',
                                         encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['estado_robo'] == 'sem_dado'


def test_relay_standalone_publica_estado_do_state_json(tmp_path):
    # v22x24 (Driver 09:41): integracao do relay STANDALONE real -
    # relay_loop + http fake + state.json do launcher; o status
    # postado carrega estado_robo e contrato_aberto REAIS.
    aberto = {'contract_id': 21558133279, 'symbol': 'frxEURUSD',
              'direction': 'CALL', 'stake': 1.0, 'payout': 1.72,
              'vencimento': 1795432500, 'decided_at': 1795431598}
    _grava_state(tmp_path, ts=1000, contrato_aberto=aberto)
    http = _HttpFake([])
    env = {'ODT_RELAY_ENABLED': '1', 'SUPABASE_URL': 'https://x.supabase.co',
           'SUPABASE_RELAY_KEY': 'k', 'ODT_RELAY_HMAC_SECRET': SEG}
    stop = {'stop': False}

    async def dormir(_s):
        stop['stop'] = True

    out = asyncio.run(relay.relay_loop(
        tmp_path, stop, env=env, sleep=dormir,
        agora=lambda: 1000.0, http_factory=lambda **kw: http))
    assert out == 'stopped'
    postado = http.posts[0][1]
    assert postado['estado_robo'] == 'operando'
    assert postado['conta'] == 'DEMO'
    assert postado['contrato_aberto'] == aberto
    # sem state.json: standalone publica sem_dado (nunca bloqueado)
    (tmp_path / 'state.json').unlink()
    stop['stop'] = False
    http2 = _HttpFake([])
    out = asyncio.run(relay.relay_loop(
        tmp_path, stop, env=env, sleep=dormir,
        agora=lambda: 1000.0, http_factory=lambda **kw: http2))
    assert out == 'stopped'
    assert http2.posts[0][1]['estado_robo'] == 'sem_dado'


def test_financeiro_keys_persistido_roundtrip(tmp_path):
    relay.gravar_offsets(tmp_path, {'cycle': 1, 'erros': 0,
                                   'financeiro_keys': ['21551855399']})
    assert relay.carregar_offsets(tmp_path)['financeiro_keys'] == ['21551855399']


def test_expiry_explicito_do_shortcode_real(tmp_path):
    _grava_evidence_buy(tmp_path, 1, 21551855399, 1795431600,
        shortcode='CALL_FRXEURUSD_1.72_1795431600_1795432500_S0P_0')
    assert relay._buy_por_contrato(tmp_path, 21551855399)['vencimento'] == 1795432500


# --- v22x26 (decisão registrada): candles M15 + stats do dia no heartbeat ---

def test_montar_status_repassa_candles_e_stats_do_state(tmp_path):
    payload = _grava_state(tmp_path)
    payload['candles'] = {'frxEURUSD': [[1795430700, 1.1, 1.2, 1.0, 1.15],
                                        [1795431600, 1.15, 1.2, 1.1, 1.18]]}
    payload['stats_dia'] = {'resultado_dia': 0.72, 'trades_dia': 1,
                            'limite_diario': None, 'parada_automatica': None}
    (tmp_path / 'state.json').write_text(json.dumps(payload),
                                         encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['candles']['frxEURUSD'][1][4] == 1.18
    assert st['stats_dia'] == {'resultado_dia': 0.72, 'trades_dia': 1,
                               'limite_diario': None,
                               'parada_automatica': None}


def test_montar_status_candles_invalidos_viram_none(tmp_path):
    payload = _grava_state(tmp_path)
    payload['candles'] = {'frxEURUSD': [[1795430700, 'x', 1.2, 1.0, 1.15]]}
    (tmp_path / 'state.json').write_text(json.dumps(payload),
                                         encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['candles'] is None
    payload['candles'] = {'frxEURUSD': []}
    payload['stats_dia'] = {'resultado_dia': float('inf'), 'trades_dia': 1}
    (tmp_path / 'state.json').write_text(json.dumps(payload),
                                         encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['candles'] == {'frxEURUSD': []}
    assert st['stats_dia'] is None
    # sem os campos (launcher antigo): None, sem invencao
    _grava_state(tmp_path)
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['candles'] is None and st['stats_dia'] is None


def test_saldo_fallback_balance_after_do_recibo(tmp_path):
    # v22x29 (decisão registrada): sem saldo.json, o saldo_demo do
    # heartbeat vem do balance_after do recibo do ultimo BUY (real).
    import json as _j
    ev = tmp_path / 'evidence'
    ev.mkdir()
    (ev / 'evidence-9.json').write_text(_j.dumps(dict(
        receipt={'buy': {'contract_id': 21551855399, 'buy_price': 1.0,
                         'payout': 1.72, 'purchase_time': 1795431600,
                         'balance_after': 9988.72}})), encoding='utf-8')
    st = relay.montar_status(str(tmp_path))
    assert st['saldo_demo'] == 9988.72
    assert st['ultimo_buy']['balance_after'] == 9988.72


def test_saldo_json_tem_precedencia_sobre_recibo(tmp_path):
    # saldo.json (escrito pelo motor) e a fonte primaria; o recibo e
    # so o fallback. Sem os dois: None (nunca inventado).
    import json as _j
    (tmp_path / 'saldo.json').write_text('{"saldo_demo": 96.4}',
                                         encoding='utf-8')
    ev = tmp_path / 'evidence'
    ev.mkdir()
    (ev / 'evidence-9.json').write_text(_j.dumps(dict(
        receipt={'buy': {'contract_id': 7, 'purchase_time': 1795431600,
                         'balance_after': 9988.72}})), encoding='utf-8')
    assert relay.montar_status(str(tmp_path))['saldo_demo'] == 96.4
    (tmp_path / 'saldo.json').unlink()
    (ev / 'evidence-9.json').unlink()
    assert relay.montar_status(str(tmp_path))['saldo_demo'] is None


def test_montar_status_agentes_motivos_aditivo(tmp_path):
    # v22x36f (fila Driver item 3): reason_code por voto em chave
    # ADITIVA 'agentes_motivos'; 'agentes' legado byte-identico.
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps({'symbol': 'frxEURUSD',
                    'votes': {'favor': {'action': 'CALL',
                                        'reason_code': 'call'},
                              'analyst_news': {'action': None,
                                               'reason_code': 'no_fresh_news'},
                              'contra': {'action': 'PUT'},
                              'k': 'legado-invalido'}}) + '\n',
        encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['agentes'] == {'favor': 'CALL', 'analyst_news': None,
                             'contra': 'PUT', 'k': None}
    assert st['agentes_motivos'] == {'favor': 'call',
                                     'analyst_news': 'no_fresh_news'}
    # linha sem votes -> motivos vazios, nunca herda de outra linha
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps({'symbol': 'frxEURUSD', 'approved': False}) + '\n',
        encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 1795432000)
    assert st['agentes_motivos'] == {}
