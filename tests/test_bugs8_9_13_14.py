"""Bugs 8, 9, 13 e 14 da auditoria do painel instalado.

8: rotas locais que o front chama (erros/command/candles/pause/stake/
   limite/market/log-test) existiam so no Next e davam 404 em polling.
9: agentes/consenso vazios com o motor operando (linha sem votes
   escondia o relay; confianca do voto descartada; atlas do continuo
   sem confidence; decisoes do relay sem quorum).
14: saude FALHA antiga grudada e Supabase PGRST204 da coluna
    stop_dono derrubando o ciclo inteiro do relay.
(13, sessoes NY/LDN/TKY, e provado no teste web sessoes-painel.)
"""
import asyncio
import json
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api.painel_estatico import add_painel_estatico
from engine.application import forex_demo_relay as relay
from engine.data import saude_fontes as sf
from engine.storage.continuo_status import read_continuo_status


# ---------- bug 14: PGRST204 nao derruba o relay ----------

def test_coluna_pgrst204_parse_e_essenciais():
    detalhe = ("Could not find the 'stop_dono' column of 'odt_status' "
               "in the schema cache")
    assert relay._coluna_pgrst204(detalhe, {'stop_dono': False}) \
        == 'stop_dono'
    # essencial ou fora do payload: nao remove
    assert relay._coluna_pgrst204(
        "Could not find the 'ts_epoch' column of 'odt_status'",
        {'ts_epoch': 1}) is None
    assert relay._coluna_pgrst204(detalhe, {'par': 'x'}) is None
    assert relay._coluna_pgrst204('outro erro', {'stop_dono': 1}) is None
    assert 'stop_dono' in relay._CHAVES_ADITIVAS_SEM_COLUNA


class _Resp:
    def __init__(self, dados, status_code=200):
        self._dados = dados
        self.status_code = status_code
        self.text = json.dumps(dados)

    def json(self):
        return self._dados


class _HttpSemStopDono:
    """Base sem a coluna stop_dono (PGRST204), como a auditada."""

    def __init__(self):
        self.posts = []
        self.ultimo_ts = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        self.posts.append((url, dict(json or {})))
        if url.endswith('odt_status') and 'stop_dono' in (json or {}):
            return _Resp(
                {'code': 'PGRST204',
                 'message': "Could not find the 'stop_dono' column of "
                            "'odt_status' in the schema cache"},
                status_code=400)
        if url.endswith('odt_status'):
            self.ultimo_ts = json['ts_epoch']
        return _Resp({}, status_code=201)

    async def get(self, url, headers=None):
        if 'select=ts_epoch' in url:
            return _Resp([{'ts_epoch': self.ultimo_ts}])
        return _Resp([])

    async def patch(self, url, headers=None, json=None):
        return _Resp({}, status_code=200)


def test_relay_sobrevive_sem_coluna_stop_dono(tmp_path):
    http = _HttpSemStopDono()
    relogio = {'t': 2000.0}
    stop = {'stop': False}

    async def dormir(_s):
        relogio['t'] += 1
        if relogio['t'] >= 2003:
            stop['stop'] = True

    env = {'ODT_RELAY_ENABLED': '1',
           'SUPABASE_URL': 'https://x.supabase.co',
           'SUPABASE_RELAY_KEY': 'k',
           'ODT_RELAY_HMAC_SECRET': 'segredo-de-teste'}
    out = asyncio.run(relay.relay_loop(
        tmp_path, stop, env=env, sleep=dormir,
        agora=lambda: relogio['t'], http_factory=lambda **kw: http))
    assert out == 'stopped'
    aceitos = [c for u, c in http.posts
               if u.endswith('odt_status') and 'stop_dono' not in c]
    assert aceitos and aceitos[-1]['ts_epoch'] == 2002
    offsets = relay.carregar_offsets(tmp_path)
    assert offsets.get('stop_dono_sem_coluna')


# ---------- bug 9: agentes/consenso/decisoes ----------

def test_montar_status_preserva_confianca_e_quorum(tmp_path):
    linhas = [
        {'symbol': 'frxEURUSD', 'ts_epoch': 1000, 'approved': True,
         'direction': 'CALL', 'quorum_dir': 6, 'quorum': 9,
         'votes': {'favor': {'action': 'CALL', 'confidence': 0.72},
                   'contra': {'action': 'PUT'},
                   'analyst_news': {'action': None,
                                    'reason_code': 'abstain_sem_noticia'}}},
        # linhas novas sem votes empurrando a de votos para tras
        *[{'symbol': 'frxEURUSD', 'ts_epoch': 1001 + i,
           'gate_reason': 'resumo_ciclo'} for i in range(30)],
    ]
    (tmp_path / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in linhas) + '\n', encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 2000.0)
    assert st['agentes']['favor'] == {'action': 'CALL',
                                      'confidence': 0.72}
    assert st['agentes']['contra'] == 'PUT'  # legado sem confianca
    assert st['decisoes'][0]['quorum'] == 6
    assert st['agentes_quorum_dir'] == 6
    assert st['decisoes'][0]['quorum_forcado'] is False


def test_continuo_linha_sem_votes_usa_votos_do_mesmo_par(tmp_path):
    linhas = [
        {'symbol': 'frxEURUSD', 'run_id': 'r1', 'cycle_id': 'c1',
         'votes': {'favor': {'status': 'available', 'action': 'CALL',
                             'confidence': 0.7},
                   'entry_timer': {'status': 'available',
                                          'action': None,
                                          'confidence': 0.4}},
         'atlas': {'adjustment': 0.05, 'adjusted_confidence': 0.68,
                   'calibrated': True},
         'tokei': {'block_new_entries': False,
                   'reason_code': 'janela_aberta'}},
        {'symbol': 'frxEURUSD', 'run_id': 'r1',
         'gate_reason': 'dispatch_validated'},
    ]
    (tmp_path / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in linhas) + '\n', encoding='utf-8')
    out = read_continuo_status(tmp_path, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['linha_simbolo'] is True
    assert out['gate_reason'] == 'dispatch_validated'
    por_id = {a['id']: a for a in out['agents']}
    assert por_id['favor']['status'] == 'observed'
    assert por_id['favor']['direction'] == 'CALL'
    assert por_id['favor']['confidence'] == 0.7
    assert por_id['entry_timer']['status'] == 'observed'
    assert out['atlas']['confidence'] == 0.68
    assert out['atlas']['calibrated'] is True


def test_continuo_esperar_deliberado_e_voto_observado(tmp_path):
    # bug 9 reaberto: ESPERAR (status unavailable + reason_code
    # 'esperar', sem confianca) caia 'Indisponivel' no painel mesmo
    # tendo votado; ausencia de infra segue indisponivel.
    linhas = [
        {'symbol': 'frxEURUSD', 'run_id': 'r1', 'cycle_id': 'c1',
         'votes': {'favor': {'status': 'available', 'action': 'CALL',
                             'confidence': 0.7},
                   'analyst_technical': {'status': 'unavailable',
                                         'action': 'ESPERAR',
                                         'confidence': None,
                                         'reason_code': 'esperar'},
                   'analyst_news': {'status': 'unavailable',
                                    'action': None,
                                    'reason_code': 'model_unavailable'}}},
    ]
    (tmp_path / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in linhas) + '\n', encoding='utf-8')
    out = read_continuo_status(tmp_path, symbol='frxEURUSD',
                               now_epoch=time.time())
    por_id = {a['id']: a for a in out['agents']}
    assert por_id['analyst_technical']['status'] == 'observed'
    assert por_id['analyst_technical']['direction'] == 'ESPERAR'
    assert por_id['analyst_news']['status'] != 'observed'
    # relay repassa o ESPERAR cru (adapter web marca observado)
    st = relay.montar_status(tmp_path, utc=lambda: 2000.0)
    assert st['agentes']['analyst_technical'] == 'ESPERAR'
    assert st['agentes_motivos']['analyst_technical'] == 'esperar'


def test_continuo_sem_votos_nenhum_cai_para_relay(tmp_path):
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps({'symbol': 'frxEURUSD',
                    'gate_reason': 'collect_window'}) + '\n',
        encoding='utf-8')
    out = read_continuo_status(tmp_path, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['linha_simbolo'] is False


# ---------- bug 14: saude sem FALHA antiga ----------

def _grava_saude(tmp_path, doc):
    pasta = tmp_path / 'saude-fontes'
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / 'saude_fontes.json').write_text(json.dumps(doc),
                                             encoding='utf-8')


def test_saude_erro_antigo_sem_ok_nao_e_falha(tmp_path):
    agora = 1_000_000.0
    _grava_saude(tmp_path, {
        'news': {'ultimo_erro': agora - 86400, 'erro': 'http_500'},
        'calendario': {'ultimo_erro': agora - 60, 'erro': 'http_500'}})
    out = sf.avalia(tmp_path, ('news', 'calendario'), agora=agora)
    assert out['news']['estado'] == 'SEM_REGISTRO'
    assert out['calendario']['estado'] == 'FALHA'


def test_saude_mercado_fechado_nao_gera_falha_antiga(tmp_path):
    agora = 1_000_000.0
    _grava_saude(tmp_path, {
        'news': {'ultimo_ok': agora - 3 * 86400},
        'vix': {'ultimo_ok': agora - 10 * 86400},
        'backup': {'ultimo_ok': agora - 3 * 86400}})
    fechado = sf.avalia(tmp_path, ('news', 'vix', 'backup'),
                        agora=agora, mercado_aberto=False)
    # news roda 24/7: 3 dias sem OK e FALHA mesmo com mercado fechado
    assert fechado['news']['estado'] == 'FALHA'
    assert fechado['vix']['estado'] == 'OK'
    # backup nao depende de mercado: segue FALHA
    assert fechado['backup']['estado'] == 'FALHA'
    aberto = sf.avalia(tmp_path, ('vix',), agora=agora,
                       mercado_aberto=True)
    assert aberto['vix']['estado'] == 'FALHA'


# ---------- bug 8: rotas locais do painel ----------

def _cliente(tmp_path):
    root = tmp_path / 'work'
    root.mkdir()
    estado = {'schema_version': 1, 'ts_epoch': int(time.time()),
              'status': 'operando', 'conta': 'DEMO',
              'candles': {'frxEURUSD': [[1700000000, 1.1, 1.2, 1.0, 1.15]]},
              'stats_dia': {'resultado_dia': 0.5, 'trades_dia': 1},
              'saldo_demo': 999.5}
    (root / 'state.json').write_text(json.dumps(estado),
                                     encoding='utf-8')
    (root / 'invalid-responses.jsonl').write_text(json.dumps({
        'ts': '2026-12-22T12:00:00+00:00', 'role': 'FEED_429',
        'model': 'feed', 'body': 'HTTP429: limite || SOLUCAO: esperar'})
        + '\n', encoding='utf-8')
    app = FastAPI()
    add_painel_estatico(app, forex_root=str(root))
    return TestClient(app), root


def test_rotas_locais_erros_command_candles_market(tmp_path):
    cliente, root = _cliente(tmp_path)
    r = cliente.get('/api/forex/relay/erros?limit=5')
    assert r.status_code == 200
    assert r.headers.get('X-Erros-Modo') == 'local'
    assert r.json()[0]['papel'] == 'FEED_429'
    assert isinstance(r.json()[0]['ts_epoch'], int)

    r = cliente.get('/api/forex/relay/command')
    assert r.status_code == 200 and r.json() == {'commands': []}

    r = cliente.get('/api/forex/candles?symbol=frxEURUSD')
    assert r.status_code == 200
    assert r.json()['candles'][0][4] == 1.15
    assert r.json()['status'] == 'observed'
    assert cliente.get('/api/forex/candles?symbol=R_100').status_code \
        == 422

    r = cliente.get('/api/forex/market')
    assert r.status_code == 200
    assert {i['id'] for i in r.json()['items']} >= {'VIX', 'SP500'}
    assert all(i['state'] == 'unavailable' for i in r.json()['items'])


def test_rotas_locais_comandos_executam_no_pc(tmp_path):
    cliente, root = _cliente(tmp_path)
    r = cliente.post('/api/forex/relay/command',
                     json={'kind': 'pause',
                           'payload': {'origin': 'painel-v7'}})
    assert r.status_code == 200 and r.json()['executed'] is True
    assert (root / 'PAUSA_NORMAL').is_file()
    r = cliente.get('/api/forex/relay/command')
    assert r.json()['commands'][0]['kind'] == 'pause'

    r = cliente.post('/api/forex/pause', json={'acao': 'unpause'})
    assert r.status_code == 200
    assert not (root / 'PAUSA_NORMAL').exists()

    r = cliente.post('/api/forex/relay/command',
                     json={'kind': 'stop',
                           'payload': {'origin': 'painel-v7'}})
    assert r.status_code == 200
    assert (root / 'STOP_DONO').is_file()

    # kind desconhecido e limite sem clique humano: fail-closed
    assert cliente.post('/api/forex/relay/command',
                        json={'kind': 'explode'}).status_code == 400
    assert cliente.post(
        '/api/forex/relay/command',
        json={'kind': 'set_limite_diario',
              'payload': {'limite_perda_diaria_usd': '10'}},
    ).status_code == 400


def test_rotas_locais_stake_limite_log_test(tmp_path):
    cliente, root = _cliente(tmp_path)
    r = cliente.post('/api/forex/stake', json={'stake_usd': '2.50'})
    assert r.status_code == 200
    cfg = json.loads((root / 'odt-config.json').read_text())
    assert cfg['stake_usd_pendente'] == '2.50'
    assert cliente.post('/api/forex/stake',
                        json={'stake_usd': 'abc'}).status_code == 400

    r = cliente.post('/api/forex/limite',
                     json={'kind': 'set_limite_diario', 'valor': '10',
                           'origem': 'humano'})
    assert r.status_code == 200
    r = cliente.get('/api/forex/limite')
    assert r.json()['ok'] is True
    assert r.json()['limite_perda_diaria_usd_pendente'] == '10'

    r = cliente.post('/api/forex/relay/log-test')
    assert r.status_code == 200 and r.json()['persisted'] is True


def test_bug9_quorum_painel_usa_limiar_do_backend():
    # Bug 9: painel mostrava X/8 (total de votantes) e o log do
    # backend X/5 (limiar minimo direcional). Denominador unico: 5.
    import pathlib
    raiz = pathlib.Path(__file__).resolve().parents[1]
    painel = (raiz / 'web/app/ForexStatusPanel.tsx').read_text(
        encoding='utf-8')
    extras = (raiz / 'web/app/config/config-extras.tsx').read_text(
        encoding='utf-8')
    assert 'const quorumTxt=`${quorumNum}/5`;' in painel
    assert 'data?.quorum_dir' in painel
    assert 'quorumBackend!==null?quorumBackend:call+put' in painel
    assert 'quorum ${d.quorum}/5' in extras
    assert '${call+put}/8' not in painel
    assert 'quorum ${d.quorum}/8' not in extras
    # limiar do backend continua 5 direcionais
    sel = (raiz / 'engine/agents/directional_selection.py').read_text(
        encoding='utf-8')
    assert 'quorum_ok = _a >= 5' in sel
