"""v22x37zz4: marcas do estudo base M15 + log de payouts por borda.
So observacao: decisoes e caches IDENTICOS com o log funcionando ou
falhando; nenhum levanta."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v22x36f_base_study_wiring as W  # noqa: E402
import scripts.aceite_1_live_demo as a1  # noqa: E402


def _roda_estudo(work, monkeypatch, dia='2026-11-24'):
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    velas = W._velas()
    slot = {'mono': None, 'symbol': None}
    asyncio.run(a1._estudo_base_atualiza(
        slot, 'frxEURUSD', work, monotonic=lambda: 0.0,
        utc_fn=lambda: dia,
        connect_fn=lambda _u, **_k: W._RespWS(W._resp_candles(velas))))
    return slot


def _linhas(p):
    return [json.loads(x) for x in Path(p).read_text().splitlines()]


def test_marcas_inicio_coleta_compute_gravado_e_cache_hit(tmp_path,
                                                         monkeypatch):
    _roda_estudo(tmp_path, monkeypatch)
    ev = _linhas(tmp_path / 'base-study-marcas.jsonl')
    assert [e['evento'] for e in ev] == [
        'inicio', 'coleta_fim', 'compute_fim', 'gravado']
    assert all(e['symbol'] == 'frxEURUSD' and e['epoch'] > 0 for e in ev)
    assert all('ws_mb' in e and 'ram_sistema_pct' in e for e in ev)
    assert ev[1]['coleta_s'] >= 0 and ev[1]['velas'] > 200
    assert ev[2]['compute_s'] >= 0 and ev[2]['ok'] is True
    assert ev[3]['celulas'] > 0
    # segundo dia igual: cache_hit marcado, sem novo fetch
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    asyncio.run(a1._estudo_base_atualiza(
        {'mono': None, 'symbol': None}, 'frxEURUSD', tmp_path,
        monotonic=lambda: 9e9, utc_fn=lambda: '2026-11-24',
        connect_fn=lambda *a, **k: (_ for _ in ()).throw(RuntimeError())))
    assert _linhas(tmp_path / 'base-study-marcas.jsonl')[-1]['evento'] \
        == 'cache_hit'


def test_cache_identico_com_marcas_funcionando_ou_falhando(tmp_path,
                                                          monkeypatch):
    ok, ruim = tmp_path / 'ok', tmp_path / 'ruim'
    ok.mkdir()
    ruim.mkdir()
    (ruim / 'base-study-marcas.jsonl').mkdir()  # marca falha (OSError)
    _roda_estudo(ok, monkeypatch)
    _roda_estudo(ruim, monkeypatch)
    a = (ok / 'base-study' / 'frxEURUSD.json').read_text()
    b = (ruim / 'base-study' / 'frxEURUSD.json').read_text()
    assert a == b and json.loads(a)['study']


def test_payout_log_append_only_formato_e_nunca_levanta(tmp_path):
    a1._payout_log_append(tmp_path, 'frxEURUSD', 1.85, utc=lambda: 1000.9)
    a1._payout_log_append(tmp_path, 'frxAUDCAD', 1.71, utc=lambda: 1001)
    l = _linhas(tmp_path / 'payouts-borda.jsonl')
    assert l[0] == {'epoch': 1000, 'payout_gross': 1.85,
                    'payout_liquido': 0.85, 'symbol': 'frxEURUSD'}
    assert len(l) == 2
    for ruim in (None, 'x', True, float('nan'), float('inf')):
        a1._payout_log_append(tmp_path, 'frxEURUSD', ruim)
    assert len(_linhas(tmp_path / 'payouts-borda.jsonl')) == 2
    a1._payout_log_append(tmp_path / 'nao' / 'existe', 'frxEURUSD', 1.8)
    (tmp_path / 'd').mkdir()
    (tmp_path / 'd' / 'payouts-borda.jsonl').mkdir()
    a1._payout_log_append(tmp_path / 'd', 'frxEURUSD', 1.8)  # OSError


def test_payout_log_nao_altera_o_feed_nem_o_valor(tmp_path):
    class Feed:
        _odt_gross_payout = 1.77
    f = Feed()
    r = a1._payout_log_append(tmp_path, 'frxEURUSD', f._odt_gross_payout)
    assert r is None and f._odt_gross_payout == 1.77


def test_chamadas_no_runner_sao_so_expressao_apos_a_sonda():
    import ast
    fonte = (Path(a1.__file__)).read_text(encoding='utf-8')
    arvore = ast.parse(fonte)
    achados = 0
    for no in ast.walk(arvore):
        if isinstance(no, ast.Expr) and isinstance(no.value, ast.Call) \
                and getattr(no.value.func, 'id', '') == '_payout_log_append':
            achados += 1  # resultado nunca usado: nao decide nada
    usados = fonte.count('_payout_log_append(')
    # update1 (decisão registrada): 3 chamadas - o commit 83cb0f1f (v22x37zz28,
    # sonda de payout em rodizio, mudanca JA decidida e mergeada) adicionou
    # a 3a chamada EXPRESSAO sem atualizar esta guarda. As 3 seguem
    # expressao pura (resultado nunca usado), como a guarda exige.
    assert achados == 3 and usados == 4  # 3 chamadas + a definicao
