"""v22x36b (decisão registrada): placar WIN/LOSS do dia + total (acerto %)
na faixa de stats do painel. Fonte real: settle_profit do ledger
(state='settled'); win = lucro > 0, loss = lucro < 0, neutro fora das
duas contagens (trades_dia segue contando todos). Aditivo ponta a
ponta: launcher publica, relay passa, heartbeat antigo = sem dado."""
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from scripts.launcher_demo_continuo import _le_candles_dia, _dia0_brasilia
from engine.application.forex_demo_relay import _valida_stats_dia, montar_status

SCHEMA = Path('engine/storage/schema.sql')
SCHEMA_INTENTS = Path('engine/storage/schema_intents.sql')

AGORA = 1_760_000_000  # fixo
# v22x36i (decisão registrada): o dia do placar vira 00:00 America/Sao_Paulo,
# nao 00:00 UTC; a fixture ancora 'hoje' na borda BRT real.
DIA0 = _dia0_brasilia(AGORA)


def _db(tmp_path):
    db = tmp_path / 'run.sqlite'
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA.read_text(encoding='utf-8'))
    conn.executescript(SCHEMA_INTENTS.read_text(encoding='utf-8'))
    return db, conn


def _intent(conn, chave, lucro, epoch):
    conn.execute(
        "INSERT INTO order_intents (idempotency_key, scope, decision_id,"
        " proposal_id, ask_price, created_ms, state, settle_profit,"
        " settle_epoch) VALUES (?,?,?,?,?,?,?,?,?)",
        (chave, 'op:demo', 1, 'p-' + chave, 1.0, epoch * 1000,
         'settled', None if lucro is None else str(lucro), epoch))


def _cfg(db):
    return SimpleNamespace(db_path=db, symbols=['frxEURUSD'])


def test_placar_do_dia_e_total_do_ledger(tmp_path):
    db, conn = _db(tmp_path)
    _intent(conn, 'w1', 0.90, DIA0 + 100)     # win hoje
    _intent(conn, 'l1', -1.00, DIA0 + 200)    # loss hoje
    _intent(conn, 'n1', 0.0, DIA0 + 300)      # neutro hoje (fora do placar)
    _intent(conn, 'w0', 0.50, DIA0 - 90000)   # win ontem (so no total)
    conn.commit()  # launcher le por conexao separada (ro)
    conn.close()
    _, stats = _le_candles_dia(_cfg(db), agora=lambda: AGORA)
    assert stats['wins_dia'] == 1 and stats['losses_dia'] == 1
    assert stats['wins_total'] == 2 and stats['losses_total'] == 1
    # campos antigos intactos: neutro segue em trades_dia/resultado
    assert stats['trades_dia'] == 3
    assert stats['resultado_dia'] == -0.1
    assert stats['limite_diario'] is None
    assert stats['parada_automatica'] is None


def test_placar_sem_trades_e_zeros_reais(tmp_path):
    db, conn = _db(tmp_path)
    conn.close()
    _, stats = _le_candles_dia(_cfg(db), agora=lambda: AGORA)
    # zero real (ledger existe e nao tem settled) NAO e 'sem dado'
    assert stats['wins_dia'] == 0 and stats['losses_dia'] == 0
    assert stats['wins_total'] == 0 and stats['losses_total'] == 0
    assert stats['trades_dia'] == 0 and stats['resultado_dia'] == 0.0


def test_lucro_invalido_nao_conta(tmp_path):
    db, conn = _db(tmp_path)
    _intent(conn, 'ok', 0.7, DIA0 + 10)
    _intent(conn, 'ruim', None, DIA0 + 20)          # NULL
    _intent(conn, 'ruim2', 'abc', DIA0 + 30)        # nao numerico
    conn.commit()
    conn.close()
    _, stats = _le_candles_dia(_cfg(db), agora=lambda: AGORA)
    assert stats['wins_dia'] == 1 and stats['losses_dia'] == 0
    assert stats['trades_dia'] == 1


def test_relay_passa_placar_aditivo():
    base = {'resultado_dia': 1.5, 'trades_dia': 2,
            'wins_dia': 2, 'losses_dia': 0,
            'wins_total': 5, 'losses_total': 3}
    out = _valida_stats_dia(base)
    assert out['wins_dia'] == 2 and out['losses_dia'] == 0
    assert out['wins_total'] == 5 and out['losses_total'] == 3


def test_relay_heartbeat_antigo_sem_placar():
    # state.json de launcher antigo: saida IDENTICA a de antes (pino
    # do test_v22x4_relay_supabase segue valendo)
    out = _valida_stats_dia({'resultado_dia': 0.72, 'trades_dia': 1})
    assert out == {'resultado_dia': 0.72, 'trades_dia': 1,
                   'limite_diario': None, 'parada_automatica': None}


def test_relay_placar_invalido_cai_fora():
    out = _valida_stats_dia({'resultado_dia': 0.0, 'trades_dia': 0,
                             'wins_dia': -1, 'losses_dia': 1.5,
                             'wins_total': True, 'losses_total': '3'})
    assert 'wins_dia' not in out and 'losses_dia' not in out
    assert 'wins_total' not in out and 'losses_total' not in out


def test_montar_status_expo_placar(tmp_path):
    payload = {'schema_version': 1, 'ts_epoch': AGORA, 'pid': 1,
               'status': 'operando', 'conta': 'DEMO',
               'stats_dia': {'resultado_dia': 0.9, 'trades_dia': 1,
                             'limite_diario': None,
                             'parada_automatica': None,
                             'wins_dia': 1, 'losses_dia': 0,
                             'wins_total': 4, 'losses_total': 2}}
    (tmp_path / 'state.json').write_text(json.dumps(payload),
                                         encoding='utf-8')
    st = montar_status(tmp_path, utc=lambda: AGORA + 5)
    sd = st['stats_dia']
    assert sd['wins_dia'] == 1 and sd['losses_dia'] == 0
    assert sd['wins_total'] == 4 and sd['losses_total'] == 2
