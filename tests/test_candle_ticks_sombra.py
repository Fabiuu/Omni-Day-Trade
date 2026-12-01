from types import SimpleNamespace

from engine.data.candle_ticks_sombra import candle_local, compara
import scripts.aceite_1_live_demo as m

TICKS = [(100, 1.0), (110, 1.2), (130, 0.9), (159, 1.1), (161, 1.3)]


def test_candle_local_ohlc_e_pronto():
    c = candle_local(TICKS, 100)
    assert (c['open'], c['high'], c['low'], c['close']) == (1.0, 1.2, 0.9, 1.1)
    assert c['n_ticks'] == 4 and c['pronto_epoch'] == 161


def test_sem_ticks_no_minuto_e_entrada_invalida():
    assert candle_local([(10, 1.0)], 100) is None
    assert candle_local([('x', 1)], 100) is None
    assert candle_local(TICKS, 'a') is None


def test_compara_com_api():
    api = SimpleNamespace(open=1.0, high=1.2, low=0.9, close=1.05)
    d = compara(candle_local(TICKS, 100), api)
    assert d['status'] == 'ok' and d['d_close'] == 0.05 and d['d_open'] == 0.0
    assert compara(None, api)['status'] == 'sem_local'
    assert compara(candle_local(TICKS, 100), None)['status'] == 'sem_api'


def test_log_sombra_so_loga_e_nao_decide():
    api = SimpleNamespace(epoch=100, open=1.0, high=1.2, low=0.9, close=1.1)
    feed = SimpleNamespace(ticks=TICKS, batch=SimpleNamespace(closed=[api]))
    achados = []
    r = m._candle_ticks_sombra_log(feed, 'frxAUDCAD', 160, 160, 200, 163.0,
                                   lambda **kw: achados.append(kw))
    assert r is None and len(achados) == 1
    kw = achados[0]
    assert kw['gate_reason'] == 'candle_ticks_sombra' and kw['approved'] is False
    assert kw['local_pronto_lag_s'] == 1 and kw['api_lag_s'] == 3.0
    assert kw['comparacao']['d_close'] == 0.0


def test_chamada_so_com_flag_on():
    i = m.__file__ and open(m.__file__, encoding='utf-8').read()
    j = i.index("_candle_ticks_sombra_log(\n                                feeds[symbol]")
    assert "os.environ.get('ODT_CANDLE_TICKS') == '1'" in i[j - 300:j]
