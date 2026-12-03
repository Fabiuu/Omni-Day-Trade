"""Item 15 (ordem registrada 03/12): redutor de stake por streak de perdas.

- flag ODT_FLAG_STREAK_STAKE: default DESLIGADA (excecao explicita ao
  framework, aprovada 05:52:36), valor invalido = RECUSA o episodio;
- 3 perdas consecutivas = metade do stake ate a ULTIMA das janelas
  (1h E 5 edges da ativacao); NUNCA aumenta; piso US$0,35 com
  stake_piso_minimo no journal de->para; vitoria quebra o streak;
- erro de leitura = stake base inalterado (fail-closed).
"""
import sqlite3

import pytest

from engine.storage import streak_stake
from engine.storage.carimbo_flags import carimbo_flags
from engine.storage.flags_episodio import (
    FLAGS_DEFAULT_DESLIGADA, FlagsEpisodio)
from engine.storage.streak_stake import (
    FLAG_STREAK_STAKE, JANELA_EDGES, JANELA_S, PISO_USD, STREAK_GATILHO,
    aplica, le_flag_streak_stake)

AGORA = 1_800_000_000


def _conn(ops):
    """sqlite :memory: com decisions+orders; ops = lista (status,
    settle_s) da mais ANTIGA para a mais RECENTE (id crescente)."""
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE signals (id INTEGER PRIMARY KEY)')
    conn.execute('CREATE TABLE decisions (id INTEGER PRIMARY KEY,'
                 ' signal_id INTEGER, direction TEXT, payout REAL,'
                 ' duration_s INTEGER, approved INTEGER, stake REAL,'
                 ' reasons TEXT, conta TEXT)')
    conn.execute('CREATE TABLE orders (id INTEGER PRIMARY KEY,'
                 ' decision_id INTEGER, contract_id INTEGER,'
                 ' buy_price REAL, epoch_open INTEGER, duration_s INTEGER,'
                 ' status TEXT)')
    conn.execute("INSERT INTO signals VALUES (1)")
    for i, (status, settle) in enumerate(ops, start=1):
        conn.execute("INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?,?)",
                     (i, 1, 'CALL', 0.95, 60, 1, 1.0, '[]', 'DEMO'))
        conn.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?)",
                     (i, i, 1000 + i, 1.0, settle - 60, 60, status))
    return conn


def _log_reg():
    chamadas = []
    return chamadas, (lambda **kw: chamadas.append(kw))


def test_flag_default_desligada():
    assert le_flag_streak_stake(env={}) is False
    assert FLAG_STREAK_STAKE in FLAGS_DEFAULT_DESLIGADA


def test_flag_liga_e_desliga_explicita():
    assert le_flag_streak_stake(env={FLAG_STREAK_STAKE: '1'}) is True
    assert le_flag_streak_stake(env={FLAG_STREAK_STAKE: 'ON'}) is True
    assert le_flag_streak_stake(env={FLAG_STREAK_STAKE: '0'}) is False


def test_flag_invalida_recusa_episodio():
    with pytest.raises(ValueError, match='flag_invalida_'):
        le_flag_streak_stake(env={FLAG_STREAK_STAKE: 'talvez'})


def test_framework_respeita_a_excecao(tmp_path):
    flags = FlagsEpisodio(str(tmp_path)).flags_default()
    assert flags[FLAG_STREAK_STAKE] is False
    assert carimbo_flags({})[FLAG_STREAK_STAKE] is False
    assert carimbo_flags({FLAG_STREAK_STAKE: '1'})[FLAG_STREAK_STAKE] is True


def test_sem_streak_nao_reduz():
    conn = _conn([('lost', AGORA - 400), ('lost', AGORA - 300)])
    assert aplica(conn, '1', agora=AGORA) == '1'
    conn2 = _conn([('lost', AGORA - 400), ('lost', AGORA - 300),
                   ('won', AGORA - 200), ('lost', AGORA - 100)])
    assert aplica(conn2, '1', agora=AGORA) == '1'


def test_streak_3_dentro_da_janela_reduz_metade_com_journal():
    chamadas, log = _log_reg()
    conn = _conn([('lost', AGORA - 300), ('lost', AGORA - 200),
                  ('lost', AGORA - 100)])
    assert aplica(conn, '1', agora=AGORA, log=log, symbol='frxEURUSD') == '0.50'
    assert len(chamadas) == 1
    j = chamadas[0]
    assert j['gate_reason'] == 'streak_stake'
    assert j['stake_de'] == '1' and j['stake_para'] == '0.50'
    assert j['streak_perdas'] == STREAK_GATILHO
    assert j['stake_piso_minimo'] is False


def test_piso_minimo_035_marcado_no_journal():
    chamadas, log = _log_reg()
    conn = _conn([('lost', AGORA - 300), ('lost', AGORA - 200),
                  ('lost', AGORA - 100)])
    # metade de 0.50 = 0.25 < 0.35 = piso
    assert aplica(conn, '0.5', agora=AGORA, log=log) == '0.35'
    assert chamadas[0]['stake_piso_minimo'] is True
    assert chamadas[0]['stake_para'] == ('%.2f' % PISO_USD)


def test_nunca_aumenta():
    # base ja no piso: metade < piso = devolve o proprio base, sem journal
    chamadas, log = _log_reg()
    conn = _conn([('lost', AGORA - 300), ('lost', AGORA - 200),
                  ('lost', AGORA - 100)])
    assert aplica(conn, '0.35', agora=AGORA, log=log) == '0.35'
    assert chamadas == []


def test_janela_e_a_ultima_das_duas():
    ativ = AGORA - JANELA_S - 100  # 1h JA passou
    # so 1 edge desde a ativacao (streak 4): ainda reduz
    conn = _conn([('lost', ativ - 200), ('lost', ativ - 100),
                  ('lost', ativ), ('lost', AGORA - 50)])
    assert aplica(conn, '1', agora=AGORA) == '0.50'
    # 1h NAO passou mas 5+ edges ja: ainda reduz
    ativ2 = AGORA - 100
    ops = [('lost', ativ2 - 200), ('lost', ativ2 - 100), ('lost', ativ2)]
    ops += [('lost', ativ2 + i * 10) for i in range(1, JANELA_EDGES + 1)]
    conn2 = _conn(ops)
    assert aplica(conn2, '1', agora=AGORA) == '0.50'
    # as DUAS passaram: volta ao base
    ativ3 = AGORA - JANELA_S - 100
    ops3 = [('lost', ativ3 - 200), ('lost', ativ3 - 100), ('lost', ativ3)]
    ops3 += [('lost', ativ3 + i * 60) for i in range(1, JANELA_EDGES + 1)]
    conn3 = _conn(ops3)
    assert aplica(conn3, '1', agora=AGORA) == '1'


def test_vitoria_quebra_o_streak():
    conn = _conn([('lost', AGORA - 500), ('lost', AGORA - 400),
                  ('lost', AGORA - 300), ('lost', AGORA - 200),
                  ('won', AGORA - 100)])
    assert aplica(conn, '1', agora=AGORA) == '1'


def test_erro_de_leitura_mantem_o_base():
    conn = sqlite3.connect(':memory:')  # sem tabelas
    assert aplica(conn, '1', agora=AGORA) == '1'


def test_pin_flags_default_desligada_conjunto_exato():
    """Pin (ordem registrada 03/12): a excecao default-DESLIGADA e
    EXATAMENTE este conjunto - flag nova aqui so com revisao."""
    assert FLAGS_DEFAULT_DESLIGADA == {FLAG_STREAK_STAKE}
