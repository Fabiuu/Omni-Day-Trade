"""v22x37zz28x (Driver 18:08): o reprocesso de memorias usava a allowlist
estreita (3 pares) e falhava com invalid_symbol em GBPCAD. Agora usa o
universo de 25 pares (fixo; nao libera simbolo arbitrario). Op sintetica
no formato real do soak 9634 + votos reais (tests/data)."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scripts.reprocess_memorias_settlement as RP  # noqa
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112  # noqa
from engine.storage.forex_operation_json import _FOREX_SYMBOLS  # noqa
from engine.storage.forex_operation_store import OperationStore  # noqa

ROOT = Path(__file__).resolve().parent.parent
DADOS = ROOT / 'tests' / 'data' / 'votes_soak_9634_amostra.jsonl'
XS = frozenset(FOREX_UNIVERSE_20261112) - frozenset(_FOREX_SYMBOLS)
CID = 22052281199
SELL = 1795809600
DECIDED = SELL - 900 - 10


def _monta(tmp_path, symbol='frxGBPCAD'):
    wr = tmp_path / 'wr'
    (wr / 'evidence').mkdir(parents=True)
    st = OperationStore(wr / 'ops', extra_symbols=XS)
    st.abrir()
    st.save(dict(schema_version=1, operation_id='op:%d' % CID, conta='DEMO',
                 symbol=symbol, direction='CALL', decided_at=DECIDED,
                 result='win', profit=0.81, confidence=None,
                 provenance='demo_verified', code_hash='a' * 40))
    (wr / 'evidence' / 'evidence-1.json').write_text(json.dumps(
        dict(contract_id=CID, poc=dict(proposal_open_contract=dict(
            sell_time=SELL)))), encoding='utf-8')
    dia = datetime.fromtimestamp(DECIDED, timezone.utc).date().isoformat()
    linhas = [json.loads(x) for x in DADOS.read_text(
        encoding='utf-8').splitlines() if x.strip()]
    ln = [x for x in linhas if x['cycle_id'].endswith(':%d' % (SELL - 900))]
    assert ln
    (wr / ('votes-%s.jsonl' % dia)).write_text(
        json.dumps(ln[0]) + '\n', encoding='utf-8')
    return wr


def test_reprocessa_gbpcad_grava_11_memorias_e_e_idempotente(tmp_path):
    wr = _monta(tmp_path)
    logs = []
    r = RP.reprocessa_cid(ROOT, wr, CID, log=logs.append)
    assert r['total'] == 11 and len(r['depois']) == 11
    assert r['antes'] == []
    assert any('REPLAY idempotente: OK' in x for x in logs)
    # segunda rodada: no-op, mesmas 11
    r2 = RP.reprocessa_cid(ROOT, wr, CID, log=lambda *_: None)
    assert r2['ids'] == r['ids']
    assert r2['antes'] == r['depois']


def test_main_exit_zero(tmp_path):
    wr = _monta(tmp_path)
    assert RP.main([str(ROOT), str(wr), str(CID)]) == 0


def test_simbolo_fora_do_universo_segue_rejeitado(tmp_path):
    wr = tmp_path / 'wr2'
    (wr / 'ops').mkdir(parents=True)
    st = OperationStore(wr / 'ops', extra_symbols=XS)
    st.abrir()
    with pytest.raises(ValueError, match='invalid_symbol'):
        st.save(dict(schema_version=1, operation_id='op:9', conta='DEMO',
                     symbol='frxXXXYYY', direction='CALL', decided_at=1,
                     result='won', profit=0.8, confidence=None,
                     provenance='demo_verified', code_hash='a' * 40))


def _licao_path(wr):
    arqs = list((wr / 'agents-memory' / 'licoes').glob('*.json'))
    assert len(arqs) == 1
    return arqs[0]


def test_licao_usa_adx_14(tmp_path):
    wr = _monta(tmp_path)
    RP.reprocessa_cid(ROOT, wr, CID, log=lambda *_: None)
    lic = json.loads(_licao_path(wr).read_text(encoding='utf-8'))
    assert 'adx 28.5' in lic['lesson'] and 'adx None' not in lic['lesson']


def test_regrava_licao_antiga_adx_none_com_backup_sem_duplicar(tmp_path):
    wr = _monta(tmp_path)
    RP.reprocessa_cid(ROOT, wr, CID, log=lambda *_: None)
    p = _licao_path(wr)
    novo = json.loads(p.read_text(encoding='utf-8'))
    velho = dict(novo)
    import re
    velho['lesson'] = re.sub(r'adx [0-9.]+ ', 'adx None ',
                            novo['lesson'])
    assert ' adx None ' in velho['lesson']
    p.write_text(json.dumps(velho, ensure_ascii=False, sort_keys=True),
                 encoding='utf-8')
    RP.reprocessa_cid(ROOT, wr, CID, log=lambda *_: None)
    assert json.loads(p.read_text(encoding='utf-8')) == novo
    assert len(list((wr / 'agents-memory' / 'licoes').glob('*'))) == 1
    bak = list((wr / 'licoes-backup-adx').glob('*.json'))
    assert len(bak) == 1
    assert json.loads(bak[0].read_text(encoding='utf-8')) == velho
    # segunda rodada: no-op
    RP.reprocessa_cid(ROOT, wr, CID, log=lambda *_: None)
    assert json.loads(p.read_text(encoding='utf-8')) == novo


def test_divergencia_fora_do_texto_segue_conflito(tmp_path):
    wr = _monta(tmp_path)
    RP.reprocessa_cid(ROOT, wr, CID, log=lambda *_: None)
    p = _licao_path(wr)
    d = json.loads(p.read_text(encoding='utf-8'))
    d['profit'] = 99.0
    import re
    d['lesson'] = re.sub(r'adx [0-9.]+ ', 'adx None ', d['lesson'])
    p.write_text(json.dumps(d, ensure_ascii=False, sort_keys=True),
                 encoding='utf-8')
    RP.reprocessa_cid(ROOT, wr, CID, log=lambda *_: None)
    assert json.loads(p.read_text(encoding='utf-8'))['profit'] == 99.0
    assert not (wr / 'licoes-backup-adx').exists()


def test_append_lesson_original_restaurado(tmp_path):
    import engine.data.agent_learning as al
    antes = al.append_lesson
    RP.reprocessa_cid(ROOT, _monta(tmp_path), CID, log=lambda *_: None)
    assert al.append_lesson is antes
