"""t1d (decisão registrada, item 3; Driver 03:00): REGRESSAO DINAMICA do
ensaio 1 — o RUNNER REAL roda offline com os doubles versionados de
tests/test_aceite1_live_dry_run.py (WS/LLM/feed), com --dry-dispatch e
--export-votes-jsonl, e o checker do ensaio confere os ARQUIVOS QUE O
RUNNER GEROU (SQLite, cycle-log, votes). Nada de fixture escrita a mao
neste teste: a saida gravada pelo runner real e a entrada do checker.

Garantias: dry para ANTES de qualquer frame BUY (0 ordens, intent
resolved_no_buy), atraso_s gravado na linha dispatch_validated, e os 11
papeis cobertos na MESMA cycle_id: 9 votantes CALL/PUT + gate do Tokei
(pass e reason) + modificador do Atlas (valor aplicado) no bloco
separado 'controles' do export de votos (decisão registrada).
"""
import asyncio
import json
import sqlite3

import pytest

import test_aceite1_live_dry_run as f

from scripts.check_ensaio1_live_demo import verifica_post


@pytest.mark.asyncio
async def test_runner_real_dry_checker_aprova(tmp_path, monkeypatch, capsys):
    runner = f.runner
    monkeypatch.setattr(runner, '_feed_contexts', f._fake_contexts)
    clock = {'t': 1000770.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        f._make_role_inputs(clock))

    async def sleep(d):
        if d != 1:
            clock['t'] += max(d, .001)
        await asyncio.sleep(0)

    async def pump(feeds, sf):
        return None

    holder = {}
    flag = {'stop': False}
    responder = asyncio.create_task(f._responder(holder, flag, clock))
    work = tmp_path / 'work'
    db = tmp_path / 'run.sqlite'
    try:
        code = await runner.run(
            session_factory=f._session_factory_with(holder),
            llm_factory=lambda a: f.FakeLlm(),
            calendar_factory=lambda: None,
            sleep=sleep, feed_pump=pump,
            utc=lambda: clock['t'],
            now_ms=lambda: int(clock['t'] * 1000),
            feeds_factory=lambda: {s: f.FakeFeed() for s in runner.PAIRS},
            argv=['--aceite1-live-demo', '--service', 'svc',
                  '--username', 'usr', '--pin', 'DOT_TEST',
                  '--llm-service', 'lsvc', '--llm-username', 'lusr',
                  '--db-path', str(db), '--work-root', str(work),
                  '--max-minutes', '5', '--dry-dispatch',
                  '--export-votes-jsonl'])
    finally:
        flag['stop'] = True
        responder.cancel()
    raw = capsys.readouterr().out
    out = tmp_path / 'stdout.json'
    out.write_text(raw)
    j = json.loads(raw)
    assert code == 0 and j['status'] == 'dry_dispatch_validated' \
        and j['orders_sent'] == 0, j
    # NENHUM frame BUY no transporte fake.
    server = f.ServerProtocol(state=f.OPEN)
    requests = []
    for chunk in holder['ws'].transport.sent:
        server.receive_data(chunk)
        for ev in server.events_received():
            if isinstance(ev.data, (str, bytes)):
                try:
                    requests.append(json.loads(ev.data))
                except ValueError:
                    pass
    assert not any('buy' in q for q in requests)
    c = sqlite3.connect(db)
    assert c.execute('SELECT count(*) FROM orders').fetchone()[0] == 0
    # Item 8 (#237): a borda de 2 contratos reserva as 2 antes do dispatch;
    # em dry as 2 fecham resolved_no_buy (antes: so 1 intent).
    assert c.execute(
        'SELECT state,contract_id FROM order_intents').fetchall() == [
        ('resolved_no_buy', None), ('resolved_no_buy', None)]
    c.close()
    # atraso_s GRAVADO na linha dispatch_validated (furo 1 do Driver).
    disp = [json.loads(l) for l in
            (work / 'cycle-log.jsonl').read_text().splitlines()
            if json.loads(l).get('gate_reason') == 'dispatch_validated']
    # Item 8 (#237): 2 dispatch_validated na borda de 2 contratos.
    assert len(disp) == 2 and type(disp[0].get('atraso_s')) in (int, float)
    # O simbolo do ensaio e o do par DESPACHADO (a borda vota todos os
    # pares da fila, entao ha varios sinais no banco - v22x37zz28t).
    symbol = disp[0]['symbol']
    # Bloco separado de controles no export (furo 2 / decisão registrada).
    # v22x37zz28t (votacao de TODOS os candidatos, decisão registrada):
    # uma linha por par da fila, cada uma com seus votos + controles.
    votos_linha = [json.loads(l) for l in
                   next(work.glob('votes-*.jsonl')).read_text().splitlines()]
    assert sorted(str(v.get('cycle_id')).split(':')[0]
                  for v in votos_linha) == sorted(runner.PAIRS)
    for vl in votos_linha:
        controles = vl.get('controles')
        assert type(controles) is dict
        assert 'entry_timer' in controles \
            and 'analyst_context_score' in controles
        assert controles['entry_timer'].get('agent') == 'entry_timer'
        assert 'entry_timer' in vl['votes']  # frente 1: vota e segue controle
        # t1e (registro:26 item 2, decisão registrada): o export carrega
        # o valor APLICADO do Atlas - ajuste 0.0 com o motivo exato quando
        # nao aplicavel (offline: sem dado USD), NUNCA o probe
        # preparatorio (que nao tem adjustment/adjusted_confidence).
        atlas_exp = controles['analyst_context_score']
        assert atlas_exp.get('adjustment') == 0.0
        assert atlas_exp.get('adjusted_confidence') is None
        assert atlas_exp.get('reason') == 'usd_unavailable'
    # O checker aprova a saida REAL do runner.
    status, reasons = verifica_post(work, db, out, symbol=symbol, dry=True)
    assert status == 'dry_ok', (status, reasons)


def test_atlas_aplicado_com_dado_registra_motivo_de_nao_aplicacao():
    # t1e: com dado disponivel o caminho ainda NAO ajusta (estrategia
    # preservada) - ajuste 0.0 + motivo explicito; campos auditaveis da
    # leitura preservados; entrada invalida devolve None.
    import scripts.aceite_1_live_demo as runner_mod
    leitura = dict(agent='analyst_context_score', available=True,
                   reason='aligned', label='ALIGNED', usd_return=0.01,
                   max_adjustment=0.05, proposed_direction='CALL')
    ap = runner_mod._atlas_aplicado({'analyst_context_score': leitura})
    assert ap['adjustment'] == 0.0
    assert ap['adjusted_confidence'] is None
    assert ap['reason'] == 'ajuste_nao_aplicado_neste_caminho'
    assert ap['leitura_reason'] == 'aligned'
    assert ap['label'] == 'ALIGNED'
    assert runner_mod._atlas_aplicado({}) is None
    assert runner_mod._atlas_aplicado(None) is None
