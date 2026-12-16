"""Fiacao da votacao paralela (#500) no pipeline da borda (item 1).

Prova no runner real (harness multi-par do item 8, DEMO fake):
- simultaneidade: votos de pares distintos em voo ao mesmo tempo;
- decisao igual: mesmos votos, lote paralelo vs votacao sequencial
  (shim) compram os mesmos pares na mesma ordem;
- erro isolado: prep de um par explodindo nao derruba os demais.
"""
import asyncio
import json
import sqlite3

import pytest
import tests.test_aceite1_live_dry_run as dry
from tests.relogio_fixture_290 import (  # noqa: F401
    _sem_monotonic_real, estado_relogio_limpo, relogio_fake,
)
from tests.test_item8_e2e_pesado import (
    E, RX, SIMBOLOS3, LLM3, _excl, _feeds, _llm_por_simbolo, _run_multi,
)

import scripts.aceite_1_live_demo as runner


async def _roda_3(tmp_path, monkeypatch, capsys, relogio):
    return await _run_multi(
        tmp_path, monkeypatch, capsys, relogio, feeds=_feeds(SIMBOLOS3),
        rx_schedule=RX, bar_schedule=(),
        poc_overrides={804 + i: dict(status='open', is_sold=0)
                       for i in range(3)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25',
                    '--universo-forex-25', '--excluir-symbols',
                    _excl(SIMBOLOS3)),
        stop_at_clock=E + 120, forex_extra=frozenset(SIMBOLOS3),
        avanca_nao_principal=False)


def _comprados(buys_req):
    return [r['buy'].removeprefix('p-') for r in buys_req]


@pytest.mark.asyncio
async def test_votacao_da_borda_simultanea_entre_pares(
        tmp_path, monkeypatch, capsys, relogio_fake):
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    ativos = set()
    pico = {'n': 0}

    async def complete(self, system, user, model):
        achado = next((s for s in SIMBOLOS3
                       if ('Ativo: ' + s) in user), None)
        if achado is not None:
            ativos.add(achado)
            pico['n'] = max(pico['n'], len(ativos))
        try:
            await asyncio.sleep(0.05)
        finally:
            ativos.discard(achado)
        direction, conf = LLM3.get(achado, ('CALL', 0.9))
        return json.dumps({'direction': direction, 'confidence': conf,
                           'rationale': 'fixture'})

    monkeypatch.setattr(dry.FakeLlm, 'complete', complete)
    code, buy_at, buys_req, out = await _roda_3(
        tmp_path, monkeypatch, capsys, relogio_fake)
    diag = repr((pico, len(buy_at), out))
    # Votos de pelo menos 2 pares distintos em voo ao mesmo tempo:
    # sequencial nunca passa de 1 par por vez.
    assert pico['n'] >= 2, diag
    assert len(buy_at) == 3, diag
    assert set(_comprados(buys_req)) == set(SIMBOLOS3), diag


@pytest.mark.asyncio
async def test_decisao_igual_paralelo_vs_sequencial_mesmos_votos(
        tmp_path, monkeypatch, capsys, relogio_fake):
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    vistos = []
    _llm_por_simbolo(monkeypatch, LLM3, vistos)
    (tmp_path / 'par').mkdir()
    code_p, buy_p, req_p, out_p = await _roda_3(
        tmp_path / 'par', monkeypatch, capsys, relogio_fake)

    async def votar_sequencial(simbolos, votar, **kw):
        # Mesmo contrato do votar_top_n, um par por vez.
        return {s: ('ok', await votar(s)) for s in simbolos}

    monkeypatch.setattr(runner, 'votar_top_n', votar_sequencial)
    (tmp_path / 'seq').mkdir()
    code_s, buy_s, req_s, out_s = await _roda_3(
        tmp_path / 'seq', monkeypatch, capsys, relogio_fake)

    diag = repr((_comprados(req_p), _comprados(req_s), out_p, out_s))
    assert code_p == code_s, diag
    assert _comprados(req_p) == _comprados(req_s), diag
    assert len(buy_p) == len(buy_s) == 3, diag
    for sub in ('par', 'seq'):
        with sqlite3.connect(tmp_path / sub / 'a.sqlite') as conn:
            linhas = conn.execute(
                'SELECT s.symbol, d.direction FROM decisions d '
                'JOIN signals s ON s.id=d.signal_id '
                'ORDER BY s.symbol').fetchall()
        assert linhas == [(s, 'CALL') for s in sorted(SIMBOLOS3)], (
            sub, linhas, diag)


@pytest.mark.asyncio
async def test_erro_de_prep_isolado_por_par_no_lote(
        tmp_path, monkeypatch, capsys, relogio_fake):
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    vistos = []
    _llm_por_simbolo(monkeypatch, LLM3, vistos)
    contextos_real = dry._fake_contexts

    def contextos_com_falha(agents, feeds):
        if 'frxGBPJPY' in feeds:
            raise RuntimeError('falha fixture de prep')
        return contextos_real(agents, feeds)

    monkeypatch.setattr(dry, '_fake_contexts', contextos_com_falha)
    code, buy_at, buys_req, out = await _roda_3(
        tmp_path, monkeypatch, capsys, relogio_fake)
    diag = repr((len(buy_at), _comprados(buys_req), out))
    # O par que explodiu no prep nao derruba os demais do lote.
    assert set(_comprados(buys_req)) == {'frxEURCHF', 'frxAUDCAD'}, diag
    clog = [json.loads(l) for l in (
        tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()
        if l.strip()]
    falhas = [r for r in clog
              if r.get('gate_reason') == 'vote_collection_failed'
              and r.get('symbol') == 'frxGBPJPY']
    assert len(falhas) == 1, (falhas, diag)
