"""v22x37z: contagens de candles pendentes (poll count=2 x snapshot count=100,
mesmo req_id=1). Cada resposta valida consome UMA contagem; duplicada ou fora
de ordem nao passa duas vezes; reconexao limpa; parser estrito intacto."""
import sys
from datetime import datetime, timezone
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.data.forex_public_feed import ForexPublicFeed, PAIRS  # noqa
from engine.data.current_public_stream import StreamStopped  # noqa
from test_forex_public_feed import history_frame, NOW  # noqa


def _dt(t):
    return datetime.fromtimestamp(t, timezone.utc)


def _resp(sym, now, count, echo_count=None):
    ep0 = now - now % 60
    rq = dict(ticks_history=sym, count=count if echo_count is None else echo_count,
              end='latest', style='candles', granularity=60, req_id=1)
    return dict(msg_type='candles', req_id=1, echo_req=rq, candles=[
        dict(epoch=ep0 - 60 * i, open=1., high=2., low=.5, close=1.1)
        for i in range(count - 1, -1, -1)])


def _feed_apos_reconnect():
    f = ForexPublicFeed(PAIRS[0], history_count=100)
    f.ingest_candles(history_frame(f), _dt(NOW))
    f.reset_para_reconnect()
    return f


def test_snapshot_100_depois_poll_2_ambas_respostas_passam():
    f = _feed_apos_reconnect()
    rq1 = f.requests()[0]          # snapshot completo pos-reconnect
    rq2 = f.requests()[0]          # poll incremental antes da resposta
    assert rq1['count'] == 100 and rq2['count'] == 2
    sym = f.config.symbol
    agora = NOW + 60
    f.ingest_candles(_resp(sym, agora, 100), _dt(agora))   # chega o snapshot
    assert len(f.batch.closed) == 100
    f.ingest_candles(_resp(sym, agora, 2), _dt(agora))     # depois o poll
    assert f._contagens_pendentes == []


def test_poll_2_chega_antes_do_snapshot_100_fora_de_ordem_passa_uma_vez_cada():
    f = _feed_apos_reconnect()
    f.requests(); f.requests()
    sym = f.config.symbol
    agora = NOW + 60
    f.ingest_candles(_resp(sym, agora, 2), _dt(agora))
    f.ingest_candles(_resp(sym, agora, 100), _dt(agora))
    assert f._contagens_pendentes == []


def test_resposta_duplicada_nao_passa_duas_vezes():
    f = _feed_apos_reconnect()
    f.requests(); f.requests()
    sym = f.config.symbol
    agora = NOW + 60
    f.ingest_candles(_resp(sym, agora, 100), _dt(agora))
    with pytest.raises(StreamStopped):
        f.ingest_candles(_resp(sym, agora, 100), _dt(agora))
    assert f.stopped_reason == 'invalid_candles'


def test_poll_duplicado_apos_consumido_nao_passa():
    f = _feed_apos_reconnect()
    f.requests(); f.requests()
    sym = f.config.symbol
    agora = NOW + 60
    f.ingest_candles(_resp(sym, agora, 100), _dt(agora))
    f.ingest_candles(_resp(sym, agora, 2), _dt(agora))
    with pytest.raises(StreamStopped):
        f.ingest_candles(_resp(sym, agora, 2), _dt(agora))


def test_eco_com_contagem_nunca_pedida_nao_passa():
    f = _feed_apos_reconnect()
    f.requests(); f.requests()
    agora = NOW + 60
    with pytest.raises(StreamStopped):
        f.ingest_candles(_resp(f.config.symbol, agora, 100, echo_count=50), _dt(agora))


def test_100_linhas_com_eco_2_continua_invalido_sem_mascarar_servidor():
    f = _feed_apos_reconnect()
    f.requests(); f.requests()
    agora = NOW + 60
    # servidor ignora count=2: eco 2 (pendente) mas 100 linhas: parse estrito recusa
    with pytest.raises(StreamStopped):
        f.ingest_candles(_resp(f.config.symbol, agora, 100, echo_count=2), _dt(agora))
    assert f.stopped_reason == 'invalid_candles'


def test_reconexao_limpa_o_conjunto_pendente():
    f = _feed_apos_reconnect()
    f.requests(); f.requests()
    assert sorted(f._contagens_pendentes) == [2, 100]
    f.reset_para_reconnect()
    assert f._contagens_pendentes == []
    agora = NOW + 60
    with pytest.raises(StreamStopped):  # resposta da conexao anterior
        f.ingest_candles(_resp(f.config.symbol, agora, 100), _dt(agora))


def test_retry_unico_registra_100_e_a_resposta_funde_uma_vez():
    f = ForexPublicFeed(PAIRS[0], history_count=100)
    f.ingest_candles(history_frame(f), _dt(NOW))
    agora = NOW + 600
    f.requests()                                   # poll 2
    bad = _resp(f.config.symbol, agora, 100, echo_count=2)
    with pytest.raises(StreamStopped):
        f.ingest_candles(bad, _dt(agora))
    rq = f.retry_snapshot_unico()
    assert rq['count'] == 100 and 100 in f._contagens_pendentes
    f.ingest_candles(_resp(f.config.symbol, agora, 100), _dt(agora))
    assert 100 not in f._contagens_pendentes


def _tick(sym, epoch):
    import json
    return json.dumps(dict(msg_type='tick', req_id=2,
                           echo_req=dict(ticks=sym, subscribe=1, req_id=2),
                           subscription=dict(id='fixture'),
                           tick=dict(symbol=sym, epoch=epoch, quote=1.2)))


def test_tick_entre_o_snapshot_e_a_resposta_nao_troca_a_contagem():
    # Causa raiz: ingest_tick chamava requests(), que trocava a contagem em
    # curso para 2 (e consumia o snapshot pendente) a cada tick.
    f = _feed_apos_reconnect()
    rq = f.requests()[0]
    assert rq['count'] == 100
    sym = f.config.symbol
    agora = NOW + 60
    for i in range(3):
        f.ingest_tick(_tick(sym, agora + i), received_epoch=agora + i, monotonic_now=100 + i)
    assert f._count_em_curso == 100 and f._contagens_pendentes == [100]
    f.ingest_candles(_resp(sym, agora, 100), _dt(agora))
    assert len(f.batch.closed) == 100


def test_diag_candle_revised_so_flags_e_pips_sem_preco_bruto():
    import json
    f = ForexPublicFeed(PAIRS[0], history_count=100)
    f.ingest_candles(history_frame(f), _dt(NOW))
    f.requests()
    agora = NOW
    r = _resp(f.config.symbol, agora, 2)
    ep = NOW - NOW % 60 - 60
    alvo = [c for c in r['candles'] if c['epoch'] == ep]
    assert alvo
    alvo[0]['close'] = 1.1 + 0.00123
    alvo[0]['high'] = 2.0 + 0.00123
    with pytest.raises(StreamStopped):
        f.ingest_candles(r, _dt(agora))
    assert f.stopped_reason == 'candle_revised'  # regra fatal intacta
    rev = f.last_stop_response['revisao']
    assert rev['epoch'] == ep and rev['campos'] == ['high', 'close']
    assert rev['dif_max_pips'] == 12.3
    texto = json.dumps(f.last_stop_response)
    assert '1.1' not in texto and '2.0' not in texto  # nenhum preco bruto
