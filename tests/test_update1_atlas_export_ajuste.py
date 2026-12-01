"""update1 (passo 3, Quadro 30/11): export de votos com ajuste REAL do
Atlas pos-direcao consolidada.

Contrato:
- sem `ajuste` o formato legado segue byte-identico (append, ajuste
  0.0/null + motivo exato) — ciclos sem direcao;
- com `ajuste` (dict do _atlas_ajuste_consolidado) a linha registra o
  ajuste REAL e SUBSTITUI a linha legada do MESMO cycle_id (1 linha
  por ciclo; demais linhas e posicoes preservadas);
- ensaio offline do fluxo do loop (export na coleta -> ajuste
  pos-direcao -> re-export) prova o ajuste ponta a ponta ate a
  leitura usada na evidencia de dispatch (_busca_votes_export).
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))

import aceite_1_live_demo as aceite  # noqa: E402

EPOCH = 1795400000.0
DIA = datetime.fromtimestamp(EPOCH, timezone.utc).date().isoformat()

USD_OK = {'available': True, 'label': 'PROXY', 'return': 0.001,
          'as_of_epoch': 1795400000, 'previous_epoch': 1795399940}

RECORDS_CALL = {
    'favor': dict(status='available', action='CALL', confidence=0.8),
    'contra': dict(status='available', action='CALL', confidence=0.6),
    'synthesis': dict(status='available', action='PUT', confidence=0.9),
}

LEITURA = dict(agent='analyst_context_score', role='confidence_modifier',
               available=True, label='PROXY', usd_return=0.001,
               reason='context_available')


def _collected():
    return {'records': {k: dict(v) for k, v in RECORDS_CALL.items()},
            'role_readings': {'analyst_context_score': dict(LEITURA)}}


def _sem_flags(monkeypatch):
    monkeypatch.delenv('ODT_ATLAS_CALIBRA', raising=False)
    monkeypatch.delenv('ODT_STOOQ_FNG', raising=False)
    monkeypatch.delenv('ODT_ATLAS_MOEDAS', raising=False)


def _linhas(tmp_path):
    path = tmp_path / ('votes-utc-%s.jsonl' % DIA)
    return [json.loads(l) for l in
            path.read_text(encoding='utf-8').splitlines()]


def _ajuste():
    return aceite._atlas_ajuste_consolidado(
        RECORDS_CALL, 'CALL', USD_OK, 'frxEURUSD',
        utc=lambda: EPOCH)


def test_sem_ajuste_formato_legado_inalterado(tmp_path, monkeypatch):
    _sem_flags(monkeypatch)
    aceite._export_votes_jsonl(tmp_path, 'EURUSD:100:160', _collected(),
                               utc=lambda: EPOCH)
    linhas = _linhas(tmp_path)
    assert len(linhas) == 1
    atlas = linhas[0]['controles']['analyst_context_score']
    assert atlas['adjustment'] == 0.0
    assert atlas['adjusted_confidence'] is None
    assert atlas['reason'] == 'ajuste_nao_aplicado_neste_caminho'
    assert atlas['leitura_reason'] == 'context_available'
    # append legado: segundo export sem ajuste = 2 linhas (1 por chamada)
    aceite._export_votes_jsonl(tmp_path, 'EURUSD:100:160', _collected(),
                               utc=lambda: EPOCH)
    assert len(_linhas(tmp_path)) == 2


def test_com_ajuste_registra_valor_real(tmp_path, monkeypatch):
    _sem_flags(monkeypatch)
    ajuste = _ajuste()
    assert type(ajuste) is dict and ajuste['adjustment'] != 0.0
    aceite._export_votes_jsonl(tmp_path, 'EURUSD:100:160', _collected(),
                               ajuste=ajuste, utc=lambda: EPOCH)
    linhas = _linhas(tmp_path)
    assert len(linhas) == 1
    atlas = linhas[0]['controles']['analyst_context_score']
    assert abs(atlas['adjustment'] - (-0.05)) < 1e-9
    assert abs(atlas['adjusted_confidence'] - 0.65) < 1e-9
    assert atlas['leitura_reason'] == 'context_available'
    assert 'aplicado' in atlas['rationale']
    assert 'ajuste_nao_aplicado' not in atlas['rationale']


def test_com_ajuste_substitui_linha_do_mesmo_ciclo(tmp_path, monkeypatch):
    _sem_flags(monkeypatch)
    # ciclo A (legado), ciclo B (legado): 2 linhas
    aceite._export_votes_jsonl(tmp_path, 'EURUSD:100:160', _collected(),
                               utc=lambda: EPOCH)
    aceite._export_votes_jsonl(tmp_path, 'EURUSD:200:260', _collected(),
                               utc=lambda: EPOCH)
    # re-escrita pos-direcao do ciclo A com ajuste real
    aceite._export_votes_jsonl(tmp_path, 'EURUSD:100:160', _collected(),
                               ajuste=_ajuste(), utc=lambda: EPOCH)
    linhas = _linhas(tmp_path)
    assert len(linhas) == 2
    assert linhas[0]['cycle_id'] == 'EURUSD:100:160'
    assert linhas[1]['cycle_id'] == 'EURUSD:200:260'
    a = linhas[0]['controles']['analyst_context_score']
    b = linhas[1]['controles']['analyst_context_score']
    assert abs(a['adjustment'] - (-0.05)) < 1e-9
    # ciclo B (sem direcao/sem re-escrita) segue legado
    assert b['adjustment'] == 0.0
    assert b['reason'] == 'ajuste_nao_aplicado_neste_caminho'


def test_com_ajuste_sem_linha_previa_faz_append(tmp_path, monkeypatch):
    _sem_flags(monkeypatch)
    aceite._export_votes_jsonl(tmp_path, 'EURUSD:300:360', _collected(),
                               ajuste=_ajuste(), utc=lambda: EPOCH)
    linhas = _linhas(tmp_path)
    assert len(linhas) == 1
    atlas = linhas[0]['controles']['analyst_context_score']
    assert abs(atlas['adjustment'] - (-0.05)) < 1e-9


def test_ensaio_offline_fluxo_do_loop_ate_a_leitura_de_dispatch(
        tmp_path, monkeypatch):
    """Fluxo exato do loop: (1) coleta exporta legado pre-direcao;
    (2) selecao aprova CALL; (3) ajuste consolidado computado igual a
    _decision_details; (4) re-export substitui a linha; (5) a leitura
    do export usada na evidencia de dispatch (_busca_votes_export)
    devolve o ajuste REAL != 0 para o MESMO ciclo."""
    _sem_flags(monkeypatch)
    cycle_id = 'EURUSD:100:160'
    # (1) coleta (pre-selecao): formato legado
    aceite._export_votes_jsonl(tmp_path, cycle_id, _collected(),
                               utc=lambda: EPOCH)
    # (2)+(3) direcao aprovada + ajuste pos-direcao (como :13015 do loop)
    direction = 'CALL'
    ajuste = aceite._atlas_ajuste_consolidado(
        RECORDS_CALL, direction, USD_OK, 'frxEURUSD',
        utc=lambda: EPOCH)
    assert type(ajuste) is dict
    # (4) re-export pos-direcao
    aceite._export_votes_jsonl(tmp_path, cycle_id, _collected(),
                               ajuste=ajuste, utc=lambda: EPOCH)
    # (5) leitura pelo caminho da evidencia de dispatch
    linha = aceite._busca_votes_export(
        tmp_path, cycle_id=cycle_id,
        decided_at=EPOCH, settled_at=EPOCH + 60)
    assert type(linha) is dict
    atlas = linha['controles']['analyst_context_score']
    assert abs(atlas['adjustment'] - (-0.05)) < 1e-9
    assert abs(atlas['adjusted_confidence'] - 0.65) < 1e-9
    # 1 linha por ciclo no arquivo (substituicao, nao duplicacao)
    assert len(_linhas(tmp_path)) == 1
