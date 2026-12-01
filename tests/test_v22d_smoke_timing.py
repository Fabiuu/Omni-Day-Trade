# v22d (Driver, omissao apontada na revisao; o dono: coleta_span_s
# no resultado do smoke): o relatorio do smoke TEM que trazer os
# timestamps da coleta (inicio/fim, janela e duracao total) — o runner
# monta smoke_timing apos a coleta e o _smoke_vote_report publica.
# Testes NOVOS; nenhum teste antigo foi alterado.
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner
import test_aceite1_fixes_driver as fixes


def _view_envelope():
    class E:
        def __init__(self, **kw):
            self.__dict__.update(kw)
    return {'envelope': type('Env', (), dict(agents=[
        E(id='favor', status='available', action='CALL', confidence=0.5,
          reason_code='call')]))()}


def test_relatorio_smoke_publica_timestamps_quando_ha_timing():
    timing = dict(collection_start_ts=1000740.0, collection_end_ts=1000742.5,
                  window_start_ts=1000740.0, window_end_ts=1000800.0)
    rep = runner._smoke_vote_report(_view_envelope(), [], 'fake',
                                    timing=timing)
    assert rep['collection_start_ts'] == 1000740.0
    assert rep['collection_end_ts'] == 1000742.5
    assert rep['window_start_ts'] == 1000740.0
    assert rep['window_end_ts'] == 1000800.0
    assert rep['coleta_total_s'] == 2.5


def test_relatorio_smoke_sem_timing_omite_os_campos():
    # Compatibilidade: chamadores sem timing (ex.: gate tokei antes da
    # coleta) NAO ganham os campos — nunca inventados.
    rep = runner._smoke_vote_report(_view_envelope(), [], 'fake')
    for campo in ('collection_start_ts', 'collection_end_ts',
                  'window_start_ts', 'window_end_ts', 'coleta_total_s'):
        assert campo not in rep


@pytest.mark.asyncio
async def test_smoke_v20_no_runner_imprime_timestamps_da_coleta(
        tmp_path, monkeypatch, capsys):
    """Caminho REAL: 1 ciclo --v20-smoke no harness de integracao — o
    relatorio impresso traz inicio/fim da coleta, janela, duracao total
    e coleta_span_s (dono)."""
    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}
    kwargs = fixes._integration_kwargs(tmp_path, monkeypatch, ws_holder,
                                       clock, True)
    kwargs['argv'] = kwargs['argv'] + ['--v20-smoke']
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    out = capsys.readouterr().out
    dec = json.JSONDecoder()
    rep, _ = dec.raw_decode(out.lstrip())
    assert code == 0, out
    inicio = rep['collection_start_ts']
    fim = rep['collection_end_ts']
    assert 1000740.0 <= inicio <= fim <= rep['window_end_ts']
    assert rep['window_start_ts'] == rep['window_end_ts'] - 60
    assert rep['coleta_total_s'] == round(fim - inicio, 1)
    assert 'coleta_span_s' in rep
