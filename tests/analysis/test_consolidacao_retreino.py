"""Testes da consolidacao do retreino cronologico por bucket mensal
(item 26).

O modulo SO LE o relatorio versionado: por_janela extrai o total do
bloco sem recomputar; por_par soma n/wins exatos e calcula Wilson e
breakeven agregado; a consistencia expoe qualquer divergencia. Fixtures
SINTETICAS para a conta; o relatorio real commitado em analysis/ e
usado so como leitura de consistencia (numeros mensais intocados).
"""
import json
from pathlib import Path

import pytest

from analysis import consolidacao_retreino as cr

RELATORIO_REAL = (
    Path(__file__).resolve().parents[2]
    / "analysis" / "relatorio-retreino-cronologico-20261210.json"
)

BE = 0.5714285714285714  # 1 / 1.75, payout TOTAL


def _total(n, wins, be=BE, conclusao='abaixo', flag=None):
    acerto = (wins / n) if n else None
    return {'n': n, 'wins': wins, 'acerto': acerto, 'breakeven': be,
            'ic_inf': 0.4 if n else None, 'ic_sup': 0.5 if n else None,
            'conclusao': conclusao,
            'amostra_insuficiente': (n < 30) if flag is None else flag}


def _versao(rotulo, total, por_par, parcial=False):
    return {'versao': 'v?', 'rotulo': rotulo, 'inicio': 0, 'fim': 1,
            'parcial': parcial,
            'bloco': {'total': total, 'por_par': por_par}}


def _rel(versoes, total_final):
    return {'fonte': 'sintetico', 'janela': {'primeiro': 'x', 'ultimo': 'y'},
            'payout': 1.75, 'payout_convencao': 'TOTAL',
            'schema_version': 1, 'versoes': versoes,
            'total_final': total_final,
            'ops_excluidas_limite': {'n': 0, 'wins': 0}}


def _rel_2meses():
    v1 = _versao('2026-06', _total(100, 48), {
        'frxEURUSD': _total(60, 30), 'frxAUDJPY': _total(40, 18)})
    v2 = _versao('2026-07', _total(200, 96), {
        'frxEURUSD': _total(120, 58), 'frxAUDJPY': _total(80, 38)})
    return _rel([v1, v2], {'n': 300, 'wins': 144, 'acerto': 0.48,
                           'breakeven': BE, 'ic_inf': 0.4, 'ic_sup': 0.5,
                           'conclusao': 'abaixo'})


def test_bucket_vazio_sem_amostra_sem_esconder():
    rel = _rel_2meses()
    rel['versoes'].append(_versao('2026-08', _total(0, 0), {
        'frxEURUSD': _total(0, 0), 'frxAUDJPY': _total(0, 0)}))
    rel['total_final'] = {'n': 300, 'wins': 144, 'acerto': 0.48,
                          'breakeven': BE, 'ic_inf': 0.4, 'ic_sup': 0.5,
                          'conclusao': 'abaixo'}
    out = cr.relatorio(rel)
    vazio = out['por_janela'][2]
    assert vazio['n'] == 0 and vazio['wins'] == 0
    assert vazio['acerto'] is None and vazio['ic_inf'] is None
    assert vazio['conclusao'] == 'sem_amostra'
    assert vazio['amostra_insuficiente'] is True
    assert out['por_janela_por_par'][4]['conclusao'] == 'sem_amostra'
    assert out['por_janela_por_par'][4]['n'] == 0


def test_bucket_n_menor_que_30_marcado_sem_esconder():
    rel = _rel_2meses()
    rel['versoes'].append(_versao('2026-08', _total(29, 15), {
        'frxEURUSD': _total(29, 15), 'frxAUDJPY': _total(0, 0)}))
    rel['total_final'] = {'n': 329, 'wins': 159, 'acerto': 159 / 329,
                          'breakeven': BE, 'ic_inf': 0.4, 'ic_sup': 0.5,
                          'conclusao': 'abaixo'}
    out = cr.relatorio(rel)
    pequeno = out['por_janela'][2]
    assert pequeno['n'] == 29 and pequeno['wins'] == 15
    assert pequeno['amostra_insuficiente'] is True
    assert pequeno['conclusao'] == 'abaixo'  # marcado, nao escondido
    assert out['consistencia']['ok'] is True


def test_bucket_n30_limite_nao_marcado():
    rel = _rel_2meses()
    rel['versoes'].append(_versao('2026-08', _total(30, 15), {
        'frxEURUSD': _total(30, 15), 'frxAUDJPY': _total(0, 0)}))
    rel['total_final'] = {'n': 330, 'wins': 159, 'acerto': 159 / 330,
                          'breakeven': BE, 'ic_inf': 0.4, 'ic_sup': 0.5,
                          'conclusao': 'abaixo'}
    out = cr.relatorio(rel)
    assert out['por_janela'][2]['amostra_insuficiente'] is False


def test_agregacao_por_par_soma_exata_n_wins():
    out = cr.relatorio(_rel_2meses())
    pares = {p['par']: p for p in out['por_par']}
    assert pares['frxEURUSD']['n'] == 180
    assert pares['frxEURUSD']['wins'] == 88
    assert pares['frxEURUSD']['acerto'] == pytest.approx(88 / 180)
    assert pares['frxAUDJPY']['n'] == 120
    assert pares['frxAUDJPY']['wins'] == 56
    assert pares['frxAUDJPY']['acerto'] == pytest.approx(56 / 120)
    # breakeven agregado: payout constante 1.75 => 1/1.75
    assert pares['frxEURUSD']['breakeven'] == pytest.approx(BE)
    assert pares['frxAUDJPY']['breakeven'] == pytest.approx(BE)
    # Wilson a partir de (wins, n): IC contem o acerto, conclusao coerente
    eurusd = pares['frxEURUSD']
    assert eurusd['ic_inf'] < eurusd['acerto'] < eurusd['ic_sup']
    assert eurusd['conclusao'] == 'abaixo'


def test_breakeven_agregado_ponderado_por_n():
    # meses com payouts diferentes: be 0.5 (payout 2.0) e 2/3 (payout 1.5)
    v1 = _versao('2026-06', _total(100, 48, be=0.5), {
        'frxEURUSD': _total(100, 48, be=0.5)})
    v2 = _versao('2026-07', _total(300, 150, be=2 / 3), {
        'frxEURUSD': _total(300, 150, be=2 / 3)})
    rel = _rel([v1, v2], {'n': 400, 'wins': 198, 'acerto': 0.495,
                          'breakeven': 0.6, 'ic_inf': 0.4, 'ic_sup': 0.5,
                          'conclusao': 'abaixo'})
    out = cr.relatorio(rel)
    # be = N / (n1/be1 + n2/be2) = 400 / (100/0.5 + 300/(2/3)) = 400/650
    assert out['por_par'][0]['breakeven'] == pytest.approx(400 / 650)
    assert out['total_consolidado']['breakeven'] == pytest.approx(400 / 650)


def test_numeros_mensais_inalterados():
    rel = _rel_2meses()
    out = cr.relatorio(rel)
    assert out['por_janela'][0]['n'] == 100
    assert out['por_janela'][0]['wins'] == 48
    assert out['por_janela'][0]['acerto'] == pytest.approx(0.48)
    assert out['por_janela'][0]['breakeven'] == pytest.approx(BE)
    assert out['por_janela'][0]['ic_inf'] == 0.4
    assert out['por_janela'][0]['ic_sup'] == 0.5
    assert out['por_janela'][0]['conclusao'] == 'abaixo'
    assert out['por_janela'][1]['n'] == 200
    assert out['por_janela'][1]['wins'] == 96
    assert out['por_janela_por_par'][0]['par'] == 'frxAUDJPY'
    assert out['por_janela_por_par'][0]['n'] == 40
    assert out['por_janela_por_par'][0]['wins'] == 18


def test_consistencia_ok_soma_blocos_igual_total_final():
    out = cr.relatorio(_rel_2meses())
    assert out['consistencia']['ok'] is True
    assert out['consistencia']['divergencias'] == []
    assert out['consistencia']['soma_blocos_n'] == 300
    assert out['consistencia']['soma_blocos_wins'] == 144
    assert out['total_consolidado']['n'] == 300
    assert out['total_consolidado']['wins'] == 144


def test_consistencia_divergencia_reportada_nunca_escondida():
    rel = _rel_2meses()
    rel['total_final'] = {'n': 301, 'wins': 144, 'acerto': 0.48,
                          'breakeven': BE, 'ic_inf': 0.4, 'ic_sup': 0.5,
                          'conclusao': 'abaixo'}
    out = cr.relatorio(rel)
    assert out['consistencia']['ok'] is False
    assert any('301' in d for d in out['consistencia']['divergencias'])
    assert out['total_consolidado']['n'] == 300  # soma dos blocos, intacta


def test_consistencia_flag_divergente_reportada():
    rel = _rel_2meses()
    rel['versoes'][0]['bloco']['total'] = _total(100, 48, flag=False)
    # n=100 nao e insuficiente, mas a flag registrada diz True
    rel['versoes'][0]['bloco']['total']['amostra_insuficiente'] = True
    out = cr.relatorio(rel)
    assert out['consistencia']['ok'] is False
    assert any('amostra_insuficiente' in d
               for d in out['consistencia']['divergencias'])


def test_relatorio_invalido_falha_fechado():
    with pytest.raises(ValueError):
        cr.carrega_relatorio('/nao/existe.json')
    with pytest.raises(ValueError):
        cr.relatorio({'versoes': []})
    with pytest.raises(ValueError):
        cr.relatorio({'versoes': [{'bloco': {'total': {'n': 5, 'wins': 9},
                                             'por_par': {}}}],
                      'total_final': {'n': 5, 'wins': 5}})


def test_relatorio_real_consistencia_e_numeros():
    rel = json.loads(RELATORIO_REAL.read_text(encoding='utf-8'))
    out = cr.relatorio(rel)
    assert out['consistencia']['ok'] is True
    assert out['consistencia']['soma_blocos_n'] == 306112
    assert out['consistencia']['soma_blocos_wins'] == 151084
    assert out['total_consolidado']['n'] == 306112
    assert len(out['por_janela']) == 7
    assert [j['n'] for j in out['por_janela']] == [
        38905, 52680, 48111, 50605, 50349, 48410, 17052]
    assert [j['wins'] for j in out['por_janela']] == [
        19282, 26086, 23723, 24728, 24885, 24038, 8342]
    assert len(out['por_par']) == 25
    assert sum(p['n'] for p in out['por_par']) == 306112
    assert sum(p['wins'] for p in out['por_par']) == 151084
    assert len(out['por_janela_por_par']) == 7 * 25
    eurusd = next(p for p in out['por_par'] if p['par'] == 'frxEURUSD')
    assert eurusd['acerto'] == pytest.approx(
        eurusd['wins'] / eurusd['n'])
    assert eurusd['breakeven'] == pytest.approx(BE)


def test_cli_escreve_json_e_md(tmp_path):
    saida = tmp_path / 'item26'
    rc = cr.main(['--relatorio', str(RELATORIO_REAL), '--saida',
                  str(saida)])
    assert rc == 0
    rel = json.loads((saida / 'relatorio.json').read_text(encoding='utf-8'))
    assert rel['consistencia']['ok'] is True
    md = (saida / 'relatorio.md').read_text(encoding='utf-8')
    assert 'Por janela mensal (bloco' in md
    assert '306112' in md and 'frxEURUSD' in md
    assert 'Consistencia' in md


def test_cli_relatorio_invalido_retorna_1(tmp_path):
    assert cr.main(['--relatorio', '/nao/existe.json', '--saida',
                    str(tmp_path)]) == 1
