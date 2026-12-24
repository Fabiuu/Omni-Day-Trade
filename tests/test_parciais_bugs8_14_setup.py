"""Parciais dos bugs 8-14 no campo (build 603) + setup dentro do work.

8: continuo/status sem linha do par respondia 404 a cada polling.
9: votos do relay oscilavam (janela de 200 linhas curta no universo
   de 25 pares; voto de outro par atribuido ao par exibido;
   forex/status local proxava engine inexistente).
11: etapas backup/drive pendentes mesmo com prova existente e config
    ja concluida.
13: sessoes estouravam o cabecalho (CSS) e sumiam da tela.
14: GDELT 'empty'/ciclo sem arquivo novo virava FALHA antiga; linha
    de indices em ATENCAO por erro antigo.
Setup: executavel dentro da instalacao (work/) era morto pelo
omni-parar-processos (o proprio setup).
"""
import json
import pathlib
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api.painel_estatico import add_painel_estatico
from engine.application import forex_demo_relay as relay
from engine.data import saude_linhas_fontes as linhas
from engine.ops import migracao_update as mig
from engine.ops.setup_state import SetupState
from engine.storage.continuo_status import read_continuo_status
import scripts.news_runtime_service as svc

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _cliente(work):
    app = FastAPI()
    add_painel_estatico(app, static_dir=None, forex_root=str(work))
    return TestClient(app)


# ---------- bug 8/9: rotas locais sem spam nem proxy morto ----------

def test_continuo_e_forex_status_sem_linha_200_marcado(tmp_path):
    (tmp_path / 'cycle-log.jsonl').write_text(json.dumps(
        {'symbol': 'frxAUDCAD',
         'votes': {'favor': {'status': 'available', 'action': 'CALL',
                             'confidence': 0.6}}}) + '\n',
        encoding='utf-8')
    cli = _cliente(tmp_path)
    for rota in ('/api/continuo/status', '/api/forex/status'):
        resp = cli.get(rota + '?symbol=frxEURUSD')
        assert resp.status_code == 200, rota
        corpo = resp.json()
        assert corpo['status'] == 'unavailable'
        assert corpo['linha_simbolo'] is False
    # com linha do par, as duas servem os votos locais
    resp = cli.get('/api/forex/status?symbol=frxAUDCAD')
    assert resp.status_code == 200
    assert resp.json()['linha_simbolo'] is True


def test_continuo_sem_symbol_ancora_ultimo_ciclo_com_votos(tmp_path):
    # Bug 40: o endpoint padrao forcava frxEURUSD; sem linha desse
    # par na cauda, respondia unavailable mesmo com ciclo novo e
    # votos de outro par. Sem symbol, ancora no ultimo ciclo com
    # votos; symbol explicito continua honesto e nao e trocado.
    agora = time.time()
    linhas_log = [
        {'symbol': 'frxAUDCAD', 'ts_epoch': int(agora - 60),
         'gate_reason': 'sem_quorum_sombra', 'quorum_dir': 3,
         'votes': {'favor': {'status': 'unavailable',
                             'action': 'ESPERAR',
                             'reason_code': 'esperar'}}},
        {'symbol': 'frxAUDJPY', 'ts_epoch': int(agora - 10),
         'gate_reason': 'vote_collection_failed'},
    ]
    (tmp_path / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in linhas_log) + '\n',
        encoding='utf-8')
    out = read_continuo_status(tmp_path, now_epoch=agora)
    assert out['symbol'] == 'frxAUDCAD'
    assert out['symbol_padrao_ultimo_ciclo'] is True
    assert out['status'] == 'observed' and out['live'] is True
    assert out['linha_simbolo'] is True
    assert out['quorum_dir'] == 3.0
    explicito = read_continuo_status(
        tmp_path, symbol='frxEURUSD', now_epoch=agora)
    assert explicito['symbol'] == 'frxEURUSD'
    assert explicito['symbol_padrao_ultimo_ciclo'] is False
    assert explicito['status'] == 'unavailable'
    assert explicito['linha_simbolo'] is False
    cli = _cliente(tmp_path)
    resp = cli.get('/api/continuo/status')
    assert resp.status_code == 200
    assert resp.json()['symbol'] == 'frxAUDCAD'
    assert resp.json()['live'] is True


def test_continuo_idade_vem_do_ts_epoch_da_linha_de_votos(tmp_path):
    agora = time.time()
    linhas_log = [
        {'symbol': 'frxEURUSD', 'ts_epoch': int(agora - 3600),
         'votes': {'favor': {'status': 'available', 'action': 'CALL',
                             'confidence': 0.6}}},
        # escrita nova de outro par nao rejuvenesce o voto antigo
        {'symbol': 'frxAUDCAD', 'ts_epoch': int(agora),
         'gate_reason': 'dispatch_validated'},
    ]
    (tmp_path / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in linhas_log) + '\n',
        encoding='utf-8')
    out = read_continuo_status(tmp_path, symbol='frxEURUSD',
                               now_epoch=agora)
    assert out['age_fonte'] == 'ts_linha'
    assert out['age_s'] >= 3500


def test_continuo_quorum_dir_da_linha_de_votos_da_mesma_borda(tmp_path):
    # Bug 9: resumo mais novo do par traz votos (export) sem
    # quorum_dir; numerador vem da linha de votos da mesma borda,
    # nao da recontagem parcial do painel.
    agora = time.time()
    votos = {'analyst_technical': {'status': 'available',
                                   'action': 'CALL', 'confidence': 0.7},
              'entry_timer': {'status': 'available', 'action': 'CALL',
                              'confidence': 0.6}}
    linhas_log = [
        {'symbol': 'frxGBPJPY', 'ts_epoch': int(agora - 30),
         'gate_reason': 'no_quorum', 'quorum_dir': 3, 'votes': votos},
        {'symbol': 'frxGBPJPY', 'ts_epoch': int(agora - 20),
         'gate_reason': 'sem_quorum_sombra', 'votes': votos},
    ]
    (tmp_path / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in linhas_log) + '\n',
        encoding='utf-8')
    out = read_continuo_status(tmp_path, symbol='frxGBPJPY',
                               now_epoch=agora)
    assert out['quorum_dir'] == 3.0


def test_relay_votos_alem_de_200_linhas_e_par_dos_votos(tmp_path):
    linhas_log = [
        {'symbol': 'frxAUDCAD', 'ts_epoch': 1000,
         'votes': {'favor': {'action': 'CALL', 'confidence': 0.7}}},
        # borda do universo: centenas de linhas sem votes depois
        *[{'symbol': 'frxEURUSD', 'ts_epoch': 1001 + i,
           'gate_reason': 'resumo_ciclo'} for i in range(500)],
    ]
    (tmp_path / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in linhas_log) + '\n',
        encoding='utf-8')
    st = relay.montar_status(tmp_path, utc=lambda: 2000.0)
    assert st['agentes']['favor'] == {'action': 'CALL',
                                      'confidence': 0.7}
    assert st['agentes_par'] == 'frxAUDCAD'
    assert st['par'] == 'frxAUDCAD'
    assert 'agentes_par' in relay._CHAVES_ADITIVAS_SEM_COLUNA


# ---------- bug 11: etapas com prova existente ----------

def _setup_concluido(tmp_path, *, saude=None, drive=False):
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'config-local.json').write_text(json.dumps(
        {'concluida': True, 'termos_cboe': True}))
    if saude is not None:
        pasta = work / 'saude-fontes'
        pasta.mkdir()
        (pasta / 'saude_fontes.json').write_text(json.dumps(saude))
    if drive:
        (work / 'drive-conectado.json').write_text(
            '{"conectado": true}')
    return work


def test_etapas_backup_drive_reconciliam_ja_concluida(tmp_path):
    work = _setup_concluido(
        tmp_path, drive=True,
        saude={'backup_restauracao': {'ultimo_ok': 900.0,
                                      'ultimo_erro': 800.0}})
    out = mig.migrar_setup_legado(
        work, token_demo_validado=True, rotulo_ia_resolvido=True,
        agora=1000)
    assert out['motivo'] == 'ja_concluida'
    etapas = SetupState(work / 'setup-state.json').status()
    assert etapas['google']['status'] == 'ok'
    assert etapas['backup_recovery']['status'] == 'ok'
    assert etapas['deriv_demo']['status'] == 'ok'
    # sem prova de chave gravada, api_keys nao e inventada
    assert etapas['api_keys']['status'] == 'pendente'


def test_backup_sem_restauracao_verificada_nao_marca(tmp_path):
    # backup criado (ultimo_ok de 'backup') sem restauracao verificada
    # e erro de restauracao posterior ao OK: etapa segue pendente.
    work = _setup_concluido(
        tmp_path,
        saude={'backup': {'ultimo_ok': 900.0},
               'backup_restauracao': {'ultimo_ok': 800.0,
                                      'ultimo_erro': 950.0}})
    mig.migrar_setup_legado(
        work, token_demo_validado=True, rotulo_ia_resolvido=True,
        agora=1000)
    etapas = SetupState(work / 'setup-state.json').status()
    assert etapas['backup_recovery']['status'] == 'pendente'
    assert etapas['google']['status'] == 'pendente'


# ---------- bug 14: GDELT e linhas de saude ----------

def test_gdelt_ciclo_completo_sem_arquivo_novo_e_ok():
    resumo = {'cycle_completed_at': 5000, 'entries_checked': 3,
              'details': [{'file_type': 'geo',
                           'status': 'pending_geo'}]}
    assert svc.estados_gdelt_events(resumo) == {
        'gdelt_events': (True, None), 'gdelt_gkg': (True, None)}
    # sem marca de ciclo completo, nada e registrado (legado)
    assert svc.estados_gdelt_events({'details': []}) == {}
    assert svc.estados_gdelt_events(None) == {}


def test_gdelt_doc_empty_nao_e_falha():
    src = (RAIZ / 'scripts' / 'news_runtime_service.py').read_text(
        encoding='utf-8')
    assert "ok = status in ('ok', 'empty')" in src


def test_linha_indice_erro_antigo_nao_sustenta_atencao():
    # 2026-12-23 e quarta; ok segunda, erro segunda, avaliado quarta:
    # erro com 2 dias uteis nao sustenta ATENCAO, ok dentro da janela.
    seg = 1797825600.0   # 2026-12-21 04:00 UTC (segunda)
    qua = seg + 2 * 86400
    it = {'ultimo_ok': seg, 'ultimo_erro': seg + 3600, 'erro': 'http_500'}
    out = linhas._linha_registro(it, 'indice', 2, qua)
    assert out['estado'] == 'OK'
    # erro de hoje apos o ok segue ATENCAO
    it2 = {'ultimo_ok': seg, 'ultimo_erro': qua - 3600,
           'erro': 'http_500'}
    assert linhas._linha_registro(it2, 'indice', 2, qua)['estado'] \
        == 'ATENCAO'
    # sem ok e erro antigo: SEM_REGISTRO, nao FALHA grudada
    it3 = {'ultimo_erro': seg, 'erro': 'http_500'}
    assert linhas._linha_registro(it3, 'indice', 2, qua)['estado'] \
        == 'SEM_REGISTRO'


def test_linha_gdelt_limitado_antigo_expira():
    agora = 1_000_000.0
    it = {'ultimo_ok': agora - 3600, 'ultimo_erro': agora - 4 * 3600,
          'erro': 'limitado'}
    # ultimo_erro anterior ao ok e fora do limiar: linha normal OK
    assert linhas._linha_gdelt(it, agora)['estado'] == 'OK'


# ---------- bug 13: sessoes visiveis ----------

def test_sessoes_css_compacto_sem_word_spacing_gigante():
    css = (RAIZ / 'web' / 'app' / 'v7.css').read_text(encoding='utf-8')
    assert 'word-spacing:42px' not in css
    assert '.v7-ch-sessoes small{display:block;font-size:11px' in css
    # Consenso em coluna propria: absoluto sobrepunha o rotulo das
    # sessoes no cabecalho (prova visual de campo).
    assert 'grid-template-columns:auto minmax(120px,1fr) auto auto' in css
    assert '.v7-ch-consenso{position:static;transform:none' in css
    painel = (RAIZ / 'web' / 'app' / 'ForexStatusPanel.tsx').read_text(
        encoding='utf-8')
    assert 'rotuloSessoes(nowMs)' in painel


# ---------- setup dentro do work nao se mata ----------

def test_parar_processos_exclui_ancestrais_do_setup():
    parar = (RAIZ / 'ops' / 'painel'
             / 'omni-parar-processos.ps1').read_text(encoding='utf-8')
    assert '$excluir=@($PID)' in parar
    assert 'ParentProcessId' in parar
    assert '$excluir -notcontains $_.ProcessId' in parar
    # contrato antigo preservado
    assert '$_.ProcessId -ne $PID' in parar
    assert "$_.Name -notlike 'unins*'" in parar


def test_api_keys_reconcilia_so_com_presenca_no_cofre(tmp_path):
    work = _setup_concluido(tmp_path)
    mig.migrar_setup_legado(
        work, token_demo_validado=True, rotulo_ia_resolvido=True,
        chave_llm_no_cofre=True, agora=1000)
    etapas = SetupState(work / 'setup-state.json').status()
    assert etapas['api_keys']['status'] == 'ok'
    assert etapas['api_keys']['proof'] == 'chave_llm_presente_cofre'
