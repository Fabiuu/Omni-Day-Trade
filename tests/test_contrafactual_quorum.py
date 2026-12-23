"""Script contrafactual: roda no seletor real, so numeros na saida."""
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import contrafactual_quorum as cq  # noqa: E402

DIR = cq.DIRECAO


def _votes(lados, extra=None):
    v = {}
    for a, lado in zip(DIR, lados):
        if lado is None:
            v[a] = dict(status='unavailable', direction=None,
                        confidence=None, reason_code='timeout',
                        rationale='TEXTO-SECRETO-SENTINELA')
        else:
            v[a] = dict(status='available', direction=lado,
                        confidence=0.8,
                        rationale='TEXTO-SECRETO-SENTINELA')
    v.update(extra or {})
    return v


def _log(tmp_path, ciclos):
    p = tmp_path / 'cycle-log.jsonl'
    p.write_text('\n'.join(json.dumps(dict(ts='t%d' % i, votes=v))
                           for i, v in enumerate(ciclos)) + '\nlixo\n',
                 encoding='utf-8')
    return str(p)


def test_5de8_deixa_passar_o_que_o_legado_barra(tmp_path):
    # Bug 32: regra unica quorum5; A=5 (3 ausentes) = CALL (4x1)
    # nas duas colunas (legado/5de8 viraram a mesma regra).
    ciclo = _votes(['CALL'] * 4 + ['PUT', None, None, None])
    out = io.StringIO()
    cq.main([_log(tmp_path, [ciclo])], out)
    linhas = out.getvalue().strip().split('\n')
    assert linhas[0].split(',') == list(cq.COLUNAS)
    c = linhas[1].split(',')
    assert c[3:] == ['5', '4', '1', '3', 'CALL', 'CALL', 'CALL']


def test_a_igual_a_4_barra_nas_duas_regras(tmp_path):
    ciclo = _votes(['CALL'] * 3 + ['PUT', None, None, None, None])
    out = io.StringIO()
    cq.main([_log(tmp_path, [ciclo])], out)
    c = out.getvalue().strip().split('\n')[1].split(',')
    assert c[3] == '4' and c[7] == c[8] == 'NO_TRADE_QUORUM'


def test_saida_so_numerica_sem_texto_dos_votos(tmp_path):
    out = io.StringIO()
    cq.main([_log(tmp_path, [_votes(['CALL'] * 8)])], out)
    assert 'SENTINELA' not in out.getvalue()
    assert 'cycle-log.jsonl' in out.getvalue()


def test_confianca_invalida_conta_como_ausente(tmp_path):
    v = _votes(['CALL'] * 8)
    v['favor']['confidence'] = 0.1234567
    out = io.StringIO()
    cq.main([_log(tmp_path, [v])], out)
    c = out.getvalue().strip().split('\n')[1].split(',')
    assert c[3] == '7' and c[6] == '1'


def _db(tmp_path, velas):
    import sqlite3
    p = tmp_path / 'run.sqlite'
    con = sqlite3.connect(str(p))
    con.execute('DROP TABLE IF EXISTS candles')
    con.execute('CREATE TABLE candles (symbol TEXT, granularity_s INT, '
                'epoch INT, open REAL, high REAL, low REAL, close REAL)')
    con.executemany('INSERT INTO candles VALUES (?,?,?,?,?,?,?)', velas)
    con.commit()
    con.close()
    return str(p)


def _ev_cycle(cid, **kw):
    d = dict(approved=True, cycle_id=cid, symbol='frxAUDCAD', pid=1,
             run_id='r1', ts_epoch=1795757290, llm_routes=[])
    d.update(kw)
    return d


def _ev_votes(votes, **kw):
    d = dict(approved=True, symbol='frxAUDCAD', pid=1, run_id='r1',
             ts_epoch=1795757290, votes=votes, quorum=5)
    d.update(kw)
    return d


def _log_ev(tmp_path, eventos):
    p = tmp_path / 'cl.jsonl'
    p.write_text('\n'.join(json.dumps(e) for e in eventos) + '\n',
                 encoding='utf-8')
    return str(p)


def _real(votes):
    """Formato real: votes[agente] usa 'action', nao 'direction'."""
    out = {}
    for a, v in votes.items():
        v = dict(v)
        if 'direction' in v:
            v['action'] = v.pop('direction')
        out[a] = v
    return out


def _roda(tmp_path, eventos, velas=()):
    db = _db(tmp_path, list(velas))
    out = io.StringIO()
    cq.main(['--par', _log_ev(tmp_path, eventos), db], out)
    return out.getvalue()


CID = 'frxAUDCAD:1795757280:1795757400'


def test_modo_par_formato_real_3_colunas_vela_e_rodape(tmp_path):
    entry = 1795757400
    velas = [('frxAUDCAD', 60, entry, 1.0, 1.1, 0.9, 1.0),
             ('frxAUDCAD', 60, entry + 900, 1.5, 1.6, 1.4, 1.5)]
    v = _real(_votes(['CALL'] * 4 + ['PUT', None, None, None]))
    txt = _roda(tmp_path, [_ev_cycle(CID), _ev_votes(v)], velas)
    linhas = [x for x in txt.split('\n') if x and not x.startswith('#')]
    assert linhas[0].split(',')[4:7] == ['regra_7de8', 'regra_5de8', 'vela']
    c = linhas[1].split(',')
    assert c[4:] == ['CALL', 'CALL', 'CALL', 'sim']
    assert 'nao prova nada estatisticamente' in txt
    assert 'SENTINELA' not in txt and 'ciclos=1' in txt
    assert 'oportunidades=1' in txt and 'op_acertou=1' in txt


def test_ts_epoch_divergente_e_recusado(tmp_path):
    v = _real(_votes(['CALL'] * 8))
    txt = _roda(tmp_path, [_ev_cycle(CID),
                           _ev_votes(v, ts_epoch=1795757299)])
    assert 'RECUSADO_AMBIGUO_DIVERGE_TS_EPOCH' in txt
    assert 'ciclos=0' in txt and 'recusados=1' in txt


def test_votes_intercalado_nao_casa_o_segundo(tmp_path):
    v = _real(_votes(['CALL'] * 8))
    txt = _roda(tmp_path, [_ev_cycle(CID), _ev_votes(v), _ev_votes(v)])
    assert 'ciclos=1' in txt and 'recusados=1' in txt
    assert 'RECUSADO_AMBIGUO_SEM_CYCLE_ANTERIOR' in txt


def test_votes_divergente_consome_o_cycle_anterior(tmp_path):
    v = _real(_votes(['CALL'] * 8))
    txt = _roda(tmp_path, [_ev_cycle(CID), _ev_votes(v, run_id='outro'),
                           _ev_votes(v)])
    assert 'ciclos=0' in txt and 'recusados=2' in txt


def test_ancora_divergente_recusa_e_sem_ancora_casa(tmp_path):
    v = _real(_votes(['CALL'] * 8))
    ev = [_ev_cycle(CID, candle_ancora_utc=10.5),
          _ev_votes(v, candle_ancora_utc=11.5)]
    assert 'DIVERGE_ANCORA' in _roda(tmp_path, ev)
    ev2 = [_ev_cycle(CID), _ev_votes(v)]
    assert 'ciclos=1' in _roda(tmp_path, ev2)


def test_sem_vela_nao_conta_acerto(tmp_path):
    v = _real(_votes(['PUT'] * 5 + [None, None, None]))
    txt = _roda(tmp_path, [_ev_cycle('frxAUDCAD:1:2'), _ev_votes(v)])
    assert 'SEM_VELA' in txt
    assert 'sem_vela=1' in txt and 'acertou=0' in txt


def test_formato_real_usa_action_e_direction_e_fallback():
    v = _votes(['CALL'] * 8)
    for a in DIR:
        v[a]['action'] = v[a].pop('direction')
    r = cq.registros(v)
    assert all(r[a]['status'] == 'available' for a in DIR)
    v2 = _votes(['PUT'] * 8)  # so 'direction'
    assert all(cq.registros(v2)[a]['action'] == 'PUT' for a in DIR)


def test_dedupe_por_simbolo_entry_s_e_conta_todas_sem_vela(tmp_path):
    v = _real(_votes(['PUT'] * 5 + [None, None, None]))
    # dois cycle_id distintos com o mesmo entry_s: 1 oportunidade
    ev = [_ev_cycle('frxAUDCAD:1:1000'), _ev_votes(v),
          _ev_cycle('frxAUDCAD:2:1000'), _ev_votes(v)]
    txt = _roda(tmp_path, ev)
    assert 'ciclos=2' in txt and 'oportunidades=1' in txt
    assert 'linhas_sem_vela=2' in txt and 'op_sem_vela=1' in txt
    assert 'op_acertou=0' in txt and 'op_errou=0' in txt


def test_vela_texto_nao_numerico_e_sem_vela_e_float_forcado(tmp_path):
    import sqlite3
    db = _db(tmp_path, [('frxAUDCAD', 60, 1000, 'abc', 1, 1, 1),
                        ('frxAUDCAD', 60, 1900, '9.5', 1, 1, 1),
                        ('frxAUDCAD', 60, 2000, '10', 1, 1, 1),
                        ('frxAUDCAD', 60, 2900, '9', 1, 1, 1)])
    con = sqlite3.connect(db)
    try:
        assert cq._vela(con, 'frxAUDCAD', 1000) == 'SEM_VELA'
        # '10' e '9' como TEXT: comparacao numerica (10 > 9), nao string
        assert cq._vela(con, 'frxAUDCAD', 2000) == 'PUT'
    finally:
        con.close()
