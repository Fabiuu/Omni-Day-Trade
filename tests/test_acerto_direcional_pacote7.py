import json
import sqlite3
import pathlib
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from scripts import acerto_direcional as ad  # noqa: E402


def _db(path):
    c = sqlite3.connect(str(path))
    c.executescript(
        (RAIZ / 'engine' / 'storage' / 'schema.sql').read_text(
            encoding='utf-8'))
    return c


def _sinal(c, sym, ep, dire, reasons='["v:panel_db_no_order"]', ap=1, st=0):
    cur = c.execute("INSERT INTO signals(symbol,epoch,regime,indicators,conta)"
                    " VALUES(?,?,'live','{}','DEMO')", (sym, ep))
    c.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,"
              "approved,stake,reasons,conta) VALUES(?,?,0,900,?,?,?,'DEMO')",
              (cur.lastrowid, dire, ap, st, reasons))


def _m1(c, sym, abertura, close):
    c.execute("INSERT OR REPLACE INTO candles VALUES(?,60,?,?,?,?,?)",
              (sym, abertura, close, close, close, close))


def test_wilson_valores_conhecidos():
    assert ad.wilson(0, 0) == (None, None)
    lo, hi = ad.wilson(5, 10)
    assert abs(lo - 0.2366) < 1e-3 and abs(hi - 0.7634) < 1e-3
    lo, hi = ad.wilson(10, 10)
    assert hi == 1.0 and lo > 0.69


def test_acerto_erro_nulo_sem_candle(tmp_path):
    p = tmp_path / 'run.sqlite'
    c = _db(p)
    E = 90000  # epoch de fechamento da borda
    for sym, dire, ent, sai in (('A', 'CALL', 1.0, 1.5),   # acerto
                                ('B', 'PUT', 1.0, 1.5),    # erro
                                ('C', 'PUT', 1.0, 0.5),    # acerto
                                ('D', 'CALL', 1.0, 1.0)):  # nulo
        _sinal(c, sym, E, dire)
        _m1(c, sym, E - 60, ent)
        _m1(c, sym, E + 900 - 60, sai)
    _sinal(c, 'E', E, 'CALL')  # sem candle de expiracao
    _m1(c, 'E', E - 60, 1.0)
    _sinal(c, 'F', E, 'CALL', reasons='["v:outro"]')   # fora do filtro
    _sinal(c, 'G', E, 'CALL', ap=0)                    # nao aprovado
    _sinal(c, 'H', E, 'CALL', st=1)                    # com stake
    c.commit()
    c.close()
    ro = ad._ro(p)
    itens = ad.avalia(ro, ad.carrega_sinais(ro))
    ro.close()
    assert len(itens) == 5
    rel = ad.relatorio(itens)
    t = rel['total']
    assert (t['sinais'], t['n'], t['acertos'], t['nulos'],
            t['sem_candle']) == (5, 3, 2, 1, 1)
    assert t['taxa'] == round(2 / 3, 4)
    assert set(rel['por_par']) == {'A', 'B', 'C', 'D', 'E'}
    assert list(rel['por_janela']) == [str(E)]
    assert 'nao prova vantagem' in rel['aviso']
    assert 'Wilson' in ad.formata(rel)


def test_somente_leitura_e_cycle_log(tmp_path, capsys):
    p = tmp_path / 'run.sqlite'
    c = _db(p)
    _sinal(c, 'A', 90000, 'CALL')
    c.commit()
    c.close()
    antes = p.read_bytes()
    log = tmp_path / 'cycle-log.jsonl'
    log.write_text(
        json.dumps({'gate_reason': 'panel_db_no_order'}) + '\n'
        + 'lixo\n'
        + json.dumps({'gate_reason': 'cobertura_janela',
                      'cob_borda_epoch': 90000, 'cob_elegiveis': 25,
                      'cob_despachadas': 0}) + '\n', encoding='utf-8')
    assert ad.main(['--db', str(p), '--cycle-log', str(log), '--json']) == 0
    out = json.loads(capsys.readouterr().out)
    assert out['cycle_log'] == {'panel_db_no_order': 1,
                                'janelas_cobertura': 1,
                                'linhas_invalidas': 1}
    assert out['total']['sem_candle'] == 1
    assert p.read_bytes() == antes
