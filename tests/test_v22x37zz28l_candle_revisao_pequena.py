"""v22x37zz28l: revisao de candle nunca derruba o feed (opt-in), reproduz o
loop do soak 08:44/08:56 (epoch historico revisado em 0,4 pip)."""
import sys
from datetime import datetime, timezone
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.data.forex_public_feed import ForexPublicFeed
from engine.data.current_public_stream import StreamStopped
from test_forex_public_feed import NOW, history_frame

PAR_JPY = 'frxUSDJPY'  # mesma regra de pip do AUDJPY
PAR_NZD = 'frxEURUSD'  # pip 0,0001 como AUDNZD
FLAG = 'ODT_CANDLE_REVISAO_SEM_STOP'


def _feed(par):
    f = ForexPublicFeed(par, history_count=100)
    f.ingest_candles(history_frame(f), datetime.fromtimestamp(NOW, timezone.utc))
    return f


def _snapshot(f, now2, antiga, close):
    req = f.requests()[0]
    ep = now2 - now2 % 60
    frame = dict(msg_type='candles', req_id=1, echo_req=req, candles=[
        dict(epoch=ep - 60 * i, open=1., high=2., low=.5, close=1.1)
        for i in range(99, -1, -1)])
    for c in frame['candles']:
        if c['epoch'] == antiga:
            c['close'] = close
    return frame


def _pip(par):
    return 0.01 if 'JPY' in par else 0.0001


@pytest.mark.parametrize('par', [PAR_JPY, PAR_NZD])
def test_loop_legado_cada_reconnect_cai_de_novo(monkeypatch, par):
    monkeypatch.delenv(FLAG, raising=False)
    f = _feed(par)
    antiga = f.batch.closed[-6].epoch
    for k in range(3):
        f.reset_para_reconnect()
        now2 = NOW + 240 + 60 * k
        with pytest.raises(StreamStopped, match='candle_revised'):
            f.ingest_candles(_snapshot(f, now2, antiga, 1.1 + 0.4 * _pip(par)),
                             datetime.fromtimestamp(now2, timezone.utc))


@pytest.mark.parametrize('par', [PAR_JPY, PAR_NZD])
def test_flag_absorve_0_4_pip_sem_stop_e_sem_loop(monkeypatch, par):
    monkeypatch.setenv(FLAG, '1')
    f = _feed(par)
    antiga = f.batch.closed[-6].epoch
    novo_close = 1.1 + 0.4 * _pip(par)
    for k in range(4):
        f.reset_para_reconnect()
        now2 = NOW + 240 + 60 * k
        f.ingest_candles(_snapshot(f, now2, antiga, novo_close),
                         datetime.fromtimestamp(now2, timezone.utc))
    assert f.candle_revisoes_ok == 1
    barra = [c for c in f.batch.closed if c.epoch == antiga][0]
    assert abs(barra.close - novo_close) < 1e-12
    d = f.last_candle_revisao_ok
    assert d['par'] == par and d['epoch'] == antiga
    assert d['dif_max_pips'] == 0.4 and d['suspeita'] is False
    assert f.candles_suspeitos == ()


def test_revisao_incremental_da_cauda_absorvida(monkeypatch):
    monkeypatch.setenv(FLAG, '1')
    f = _feed(PAR_NZD)
    ult = f.batch.closed[-1].epoch
    now = NOW + 60
    ep = now - now % 60
    frame = dict(msg_type='candles', req_id=1, echo_req=f.requests()[0],
                 candles=[dict(epoch=ult, open=1., high=2., low=.5,
                               close=1.1 + 0.00004),
                          dict(epoch=ep - 60, open=1., high=2., low=.5,
                               close=1.1)])
    f.ingest_candles(frame, datetime.fromtimestamp(now, timezone.utc))
    assert f.candle_revisoes_ok >= 1


@pytest.mark.parametrize('par', [PAR_JPY, PAR_NZD])
def test_delta_acima_de_2_pips_marca_suspeito_e_segue(monkeypatch, par):
    monkeypatch.setenv(FLAG, '1')
    f = _feed(par)
    antiga = f.batch.closed[-6].epoch
    f.reset_para_reconnect()
    now2 = NOW + 240
    f.ingest_candles(_snapshot(f, now2, antiga, 1.1 + 3.0 * _pip(par)),
                     datetime.fromtimestamp(now2, timezone.utc))
    assert antiga in f.candles_suspeitos
    assert f.last_candle_revisao_ok['suspeita'] is True
    assert f.candle_revisoes_ok == 1


def test_valor_nao_finito_ou_flag_diferente_de_1_segue_legado(monkeypatch):
    monkeypatch.setenv(FLAG, '0')
    f = _feed(PAR_NZD)
    antiga = f.batch.closed[-6].epoch
    f.reset_para_reconnect()
    now2 = NOW + 240
    with pytest.raises(StreamStopped, match='candle_revised'):
        f.ingest_candles(_snapshot(f, now2, antiga, 1.1 + 0.00004),
                         datetime.fromtimestamp(now2, timezone.utc))
