"""v22x37zt: relatorio de desempenho (item 5 + itens 15:23). So leitura."""
import json
from pathlib import Path

from engine import reporting_desempenho as rd

DIA = 86400
T0 = 1_800_000_000 - (1_800_000_000 + rd.FUSO_BRT_S) % DIA  # 00:00 BRT


def _op(i, ts, res, conta='DEMO', conf=0.6, sym='frxEURUSD', prov=None,
        code='a' * 40, origem=None):
    prov = prov or ('real_verified' if conta == 'REAL' else 'demo_verified')
    d = {'schema_version': 1, 'operation_id': 'op:%d' % i, 'conta': conta,
         'symbol': sym, 'direction': 'CALL', 'decided_at': ts,
         'result': res, 'profit': 0.85 if res == 'win' else -1.0,
         'confidence': conf, 'provenance': prov, 'code_hash': code}
    return d


def _grava(tmp, ops, legado=()):
    for d in ops:
        p = Path(tmp) / d['conta']
        p.mkdir(parents=True, exist_ok=True)
        (p / ('%s.json' % d['operation_id'].replace(':', '_'))).write_text(
            json.dumps(d))
    if legado:
        p = Path(tmp) / 'legado'
        p.mkdir(parents=True, exist_ok=True)
        for d in legado:
            (p / ('%s.json' % d['operation_id'].replace(':', '_'))
             ).write_text(json.dumps(d))


def test_breakeven_estimado_e_com_payout():
    ops = [_op(1, T0, 'win'), _op(2, T0 + 1, 'loss')]
    assert abs(rd.breakeven(ops) - 1.0 / 1.85) < 1e-9
    assert abs(rd.breakeven(ops, payout=0.85) - 1.0 / 1.85) < 1e-9
    assert rd.breakeven([_op(1, T0, 'win')]) is None


def test_curva_janela_movel_e_linha(tmp_path):
    ops = [_op(i, T0 + i, 'win' if i % 2 else 'loss') for i in range(120)]
    c = rd.curva_aprendizado(ops, janela=50)
    assert len(c['pontos']) == 71 and c['total'] == 120
    assert all(abs(p['acerto'] - 0.5) <= 0.02 for p in c['pontos'])
    assert c['breakeven'] is not None
    assert rd.curva_aprendizado(ops[:10])['pontos'] == []


def test_calibracao_por_faixa_com_n():
    ops = ([_op(i, T0 + i, 'win', conf=0.65) for i in range(3)]
           + [_op(10 + i, T0 + 10 + i, 'loss', conf=0.65) for i in range(1)]
           + [_op(20, T0 + 20, 'win', conf=0.85)])
    b = {x['faixa'][0]: x for x in rd.calibracao(ops)}
    assert b[0.6]['n'] == 4 and abs(b[0.6]['acerto'] - 0.75) < 1e-9
    assert b[0.8]['n'] == 1 and b[0.5]['n'] == 0 and b[0.5]['acerto'] is None


def test_placar_real_legado_fora_e_versao_final(tmp_path):
    reais = [_op(i, T0 + i, 'win', conta='REAL', code='b' * 40)
             for i in range(5)]
    reais += [_op(50, T0 + 50, 'win', conta='REAL', code='c' * 40)]
    leg = [dict(_op(100 + i, T0 + i, 'win'), operation_id='leg:%d' % i)
           for i in range(30)]
    _grava(tmp_path, reais, legado=leg)
    ops = rd.carregar_ops(tmp_path, legado_dir=Path(tmp_path) / 'legado')
    assert sum(1 for d in ops if d['origem'] == 'legado') == 30
    p = rd.placar_real(ops)
    assert p['ops'] == 6 and p['legado_ignorado'] == 30
    assert rd.placar_real(ops, versao_final={'b' * 40})['ops'] == 5
    assert p['pares_total'] == 25 and p['meta'] == 200


def test_alerta_so_com_3_dias_consecutivos_abaixo(tmp_path):
    # 3 dias, cada um com 60 ops: 10 wins (16%) -> bem abaixo do break-even
    ops, i = [], 0
    for dia in range(3):
        for k in range(60):
            res = 'win' if k < 10 else 'loss'
            ops.append(_op(i, T0 + dia * DIA + 3600 + k, res)); i += 1
    # um win grande para o break-even existir (win e loss presentes)
    assert rd.alerta_queda(ops)['alerta'] is True
    # so 2 dias: sem alerta
    assert rd.alerta_queda(ops[:120])['alerta'] is False
    # dia 3 bom: sem alerta
    bom = ops[:120] + [dict(_op(1000 + k, T0 + 2 * DIA + 7200 + k, 'win'))
                       for k in range(60)]
    assert rd.alerta_queda(bom)['alerta'] is False


def test_alerta_ignora_legado_e_nunca_bloqueia():
    leg = [dict(_op(i, T0 + i, 'loss'), origem='legado') for i in range(80)]
    assert rd.alerta_queda(leg)['alerta'] is False


def test_resumo_texto_e_dir_vazio(tmp_path):
    r = rd.resumo(tmp_path)
    t = rd.texto(r)
    assert 'DEMO: N=0' in t and 'Criterio REAL: 0/200' in t
    assert 'sem alerta' in t
    ops = [_op(i, T0 + i, 'win', conta='REAL') for i in range(3)] + [
        _op(9, T0 + 9, 'loss')]
    _grava(tmp_path, ops)
    t = rd.texto(rd.resumo(tmp_path))
    assert 'REAL: N=3' in t and 'DEMO: N=1' in t


def test_report_8h_com_ops_dir_e_sem_ele_identico(tmp_path):
    import sqlite3
    import sys
    from datetime import datetime, timezone
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    import report_8h
    from engine.storage.db import connect  # noqa: F401
    db = tmp_path / 'o.db'
    c = sqlite3.connect(db)
    c.executescript((Path(__file__).resolve().parents[1]
                     / 'engine/storage/schema.sql').read_text(
                         encoding='utf-8'))
    c.commit()
    c.close()
    now = datetime(2026, 11, 26, tzinfo=timezone.utc)
    a = report_8h.generate(str(db), 8, str(tmp_path / 'a'), now)
    ops = tmp_path / 'ops'
    _grava(ops, [_op(1, T0, 'win', conta='REAL')])
    b = report_8h.generate(str(db), 8, str(tmp_path / 'b'), now,
                           ops_dir=str(ops))
    ta, tb = a.read_text(encoding='utf-8'), b.read_text(encoding='utf-8')
    assert tb.startswith(ta.rstrip('\n'))
    assert 'DESEMPENHO' in tb and 'DESEMPENHO' not in ta


def test_relay_bloco_desempenho_cache_e_falha_none(tmp_path):
    from engine.application import forex_demo_relay as rel
    rel._DESEMP_CACHE.clear()
    ops = [_op(i, T0 + i, 'win', conta='REAL') for i in range(3)]
    _grava(tmp_path / 'ops', ops)
    st = rel.montar_status(tmp_path, utc=lambda: 5000)
    d = st['desempenho']
    assert d['por_conta']['REAL']['n'] == 3
    assert d['placar_real']['ops'] == 3 and d['placar_real']['meta'] == 200
    assert d['curva']['pontos'] == [] and len(d['calibracao']) == 5
    assert d['alerta_queda']['alerta'] is False
    json.dumps(d, allow_nan=False)
    # cache de 60 s: novo op nao aparece antes; aparece depois
    _grava(tmp_path / 'ops', [_op(99, T0 + 99, 'loss', conta='REAL')])
    assert rel.montar_status(
        tmp_path, utc=lambda: 5030)['desempenho']['por_conta']['REAL'][
            'n'] == 3
    assert rel.montar_status(
        tmp_path, utc=lambda: 5100)['desempenho']['por_conta']['REAL'][
            'n'] == 4
    # pasta sem ops: bloco zerado, nunca levanta
    rel._DESEMP_CACHE.clear()
    vazio = rel.montar_status(tmp_path / 'nada', utc=lambda: 5000)
    assert vazio['desempenho']['por_conta']['DEMO']['n'] == 0
