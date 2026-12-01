# v22m2e (Driver 20:44): com --smoke-boundaries N>1, um ciclo concluido
# SEM sair NAO recoleta na MESMA borda — estaciona ate a proxima
# (entry_s distinto) com evento observavel waiting_next_edge, e o
# controlador corta nessa espera. Teste funcional com eventos
# sinteticos (harness de integracao + relogio fake). Teste NOVO;
# nenhum teste antigo alterado.
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner
import test_aceite1_fixes_driver as fixes


@pytest.mark.asyncio
async def test_smoke_duas_bordas_estaciona_sem_recoletar_na_mesma(
        tmp_path, monkeypatch, capsys):
    ws_holder = {}
    clock = {'t': 1000770.0}  # E-30s da borda 1000800 (grade 900s)
    stop_flag = {'stop': False}
    kwargs = fixes._integration_kwargs(tmp_path, monkeypatch, ws_holder,
                                       clock, True)
    kwargs['argv'] = kwargs['argv'] + ['--v20-smoke', '--feed-tick-log',
                                       '--smoke-boundaries', '2']
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    assert code == 0, capsys.readouterr().out
    eventos = [json.loads(l) for l in
               (tmp_path / 'work' / 'feed-ticks.jsonl').read_text(
                   encoding='utf-8').splitlines() if l.strip()]
    ciclos = [e for e in eventos if e.get('type') == 'CYCLE']
    starts = [e['entry_s'] for e in ciclos if e['phase'] == 'collect_start']
    dones = [e for e in ciclos if e['phase'] == 'cycle_done']
    esperas = [e for e in ciclos if e['phase'] == 'waiting_next_edge']
    # Cada borda coletada UMA vez, entry_s DISTINTOS e consecutivos na
    # grade de 900s — nunca recoleta na MESMA borda (bug 20:44). O
    # pronto() do v22m2c conta BORDAS CRUZADAS da grade desde o inicio;
    # o ciclo conclui em E-5 (antes de cruzar a propria linha), entao
    # N=2 cruza a 2a linha no 3o ciclo — aqui: 3 coletas, 2 esperas.
    assert starts == [1000800, 1001700, 1002600], starts
    assert len(set(starts)) == len(starts)
    assert all(b - a == 900 for a, b in zip(starts, starts[1:]))
    # PROPRIEDADE CENTRAL (bug 20:44): depois de QUALQUER cycle_done de
    # uma borda, NUNCA ha outro collect_start da MESMA borda — so da
    # proxima. (cycle_done sai de varios sites por ciclo; o que conta e
    # a ordem collect -> done -> waiting -> collect da proxima.)
    fases = [(e['phase'], e.get('entry_s')) for e in ciclos]
    # estacionamento por borda concluida SEM sair (1+ por simbolo/site),
    # sempre apontando a PROXIMA borda — nunca a mesma
    for i in range(2):
        esp_i = [e for e in esperas if e['entry_s'] == starts[i]]
        assert esp_i, esperas
        assert all(e['next_entry_s'] == starts[i + 1] for e in esp_i)
    assert not [e for e in esperas if e['entry_s'] == starts[2]]
    for i in range(2):
        i_wait = fases.index(('waiting_next_edge', starts[i]))
        assert fases.index(('collect_start', starts[i])) < i_wait
        assert fases.index(('cycle_done', starts[i])) < i_wait
        assert i_wait < fases.index(('collect_start', starts[i + 1])), fases
        assert all(ph != 'collect_start' or en != starts[i]
                   for ph, en in fases[i_wait:]), fases
