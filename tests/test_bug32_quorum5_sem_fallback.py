"""Bug 32: quorum minimo de 5 votos direcionais e fallback sem ordem.

Campo DEMO: borda com 4 direcionais (CALL4/ESPERAR6) despachou pela
entrada forcada e borda com 1 direcional aprovou FALLBACK_FORCADO,
porque ESPERAR contava presenca e o toggle sem_entradas_forcadas
estava desligado de fabrica e no config do campo.

Correcao (PR 1, so quorum): selecao forex exige 5 direcionais
(CALL/PUT disponiveis com conf>0) como regra unica sem opt-in por
env; toggle padrao ligado; runner forca sem_entradas_forcadas no
ciclo e no fallback (toggle antigo gravado nao religa ordem).
Abaixo de 5: NO_TRADE_QUORUM/sombra, zero ordens. Corte de ciclo
fica para PR separada.
"""
import json

import scripts.aceite_1_live_demo as runner
from engine.agents.directional_contract import AGENT_IDS
from engine.api import config_local
from engine.storage.ajustes_demo import PADRAO, le_toggles
from test_directional_selection import S, record
from test_forex_directional_selection import forex


def _records(n_call, n_put=0, n_esperar=0):
    recs = {}
    ids = list(AGENT_IDS)
    for a in ids[:n_call]:
        recs[a] = record('CALL', confidence=0.8)
    for a in ids[n_call:n_call + n_put]:
        recs[a] = record('PUT', confidence=0.8)
    for a in ids[n_call + n_put:n_call + n_put + n_esperar]:
        recs[a] = dict(scope=dict(S),
                       status='unavailable', action=None,
                       confidence=None, reason_code='esperar')
    return recs


def test_abaixo_de_5_direcionais_zero_ordem_na_selecao():
    # 4 direcionais + 6 ESPERAR (caso de campo): presenca nao e
    # direcao; sem quorum, sem resultado comprável.
    view = forex(_records(4, 0, 6))
    assert view.result == 'NO_TRADE_QUORUM'
    # 1 direcional (fallback de campo) idem.
    assert forex(_records(1, 0, 10)).result == 'NO_TRADE_QUORUM'
    # 2x2 empatado abaixo de 5 idem.
    assert forex(_records(2, 2, 7)).result == 'NO_TRADE_QUORUM'


def test_5_direcionais_e_o_piso_exato():
    assert forex(_records(5)).result == 'CALL'
    assert forex(_records(3, 2, 6)).result == 'CALL'
    assert forex(_records(2, 3, 6)).result == 'PUT'


def test_quorum5_sem_opt_in_por_env(monkeypatch):
    monkeypatch.delenv('ODT_QUORUM_5DE8', raising=False)
    assert forex(_records(5)).result == 'CALL'
    monkeypatch.setenv('ODT_QUORUM_5DE8', '0')
    assert forex(_records(4)).result == 'NO_TRADE_QUORUM'
    assert forex(_records(6)).result == 'CALL'


def test_padrao_de_fabrica_sem_forcadas_ligado(tmp_path):
    assert PADRAO['demo96_sem_entradas_forcadas'] is True
    assert config_local._PREFS_PADRAO[
        'demo96_sem_entradas_forcadas'] is True
    assert le_toggles(tmp_path)['demo96_sem_entradas_forcadas'] is True


def test_toggle_antigo_gravado_nao_religa_ordem_forcada(tmp_path):
    (tmp_path / 'config-local.json').write_text(json.dumps(
        {'demo96_sem_entradas_forcadas': False}), encoding='utf-8')
    runner._TOGGLES96_ESTADO['atual'] = None
    toggles = runner._toggles96_ciclo(None, tmp_path, 1_800_000_000)
    assert toggles['demo96_sem_entradas_forcadas'] is True


def test_fallback_nunca_escolhe_forcado_sem_quorum():
    aprovados = {
        'frxEURUSD': dict(direction='CALL', collected={},
                          selection=None, quorum_forcado='CALL',
                          desempate='maioria'),
    }
    # Despacho do fallback usa sem_forcados=True fixo (bug 32).
    assert runner._escolhe_candidato_fallback(
        ('frxEURUSD',), aprovados, sem_forcados=True) is None
    # Candidato aprovado com quorum segue despachavel.
    aprovados['frxGBPUSD'] = dict(direction='PUT', collected={},
                                  selection=None, quorum_forcado=None,
                                  desempate=None)
    esc = runner._escolhe_candidato_fallback(
        ('frxEURUSD', 'frxGBPUSD'), aprovados, sem_forcados=True)
    assert esc is not None and esc[0] == 'frxGBPUSD'
