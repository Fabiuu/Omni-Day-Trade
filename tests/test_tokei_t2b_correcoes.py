# t2b (Driver, 6 defeitos do t2): testes comportamentais do checker com
# as fontes REAIS (tabelas orders/order_intents/forex_demo_terminal_outbox,
# refusals aninhado refusals/DEMO com "reasons"), do loader com BOM de
# PS 5.1, dos 4 pontos de borda contra o gate real e do wiring do
# controlador (STOP gracioso, arvore com CreationDate, espera pos-gate,
# INCONCLUSIVO em mercado fechado/feed indisponivel).
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CHECKER = ROOT / 'scripts/check_tokei_gate_ensaio2.py'
CTRL = ROOT / 'ops/host/controlador-tokei-gate-v22n.ps1'
RUN_ID = 'trial_ensaio2_teste-r001'


def _ambiente(tmp_path, linhas, reasons=None, orders=0, intents=0,
              outbox=0, signals=0):
    work = tmp_path / 'work-ensaio2'
    (work / 'refusals' / 'DEMO').mkdir(parents=True)
    log = [
        dict(run_id=RUN_ID, symbol='frxEURUSD', gate_reason=g, **kw)
        for g, kw in linhas
    ]
    (work / 'cycle-log.jsonl').write_text(
        ''.join(json.dumps(ln) + '\n' for ln in log), encoding='utf-8')
    if reasons is not None:
        (work / 'refusals' / 'DEMO' / 'refusals.memory.json').write_text(
            json.dumps({'reasons': reasons}), encoding='utf-8')
    db = tmp_path / 'run.sqlite'
    conn = sqlite3.connect(str(db))
    conn.executescript('''
CREATE TABLE signals(id INTEGER PRIMARY KEY, conta TEXT NOT NULL DEFAULT 'DEMO');
CREATE TABLE orders(id INTEGER);
CREATE TABLE order_intents(id INTEGER);
CREATE TABLE forex_demo_terminal_outbox(intent_key TEXT);''')
    for _ in range(orders):
        conn.execute('INSERT INTO orders VALUES(1)')
    for _ in range(intents):
        conn.execute('INSERT INTO order_intents VALUES(1)')
    for _ in range(outbox):
        conn.execute("INSERT INTO forex_demo_terminal_outbox VALUES('k')")
    for _ in range(signals):
        conn.execute("INSERT INTO signals(conta) VALUES('DEMO')")
    conn.commit()
    conn.close()
    return work, db


def _roda(work, db, cenario):
    return subprocess.run(
        [sys.executable, str(CHECKER), '--work-root', str(work),
         '--db-path', str(db), '--cenario', cenario,
         '--run-id', RUN_ID],
        capture_output=True, text=True)


def test_bloqueia_ok_com_fontes_reais(tmp_path):
    work, db = _ambiente(
        tmp_path,
        [('tokei_blocked', {'tokei_events': [{'title': 'CPI'}]})],
        reasons={'tokei_blocked': 1})
    r = _roda(work, db, 'bloqueia')
    assert r.returncode == 0, r.stdout
    assert json.loads(r.stdout.strip().splitlines()[-1])['status'] == 'ok'


def test_bloqueia_reprova_sem_reason_code(tmp_path):
    work, db = _ambiente(tmp_path, [('tokei_blocked', {})],
                         reasons={'tokei_blocked': 1})
    r = _roda(work, db, 'bloqueia')
    assert r.returncode == 5
    assert 'sem_reason_code' in r.stdout


def test_bloqueia_reprova_sem_refusals(tmp_path):
    work, db = _ambiente(
        tmp_path, [('tokei_blocked', {'tokei_events': [{'t': 1}]})],
        reasons=None)
    r = _roda(work, db, 'bloqueia')
    assert r.returncode == 5
    assert 'refusals_sem_tokei' in r.stdout


def test_bloqueia_reprova_ordem_em_qualquer_tabela_real(tmp_path):
    for i, kwargs in enumerate(({'orders': 1}, {'intents': 1},
                                {'outbox': 1}, {'signals': 1})):
        sub = tmp_path / str(i)
        sub.mkdir()
        work, db = _ambiente(
            sub, [('tokei_blocked', {'tokei_events': [{'t': 1}]})],
            reasons={'tokei_blocked': 1}, **kwargs)
        r = _roda(work, db, 'bloqueia')
        assert r.returncode == 5, (kwargs, r.stdout)


def test_libera_exige_ciclo_pos_gate(tmp_path):
    # so linha infra (collect_window) = falso verde; reprova
    work, db = _ambiente(tmp_path, [('collect_window', {})], reasons={})
    r = _roda(work, db, 'libera')
    assert r.returncode == 5
    assert 'nenhum_ciclo_passou_pelo_gate' in r.stdout
    # ciclo pos-gate (panel_db_no_order) libera
    sub = tmp_path / 'posgate'
    sub.mkdir()
    work, db = _ambiente(
        sub, [('collect_window', {}), ('panel_db_no_order', {})],
        reasons={}, signals=1)
    r = _roda(work, db, 'libera')
    assert r.returncode == 0, r.stdout
    # tokei_blocked indevido reprova
    sub = tmp_path / 'indevido'
    sub.mkdir()
    work, db = _ambiente(
        sub, [('tokei_blocked', {'tokei_events': [{'t': 1}]})],
        reasons={'tokei_blocked': 1})
    r = _roda(work, db, 'libera')
    assert r.returncode == 5
    assert 'tokei_blocked_indevido' in r.stdout


def test_loader_aceita_bom_de_ps51(tmp_path):
    from engine.data.ff_calendar import FF_CALENDAR_URL, FFCalendarRuntime
    from scripts.aceite_1_live_demo import _tokei_fixture_wrap
    evento = dict(title='NFP', currency='EUR', impact='High',
                  forecast='1', previous='1', sourceURL=FF_CALENDAR_URL,
                  source='forex_factory', epoch=int(time.time()))
    arq = tmp_path / 'fixture-bom.json'
    # PS 5.1 Set-Content -Encoding UTF8 grava BOM
    arq.write_bytes(
        b'\xef\xbb\xbf' + json.dumps({'events': [evento]}).encode())
    cal = FFCalendarRuntime(None, ttl_s=3600, timeout_s=30,
                            cache_path=None)
    _tokei_fixture_wrap(cal, str(arq))
    assert cal.get()[0]['title'] == 'NFP'


def test_quatro_pontos_da_borda_contra_o_gate_real():
    from engine.data.ff_calendar import FF_CALENDAR_URL, high_impact_window
    edge = 10_000_900 // 900 * 900 + 900
    before, after = 15, 30
    casos = {
        'bloqueia_antes': (edge + (before * 60 - 60), True),
        'libera_antes': (edge + (before * 60 + 60), False),
        'bloqueia_depois': (edge - (after * 60 - 60), True),
        'libera_depois': (edge - (after * 60 + 60), False),
    }
    for nome, (epoch, esperado) in casos.items():
        ev = [dict(title='CPI', currency='EUR', impact='High',
                   forecast='1', previous='0.9',
                   sourceURL=FF_CALENDAR_URL, source='forex_factory',
                   epoch=epoch)]
        w = high_impact_window(ev, 'frxEURUSD', edge,
                               before_min=before, after_min=after)
        assert w['abstain'] is esperado, nome


def test_controlador_mesma_matematica_dos_quatro_pontos():
    src = CTRL.read_text(encoding='utf-8-sig')
    assert "'bloqueia_antes'{$epoch=$edge+($beforeMin*60-60)}" in src
    assert "'libera_antes'{$epoch=$edge+($beforeMin*60+60)}" in src
    assert "'bloqueia_depois'{$epoch=$edge-($afterMin*60-60)}" in src
    assert "'libera_depois'{$epoch=$edge-($afterMin*60+60)}" in src


def test_controlador_wiring_t2b():
    src = CTRL.read_text(encoding='utf-8-sig')
    # STOP gracioso antes de derrubar; arvore com CreationDate do venv
    assert "New-Item -ItemType File -Path (Join-Path $WorkRoot 'STOP')" \
        in src
    assert 'CreationDate' in src and 'Tree-Members' in src
    assert '$programs=@(' in src  # runtime exclusivo
    assert 'finally' in src       # limpeza garantida
    # espera ciclo pos-gate; infra nao conta
    assert "$gateOk='tokei_blocked','no_quorum','panel_db_no_order'" in src
    # mercado fechado / feed indisponivel = INCONCLUSIVO, nunca verde
    assert "'{\"status\":\"INCONCLUSIVO\"" in src
    assert 'mercado_fechado' in src and 'feed_indisponivel' in src
    # ausencia confirmada
    assert 'ausencia_nao_confirmada' in src
    # modo simulacao separado e rotulado
    assert "ValidateSet('ao_vivo','simulacao')" in src
    assert 'simulacao_tokei_gate_ensaio2.py' in src


def test_simulacao_rotulada_e_nunca_aceite():
    src = (ROOT / 'scripts/simulacao_tokei_gate_ensaio2.py').read_text(
        encoding='utf-8')
    assert "modo='SIMULACAO_CONTROLADA'" in src
    assert 'NUNCA conta como aceite ao vivo' in src


@pytest.mark.parametrize('cenario,esperado', [
    ('bloqueia_antes', True), ('libera_antes', False),
    ('bloqueia_depois', True), ('libera_depois', False)])
def test_simulacao_quatro_cenarios_executam(cenario, esperado):
    # Comportamento: a simulacao roda os 4 pontos da borda com a janela
    # APRENDIDA que o gate aplica (fator 2.0 -> 30/60), lida do guard, nao
    # da fonte. Se o gate parar de aplicar a janela, a simulacao recusa
    # (rc 2 config_invalid) e este teste falha alto - fail-closed.
    edge = int(time.time()) // 900 * 900 + 900
    r = subprocess.run(
        [sys.executable,
         str(ROOT / 'scripts/simulacao_tokei_gate_ensaio2.py'),
         '--cenario', cenario, '--edge-epoch', str(edge)],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out['modo'] == 'SIMULACAO_CONTROLADA'
    assert out['gate']['block_new_entries'] is esperado
    # janela aprendida mais larga que a base 15/30, vinda do gate
    assert out['janela']['before_min'] > 15
    assert out['janela']['after_min'] > 30
    if esperado:
        assert out['gate']['reason_code'] == 'high_impact_news'


def test_simulacao_recusa_fail_closed_quando_gate_nao_aplica_janela(
        monkeypatch, capsys):
    # Recusa fail-closed: se o gate NAO aplicar a janela aprendida (config
    # ausente/refactor quebrado), a simulacao RECUSA com config_invalid
    # (rc 2) em vez de simular com suposicao.
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'simulacao_tokei_gate_ensaio2',
        ROOT / 'scripts/simulacao_tokei_gate_ensaio2.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def _gate_quebrado(**kw):
        raise RuntimeError('gate_sem_janela_aprendida')

    monkeypatch.setattr(mod, 'prepare_role_readings', _gate_quebrado)
    argv = sys.argv
    sys.argv = ['simulacao', '--cenario', 'bloqueia_antes']
    try:
        rc = mod.main()
    finally:
        sys.argv = argv
    assert rc == 2
    assert 'config_invalid' in capsys.readouterr().out
