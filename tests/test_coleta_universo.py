"""Coletor publico do universo forex: so dados, REAL off, ro com WAL."""
import asyncio
import hashlib
import json
import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.ops import coleta_universo as cu  # noqa: E402
from engine.ops.coleta_publica_deriv import MARKET_CLOSED_REFUSAL_SHA256, Refused, SessionRefused  # noqa: E402,E501
from engine.ops.coleta_publica_escada import RefusalLadder  # noqa: E402

T0 = 1_700_000_040   # multiplo de 60


def _run(c):
    return asyncio.run(c)


def test_flag_off_main_nao_faz_nada(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(cu.FLAG, raising=False)
    assert cu.main(['--root', str(tmp_path / 'r')]) == 2
    assert not (tmp_path / 'r').exists()
    assert 'COLETA_UNIVERSO_OFF' in capsys.readouterr().out


def test_pares_25_e_env_so_reduz():
    assert len(cu.lista_de_pares({})) == 25
    assert cu.lista_de_pares({cu.ENV_PARES: 'frxEURUSD,frxGBPUSD'}) == [
        'frxEURUSD', 'frxGBPUSD']
    with pytest.raises(Refused):
        cu.lista_de_pares({cu.ENV_PARES: 'frxEURUSD,frxXYZABC'})
    with pytest.raises(Refused):
        cu.lista_de_pares({cu.ENV_PARES: 'R_100'})


def test_agregador_so_fecha_depois_do_minuto():
    a = cu.Agregador60()
    for i, q in enumerate(range(0, 60, 2)):
        a.tick('frxEURUSD', T0 + q, Decimal('1.1') + Decimal(i) / 1000)
    assert a.fecha_ate(T0 + 30) == []          # minuto em formacao: nada
    assert a.fecha_ate(T0 + 61) == []          # falta o grace
    (c,) = a.fecha_ate(T0 + 62)
    assert c['epoch'] == T0 and c['tick_count'] == 30 and c['complete'] == 1
    assert c['open'] == 1.1 and c['close'] == pytest.approx(1.129)
    assert c['high'] == c['close'] and c['low'] == c['open']
    assert a.fecha_ate(T0 + 999) == []         # nao sai duas vezes


def test_agregador_candle_incompleto_e_so_flag():
    a = cu.Agregador60()
    a.tick('frxEURUSD', T0 + 5, Decimal('1.0'))
    a.tick('frxEURUSD', T0 + 50, Decimal('1.1'))   # lacuna de 45 s (> 30)
    (c,) = a.fecha_ate(T0 + 70)
    assert c['complete'] == 0 and c['tick_count'] == 2   # candle NAO descartado
    b = cu.Agregador60()
    b.tick('frxGBPUSD', T0 + 40, Decimal('1.3'))    # inicio tardio
    (d,) = b.fecha_ate(T0 + 70)
    assert d['complete'] == 0 and d['tick_count'] == 1


def test_lacuna_de_30s_ainda_e_completo_e_31_nao():
    assert cu.TOL_LACUNA_S == 30
    a = cu.Agregador60()
    for q in (0, 30, 59):
        a.tick('frxEURUSD', T0 + q, Decimal('1.0'))
    assert a.fecha_ate(T0 + 70)[0]['complete'] == 1     # lacuna maxima 30
    a = cu.Agregador60()
    for q in (0, 31, 59):
        a.tick('frxEURUSD', T0 + q, Decimal('1.0'))
    assert a.fecha_ate(T0 + 70)[0]['complete'] == 0     # lacuna 31


def test_tick_atrasado_atualiza_o_candle_nunca_descarta():
    a = cu.Agregador60()
    for q in (0, 20, 40, 59):
        a.tick('frxEURUSD', T0 + q, Decimal('1.0'))
    (c1,) = a.fecha_ate(T0 + 70)
    assert c1['tick_count'] == 4 and c1['high'] == 1.0 and c1['revision'] == 0
    a.tick('frxEURUSD', T0 + 10, Decimal('2.0'))     # chega atrasado
    (c2,) = a.fecha_ate(T0 + 71)
    assert c2['epoch'] == T0 and c2['tick_count'] == 5 and c2['high'] == 2.0
    assert c2['revision'] == 1                          # sobe a cada reescrita
    a.tick('frxEURUSD', T0 + 11, Decimal('3.0'))
    (c3,) = a.fecha_ate(T0 + 72)
    assert c3['revision'] == 2 and c3['tick_count'] == 6
    assert a.atualizados == 2 and a.atrasados == 0


def test_retencao_e_de_2_min_apos_o_fim_do_minuto():
    assert cu.RETENCAO_S == 120
    fim = T0 + 60
    a = cu.Agregador60()
    a.tick('frxEURUSD', T0 + 1, Decimal('1.0'))
    a.tick('frxEURUSD', T0 + 59, Decimal('1.0'))
    a.fecha_ate(fim + 2)
    a.tick('frxGBPUSD', fim + 120, Decimal('1.5'))      # relogio chega a fim+120
    a.fecha_ate(fim + 120)
    a.tick('frxEURUSD', T0 + 5, Decimal('2.0'))          # ainda dentro: reescreve
    assert a.atualizados == 1
    a.tick('frxGBPUSD', fim + 121, Decimal('1.5'))
    a.fecha_ate(fim + 121)                               # poda: passou de 2 min
    a.tick('frxEURUSD', T0 + 6, Decimal('3.0'))
    assert a.atrasados == 1


def test_atrasado_alem_da_retencao_so_no_cru_sem_trocar_candle():
    a = cu.Agregador60()
    a.tick('frxEURUSD', T0, Decimal('1.0'))
    a.tick('frxEURUSD', T0 + 59, Decimal('1.0'))
    a.fecha_ate(T0 + 70)
    a.tick('frxGBPUSD', T0 + cu.RETENCAO_S + 500, Decimal('1.5'))
    a.fecha_ate(T0 + cu.RETENCAO_S + 700)             # poda a retencao
    a.tick('frxEURUSD', T0 + 3, Decimal('9.0'))       # velho demais
    assert a.atrasados == 1
    assert [c for c in a.fecha_ate(T0 + cu.RETENCAO_S + 900)
            if c['symbol'] == 'frxEURUSD'] == []


def test_reescrita_do_candle_no_sqlite_e_tick_count(tmp_path):
    s = cu.Store(tmp_path / 'u.sqlite')
    base = {'symbol': 'frxEURUSD', 'epoch': T0, 'open': 1.0, 'high': 1.0,
            'low': 1.0, 'close': 1.0, 'tick_count': 4, 'complete': 0}
    s.candle(base)
    s.candle(dict(base, high=2.0, tick_count=5, complete=1, revision=1))
    s.flush()
    assert s.db.execute(
        'SELECT count(*), max(tick_count), max(high), max(complete), max(revision) FROM candles'
    ).fetchone() == (1, 5, 2.0, 1, 1)
    cols = [r[1] for r in s.db.execute("PRAGMA table_info('candles')")]
    assert 'tick_count' in cols and 'revision' in cols and 'n' not in cols
    s.close()


def test_agregador_pares_independentes():
    a = cu.Agregador60()
    for s in ('frxEURUSD', 'frxGBPUSD'):
        a.tick(s, T0, Decimal('1.5'))
        a.tick(s, T0 + 59, Decimal('1.6'))
    assert {c['symbol'] for c in a.fecha_ate(T0 + 100)} == {
        'frxEURUSD', 'frxGBPUSD'}


def test_store_wal_indice_e_chave_unica(tmp_path):
    s = cu.Store(tmp_path / 'u.sqlite')
    assert s.db.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
    idx = [r[1] for r in s.db.execute("PRAGMA index_list('ticks')")]
    assert 'ix_ticks_symbol_epoch' in idx
    s.tick('frxEURUSD', T0, Decimal('1.1'), 1.0)
    s.tick('frxEURUSD', T0, Decimal('1.1'), 2.0)   # duplicado
    s.tick('frxEURUSD', T0, Decimal('1.2'), 3.0)   # outro quote, mesmo epoch
    s.flush()
    assert s.db.execute('SELECT count(*) FROM ticks').fetchone()[0] == 2
    assert s.duplicados == 1
    s.close()


def test_candles_no_formato_do_historico_e_leitor_ro_com_wal(tmp_path):
    from engine.agents import seletor_sombra as ss
    from engine.data import history_repository as hr
    p = tmp_path / 'u.sqlite'
    s = cu.Store(p)
    a = cu.Agregador60()
    for m in range(5):
        for q in (0, 20, 40, 59):
            a.tick('frxEURUSD', T0 + 60 * m + q, Decimal('1.1') + Decimal(m) / 100)
    for c in a.fecha_ate(T0 + 600):
        s.candle(c)
    s.flush()      # escritor continua ABERTO (WAL ativo, -wal/-shm existem)
    r = ss.abre_historico_ro(p)
    rows = hr._base_rows(r, 'frxEURUSD')
    assert len(rows) == 5 and rows[0][0] == T0
    assert hr.manifest(r, 'frxEURUSD')
    for sql in ("INSERT INTO candles VALUES ('x',60,1,1,1,1,1,1,1)",
                "DELETE FROM ticks", "CREATE TABLE z(a)"):
        with pytest.raises(sqlite3.OperationalError):
            r.execute(sql)
    r.close()
    # o seletor serve o historico desse mesmo arquivo WAL, em ro
    from engine.agents.analysis_selection import AnalysisSelection
    sel = AnalysisSelection.from_json(json.dumps({
        'symbol': 'frxEURUSD', 'granularity_s': 60,
        'candle_type': 'standard_ohlc', 'display_type': 'candlestick',
        'history_start_epoch': T0, 'history_end_epoch': T0 + 300,
        'evidence_refs': []}), approved_symbols=['frxEURUSD'])
    res = ss.servir_historico(sel, 7, p, ['frxEURUSD'], agora=T0 + 3600)
    assert res['historico'] == 'servido' and res['barras'] == 5
    s.close()


def test_leitor_ro_depois_que_o_escritor_fechou(tmp_path):
    from engine.agents import seletor_sombra as ss
    p = tmp_path / 'u.sqlite'
    s = cu.Store(p)
    s.candle({'symbol': 'frxEURUSD', 'epoch': T0, 'open': 1.0, 'high': 1.1,
              'low': 0.9, 'close': 1.05, 'tick_count': 3, 'complete': 1})
    s.close()
    r = ss.abre_historico_ro(p)
    assert r.execute('SELECT count(*) FROM candles').fetchone()[0] == 1
    with pytest.raises(sqlite3.OperationalError):
        r.execute('DELETE FROM candles')
    r.close()


# ---- sessao com ws falso e relogio falso

class _Clock:
    def __init__(self):
        self.t = 0.0

    def mono(self):
        return self.t

    async def sleep(self, s):
        self.t += s


class _Ws:
    def __init__(self, clock, frames):
        self.clock, self.frames, self.sent, self.fechou = clock, list(frames), [], False

    async def send(self, raw):
        self.sent.append((self.clock.t, json.loads(raw)))

    async def recv(self):
        if self.frames:
            f = self.frames.pop(0)
            return f(self) if callable(f) else f
        self.clock.t += 1
        raise asyncio.TimeoutError()

    async def close(self):
        self.fechou = True


def _tick(sym, idx, ep, q):
    return json.dumps({'msg_type': 'tick', 'req_id': cu.REQ_ID_BASE + idx,
                       'tick': {'symbol': sym, 'epoch': ep, 'quote': q}})


def _erro(idx, code):
    return json.dumps({'req_id': cu.REQ_ID_BASE + idx,
                       'error': {'code': code, 'message': 'x'}})


def _sessao(tmp_path, ws, pares, deadline, clock):
    s = cu.Store(tmp_path / 'u.sqlite')

    async def conecta():
        return ws
    res = _run(cu.sessao(s, cu.Agregador60(), pares, conecta=conecta,
                         mono=clock.mono, wall=lambda: T0 + 5000,
                         sleep=clock.sleep, deadline=deadline))
    return s, res


def test_um_subscribe_a_cada_2s_e_so_frames_publicos(tmp_path):
    ck = _Clock()
    pares = ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY']
    ws = _Ws(ck, [])
    s, res = _sessao(tmp_path, ws, pares, 10, ck)
    assert res == 'FIM' and ws.fechou
    assert [t for t, _ in ws.sent] == [0.0, 2.0, 4.0]
    for _, f in ws.sent:
        assert set(f) == {'ticks', 'subscribe', 'req_id'} and f['subscribe'] == 1
    assert [f['ticks'] for _, f in ws.sent] == pares
    s.close()


def test_tick_vira_candle_fechado_so_depois_do_minuto(tmp_path):
    ck = _Clock()
    fr = [_tick('frxEURUSD', 0, T0 + q, 1.1) for q in (1, 20, 40, 58)]
    fr.append(_tick('frxEURUSD', 0, T0 + 75, 1.2))   # minuto seguinte abre
    ws = _Ws(ck, fr)
    s, _ = _sessao(tmp_path, ws, ['frxEURUSD'], 6, ck)
    rows = s.db.execute('SELECT epoch,tick_count,complete FROM candles').fetchall()
    assert rows[0][:2] == (T0, 4)   # fechou pelo 5o tick (max_epoch avancou)
    assert s.db.execute('SELECT count(*) FROM ticks').fetchone()[0] == 5
    s.close()


def test_mercado_fechado_em_todos_devolve_status(tmp_path):
    ck = _Clock()
    # o codigo em claro nao esta no repo (so o sha): usa o nome conhecido
    code = 'MarketIsClosed'
    if hashlib.sha256(code.encode()).hexdigest() != MARKET_CLOSED_REFUSAL_SHA256:
        pytest.skip('codigo em claro nao confere com o sha do repo')
    ws = _Ws(ck, [_erro(0, code), _erro(1, code)])
    s, res = _sessao(tmp_path, ws, ['frxEURUSD', 'frxGBPUSD'], 60, ck)
    assert res == 'MERCADO_FECHADO'
    s.close()


def test_ratelimit_levanta_sessionrefused(tmp_path):
    ck = _Clock()
    ws = _Ws(ck, [_erro(0, 'RateLimit')])
    with pytest.raises(SessionRefused):
        _sessao(tmp_path, ws, ['frxEURUSD'], 60, ck)
    assert ws.fechou


@pytest.mark.parametrize('frame', [
    _tick('frxGBPUSD', 0, T0, 1.1),                 # simbolo trocado
    _tick('frxEURUSD', 0, T0, -1),                  # quote invalida
    _tick('frxEURUSD', 0, 'x', 1.1),                # epoch invalido
    json.dumps({'msg_type': 'tick', 'req_id': 999,  # correlacao
                'tick': {'symbol': 'frxEURUSD', 'epoch': T0, 'quote': 1}}),
    '[]', 'nao e json',
])
def test_frame_fora_do_contrato_para_a_sessao(tmp_path, frame):
    ck = _Clock()
    with pytest.raises(Refused):
        _sessao(tmp_path, _Ws(ck, [frame]), ['frxEURUSD'], 60, ck)


def test_acima_do_teto_de_assinaturas_e_recusado(tmp_path):
    ck = _Clock()
    pares = ['p%d' % i for i in range(cu.MAX_ASSINATURAS_POR_CONEXAO + 1)]
    with pytest.raises(Refused):
        _sessao(tmp_path, _Ws(ck, []), pares, 5, ck)


def test_roda_ratelimit_trava_a_escada(tmp_path):
    ck = _Clock()
    s = cu.Store(tmp_path / 'u.sqlite')
    ladder = RefusalLadder(str(tmp_path / 'l.json'))

    async def conecta():
        return _Ws(ck, [_erro(0, 'RateLimit')])
    with pytest.raises(Refused):
        _run(cu.roda(s, ['frxEURUSD'], ladder, conecta=conecta,
                     mono=ck.mono, wall=lambda: T0, sleep=ck.sleep,
                     deadline=100))
    assert Path(str(tmp_path / 'l.json') + '.latch').exists()
    s.close()


def test_roda_transitorio_espera_e_reconecta(tmp_path):
    ck = _Clock()
    s = cu.Store(tmp_path / 'u.sqlite')
    ladder = RefusalLadder(str(tmp_path / 'l.json'))
    n = {'i': 0}

    async def conecta():
        n['i'] += 1
        return _Ws(ck, [_erro(0, 'ServiceUnavailable')] if n['i'] == 1 else [])
    st = _run(cu.roda(s, ['frxEURUSD'], ladder, conecta=conecta, mono=ck.mono,
                      wall=lambda: T0, sleep=ck.sleep, deadline=1000))
    assert st == 'FIM' and n['i'] >= 2 and ck.t >= 300
    s.close()


def test_roda_queda_de_transporte_reconecta_com_atraso(tmp_path):
    ck = _Clock()
    s = cu.Store(tmp_path / 'u.sqlite')
    n = {'i': 0}

    class Cai(_Ws):
        async def recv(self):
            raise OSError('caiu')

    async def conecta():
        n['i'] += 1
        return Cai(ck, []) if n['i'] == 1 else _Ws(ck, [])
    st = _run(cu.roda(s, ['frxEURUSD'], RefusalLadder(str(tmp_path / 'l.json')),
                      conecta=conecta, mono=ck.mono, wall=lambda: T0,
                      sleep=ck.sleep, deadline=200))
    assert st == 'FIM' and n['i'] >= 2   # 2a sessao ociosa tambem reconecta
    assert s.db.execute("SELECT count(*) FROM events WHERE kind='TRANSPORT_GAP'").fetchone()[0] >= 1
    s.close()


def test_um_escritor_por_arquivo(tmp_path):
    with cu.LockEscritor(tmp_path / 'x.lock'):
        with pytest.raises(Refused):
            with cu.LockEscritor(tmp_path / 'x.lock'):
                pass
    with cu.LockEscritor(tmp_path / 'x.lock'):
        pass


def test_codigo_nao_tem_token_authorize_nem_ordem():
    import ast
    tree = ast.parse(Path(cu.__file__).read_text(encoding='utf-8'))
    textos = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            textos.append(n.value.lower())
        if isinstance(n, ast.Name):
            textos.append(n.id.lower())
        if isinstance(n, ast.Attribute):
            textos.append(n.attr.lower())
    doc = ast.get_docstring(tree, clean=False).lower()
    textos = [t for t in textos if t != doc]
    for proibido in ('authorize', 'buy', 'proposal', 'api_token', 'password'):
        assert not any(proibido in t for t in textos), proibido
    assert cu.MODE == 'PUBLIC_DATA_ONLY'
