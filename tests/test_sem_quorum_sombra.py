"""Sem quorum nao opera, vai pra sombra (chave ligada na engrenagem).

Replay do journal DEMO real que motivou a frente: recorte sem quorum
n=37, acerto 35,1% (Wilson 95% teto 51,2% < breakeven 53,9% do
recorte), P/L -12,97; remover o recorte melhora o EV/op do total de
-0,289 para -0,220 (+0,069/op). Criterio definido antes do replay:
n>=30, teto Wilson abaixo do breakeven e melhora >= 0,05/op.

Provas: padrao de fabrica DESLIGADO (frente 5, opt-in), sombra persistida
stake 0 contada pelo medidor, lado medido sem autorizar entrada,
fallback sem candidato aprovado nao compra sem quorum e candidato
aprovado com quorum segue despachavel.
"""
import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

import scripts.aceite_1_live_demo as runner
import scripts.acerto_direcional as ad
from engine.storage.ajustes_demo import PADRAO, le_toggles

_TIMER = Path(__file__).with_name('test_v22x37b_timer_e8.py')
_spec = importlib.util.spec_from_file_location('aceite1_timer_sq', _TIMER)
tmr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tmr)

EPOCH = 1_800_000_000
DEMO = {'environment': 'demo', 'verified': True, 'account_type': 'demo'}


def _conn(tmp_path):
    conn = sqlite3.connect(str(tmp_path / 'run.sqlite'),
                           isolation_level=None)
    conn.executescript(runner.SCHEMA_SQL.read_text(encoding='utf-8'))
    return conn


def test_padrao_de_fabrica_sem_forcadas_desligado(tmp_path):
    # Frente 5: ausente/invalido = DESLIGADO de fabrica; so True
    # explicito da engrenagem manda sem quorum pra sombra.
    assert PADRAO['demo96_sem_entradas_forcadas'] is False
    assert le_toggles(tmp_path)['demo96_sem_entradas_forcadas'] is False
    (tmp_path / 'config-local.json').write_text(
        '{invalido', encoding='utf-8')
    assert le_toggles(tmp_path)['demo96_sem_entradas_forcadas'] is False
    (tmp_path / 'config-local.json').write_text(json.dumps(
        {'demo96_sem_entradas_forcadas': True}), encoding='utf-8')
    assert le_toggles(tmp_path)['demo96_sem_entradas_forcadas'] is True
    from engine.api import config_local
    assert config_local._PREFS_PADRAO[
        'demo96_sem_entradas_forcadas'] is False


def test_sombra_sem_quorum_persistida_e_contada(tmp_path):
    conn = _conn(tmp_path)
    out = runner._persist_sombra_sem_quorum(
        conn, symbol='frxEURUSD', direction='PUT', epoch=EPOCH,
        regime='sideways')
    assert out is not None and out is not False
    rows = conn.execute(
        'SELECT d.direction, d.approved, d.stake, d.reasons, d.conta'
        ' FROM decisions d JOIN signals s ON s.id = d.signal_id'
        ' WHERE s.symbol = ?', ('frxEURUSD',)).fetchall()
    assert len(rows) == 1
    direction, approved, stake, reasons, conta = rows[0]
    assert (direction, approved, stake, conta) == ('PUT', 1, 0, 'DEMO')
    assert 'sombra_3b_sem_quorum_sombra' in reasons
    # Idempotente por (par, borda): segunda chamada nao duplica.
    assert runner._persist_sombra_sem_quorum(
        conn, symbol='frxEURUSD', direction='PUT', epoch=EPOCH) is None
    assert conn.execute('SELECT COUNT(*) FROM decisions').fetchone()[0] == 1
    # Medidor conta o motivo separado.
    sombras = ad.carrega_sombras_3b(conn)
    assert sombras['sem_quorum_sombra'] == [('frxEURUSD', EPOCH, 'PUT')]
    # Sem lado mensuravel nao persiste; falha nao levanta (False).
    assert runner._persist_sombra_sem_quorum(
        conn, symbol='frxGBPUSD', direction=None, epoch=EPOCH) is None
    conn.close()
    assert runner._persist_sombra_sem_quorum(
        conn, symbol='frxGBPUSD', direction='CALL', epoch=EPOCH) is False


def _lado_sombra(records, *, auth=DEMO, symbol='frxEURUSD', close=0.9):
    fechado = SimpleNamespace(open=1, close=close)
    return runner._lado_sombra_sem_quorum(
        SimpleNamespace(perfil_demo_96=True), auth,
        {'demo96_sem_entradas_forcadas': True}, records, [],
        symbol=symbol, ordem_borda=('frxEURUSD',),
        ranking_borda=('frxEURUSD',),
        snapshot={'candle_batch': SimpleNamespace(closed=[fechado])})


def test_lado_da_sombra_maioria_e_candle_sem_voto():
    votos = {'a': {'status': 'available', 'action': 'PUT',
                   'confidence': 0.6},
             'b': {'status': 'available', 'action': 'PUT',
                   'confidence': 0.5},
             'c': {'status': 'available', 'action': 'CALL',
                   'confidence': 0.9}}
    assert _lado_sombra(votos) == 'PUT'
    # Sem voto: ultimo candle do par elegivel, mesmo com o
    # interruptor ligado (so medicao, nunca entrada).
    assert _lado_sombra({}) == 'PUT'
    assert _lado_sombra({}, close=1.1) == 'CALL'
    # Fora de DEMO verificado: fail-closed, sem lado de candle.
    real = {'environment': 'real', 'verified': True,
            'account_type': 'real'}
    assert _lado_sombra({}, auth=real) is None
    # A variante de entrada segue bloqueada com o interruptor ligado.
    assert runner._lado_demo96_sem_voto(
        SimpleNamespace(perfil_demo_96=True), DEMO,
        {'demo96_sem_entradas_forcadas': True}, {},
        symbol='frxEURUSD', ordem_borda=('frxEURUSD',),
        ranking_borda=('frxEURUSD',),
        snapshot={'candle_batch': SimpleNamespace(
            closed=[SimpleNamespace(open=1, close=0.9)])}) is None


def _ap(direction, quorum_forcado=None):
    return dict(direction=direction, collected={}, selection=None,
                quorum_forcado=quorum_forcado,
                desempate='maioria' if quorum_forcado else None)


def test_fallback_sem_aprovado_nao_compra_sem_quorum():
    aprovados = {'frxEURUSD': _ap('PUT', quorum_forcado='PUT')}
    # Chave ligada: forcado sem quorum nunca e o candidato.
    assert runner._escolhe_candidato_fallback(
        ('frxEURUSD',), aprovados, sem_forcados=True) is None
    # O forcado segue localizavel so pra sombra medida.
    assert runner._candidato_forcado_fallback(
        ('frxEURUSD',), aprovados) == ('frxEURUSD', 'PUT')
    # Opt-out explicito da engrenagem mantem a mecanica legada.
    esc = runner._escolhe_candidato_fallback(
        ('frxEURUSD',), aprovados, sem_forcados=False)
    assert esc is not None and esc[0] == 'frxEURUSD'


def test_fallback_com_quorum_segue_operando():
    # Aprovado com quorum atras do forcado no ranking: despacha ele.
    aprovados = {'frxEURUSD': _ap('PUT', quorum_forcado='PUT'),
                 'frxGBPUSD': _ap('CALL')}
    esc = runner._escolhe_candidato_fallback(
        ('frxEURUSD', 'frxGBPUSD'), aprovados, sem_forcados=True)
    assert esc is not None
    assert esc[0] == 'frxGBPUSD' and esc[1] == 'CALL'


@pytest.mark.asyncio
async def test_fluxo_real_chave_ligada_sem_quorum_vira_sombra(
        tmp_path, monkeypatch, capsys):
    # Cenario sem voto com a chave LIGADA na engrenagem (padrao de
    # fabrica e desligado, frente 5): a borda sem quorum vira sombra
    # persistida, sem compra forcada; borda com quorum opera.
    _work = tmp_path / 'work'
    _work.mkdir(parents=True, exist_ok=True)
    (_work / 'config-local.json').write_text(json.dumps(
        {'demo96_sem_entradas_forcadas': True}), encoding='utf-8')
    _, out, linhas = await tmr._run_cenario_saida(
        tmp_path, monkeypatch, capsys, 'orcamento',
        forcar_entradas=False)
    razoes = [l.get('gate_reason') for l in linhas]
    assert 'sem_quorum_sombra' in razoes, razoes
    assert 'FALLBACK_FORCADO' not in razoes, razoes
    # A borda sem quorum nao despacha: sombra vem antes de qualquer
    # dispatch (compra posterior so com quorum, provado abaixo).
    if 'dispatch_validated' in razoes:
        assert razoes.index('sem_quorum_sombra') < razoes.index(
            'dispatch_validated')
    with closing(sqlite3.connect(
            (tmp_path / 'a.sqlite').as_uri() + '?mode=ro',
            uri=True)) as conn:
        sombras = conn.execute(
            "SELECT COUNT(*) FROM decisions WHERE stake = 0"
            " AND reasons LIKE '%sombra_3b_sem_quorum_sombra%'"
        ).fetchone()[0]
        forcadas = conn.execute(
            "SELECT COUNT(*) FROM decisions WHERE stake > 0"
            " AND reasons LIKE '%quorum=nao%'").fetchone()[0]
    assert sombras >= 1
    # Nenhuma compra forcada sem quorum com a chave ligada.
    assert forcadas == 0
