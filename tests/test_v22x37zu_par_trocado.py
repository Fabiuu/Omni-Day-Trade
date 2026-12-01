"""v22x37zu (decisão registrada): troca por payout muda o par comprado e o
cycle_id segue o par original. (1) checker aceita SO com a troca
registrada (par_trocado de->para); (2) votos do par original nunca viram
memoria do par comprado; a troca fica registrada com origem e destino."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_ensaio1_checker import CYCLE_ID, PIN  # noqa
from test_v22x37z_checker_ramo_cego import _dry, _cego  # noqa
from scripts.check_ensaio1_live_demo import verifica_post  # noqa
import scripts.aceite_1_live_demo as runner  # noqa

ORIGEM = 'R_200'
VOTOS_CID = 'R_100:999999:1000899'  # linha de votos do par final
NOVO_CID = ORIGEM + CYCLE_ID[len('R_100'):]


def _troca(work, *, de=ORIGEM, para='R_100', copias=1):
    p = work / 'cycle-log.jsonl'
    linhas = [json.loads(x) for x in p.read_text(
        encoding='utf-8').splitlines()]
    for l in linhas:
        if l.get('cycle_id') == CYCLE_ID:
            l['cycle_id'] = NOVO_CID
    # decisão registrada: o par final tem coleta e votos proprios na borda
    # (votes jsonl com CYCLE_ID do par final).
    linhas.insert(0, dict(approved=False, gate_reason='collect_window',
                          symbol=para, cycle_id=VOTOS_CID))
    for _ in range(copias):
        linhas.insert(0, dict(approved=True, gate_reason='par_trocado',
                              par_trocado_de=de, par_trocado_para=para,
                              par_trocado_votos_proprios='sim',
                              symbol=de, direction='CALL'))
    p.write_text('\n'.join(json.dumps(l) for l in linhas) + '\n',
                 encoding='utf-8')


def _caso(tmp_path, **kw):
    work, db, out = _dry(tmp_path)
    _cego(work, fallback_cycle=NOVO_CID)
    _troca(work, **kw)
    return verifica_post(work, db, out, pin=PIN, dry=True)


def test_troca_registrada_dry_ok(tmp_path):
    status, motivos = _caso(tmp_path)
    assert status == 'dry_ok' and motivos == []


def test_sem_linha_par_trocado_segue_invalido(tmp_path):
    work, db, out = _dry(tmp_path)
    _cego(work, fallback_cycle=NOVO_CID)
    p = work / 'cycle-log.jsonl'
    linhas = [json.loads(x) for x in p.read_text(
        encoding='utf-8').splitlines()]
    for l in linhas:
        if l.get('cycle_id') == CYCLE_ID:
            l['cycle_id'] = NOVO_CID
    p.write_text('\n'.join(json.dumps(l) for l in linhas) + '\n',
                 encoding='utf-8')
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'cycle_id_invalido' in motivos


def test_troca_com_origem_errada_ou_duplicada_reprova(tmp_path):
    s1, m1 = _caso(tmp_path / 'a', de='R_300')
    assert s1 == 'failed' and 'cycle_id_invalido' in m1
    s3, m3 = _caso(tmp_path / 'c', para='R_999')
    assert s3 == 'failed' and 'cycle_id_invalido' in m3


# --- motor: onde ficam operacao/resultado/licao na troca ------------------

XS = frozenset({'frxAUDCAD'})
CID = 777001
DEC, SET = 1795431598, 1795431660


def _export(work, cycle_id):
    from datetime import datetime, timezone
    dia = datetime.fromtimestamp(DEC, timezone.utc).date().isoformat()
    voto = {'direction': 'CALL', 'confidence': 0.8, 'rationale': 'x',
            'model': 'm', 'latency_s': 0.1, 'status': 'ok',
            'reason_code': None, 'reason_detail': None,
            'input_snapshot': {'c': 1}}
    (Path(work) / ('votes-%s.jsonl' % dia)).write_text(json.dumps(
        {'cycle_id': cycle_id, 'ts': DEC, 'votes': {'Kobe': voto},
         'controles': {'entry_timer': {'window_s': 60}}}) + '\n',
        encoding='utf-8')


def _persist(work, symbol, cycle_id, logs):
    return runner._persist_agent_settlement_memories(
        work, symbol=symbol, direction='CALL', decided_at=DEC, cid=CID,
        result='win', profit=0.8, settled_at=SET, code_hash='a' * 40,
        cycle_id=cycle_id, log_cycle=lambda **kw: logs.append(kw),
        extra_symbols=frozenset({'frxAUDCAD'}))


def test_com_quorum_resultado_no_par_comprado_marcado_como_troca(tmp_path):
    from engine.data.agent_learning import iter_settlement_records
    cyc = 'frxEURUSD:1795431540:1795431600'
    _export(tmp_path, cyc)
    logs = []
    ids = _persist(tmp_path, 'frxAUDCAD', cyc, logs)
    assert ids == ['op:%d:Kobe' % CID, 'op:%d:entry_timer' % CID]
    recs = list(iter_settlement_records(tmp_path / 'agents-memory',
                                        extra_symbols=frozenset({'frxAUDCAD'})))
    assert recs and all(r['symbol'] == 'frxAUDCAD' for r in recs)
    assert not [r for r in recs if r['symbol'] == 'frxEURUSD']
    assert all(r['troca_payout'] == 'frxEURUSD->frxAUDCAD' for r in recs)
    assert logs[-1]['gate_reason'] == 'agent_memory_settled'
    assert logs[-1]['par_trocado_de'] == 'frxEURUSD'
    assert logs[-1]['par_trocado_para'] == 'frxAUDCAD'
    licoes = [json.loads(p.read_text(encoding='utf-8')) for p in
              (tmp_path / 'agents-memory' / 'licoes').glob('*.json')]
    assert len(licoes) == 1
    txt = json.dumps(licoes[0], ensure_ascii=False)
    assert 'troca por payout frxEURUSD->frxAUDCAD' in txt


def test_sem_quorum_nada_atribuido_troca_registrada(tmp_path):
    cyc = 'frxEURUSD:1795431540:1795431600'
    # sem linha de votos do ciclo (fallback forcado sem quorum)
    logs = []
    assert _persist(tmp_path, 'frxAUDCAD', cyc, logs) == []
    assert not (tmp_path / 'agents-memory').exists() or not list(
        (tmp_path / 'agents-memory').rglob('*.json'))
    assert logs[-1]['gate_reason'] == 'agent_memory_votes_unavailable'
    assert logs[-1]['par_trocado_de'] == 'frxEURUSD'
    assert logs[-1]['par_trocado_para'] == 'frxAUDCAD'


def test_sem_troca_segue_igual_sem_marca(tmp_path):
    from engine.data.agent_learning import iter_settlement_records
    cyc = 'frxEURUSD:1795431540:1795431600'
    _export(tmp_path, cyc)
    logs = []
    ids = _persist(tmp_path, 'frxEURUSD', cyc, logs)
    assert ids and ids[0] == 'op:%d:Kobe' % CID
    assert logs[-1]['gate_reason'] == 'agent_memory_settled'
    assert 'par_trocado_de' not in logs[-1]
    assert all('troca_payout' not in r for r in iter_settlement_records(
        tmp_path / 'agents-memory'))


def test_troca_payout_validado_no_normalize():
    import pytest
    from engine.storage.forex_agent_settlement_json import (
        normalize_agent_settlement)
    base = dict(schema_version=1, memory_id='op:5:Kobe', conta='DEMO',
                operation_id='op:5', contract_id=5,
                cycle_id='frxEURUSD:1795431540:1795431600',
                symbol='frxAUDCAD', direction='CALL', decided_at=10,
                settled_at=20, result='win', profit=0.5, agent='Kobe',
                agent_kind='control', vote=None, control={'a': 1},
                provenance='demo_verified', code_hash='a' * 40)
    ok = normalize_agent_settlement(dict(base,
                                         troca_payout='frxEURUSD->frxAUDCAD'),
                                    extra_symbols=XS)
    assert ok['troca_payout'] == 'frxEURUSD->frxAUDCAD'
    assert 'troca_payout' not in normalize_agent_settlement(
        dict(base, troca_payout=None), extra_symbols=XS)
    with pytest.raises(ValueError):
        normalize_agent_settlement(dict(base, troca_payout='x/../y'),
                                   extra_symbols=XS)
