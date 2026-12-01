"""require_intent_schema (executor) x gatilhos guard do protocolo inflight (delta 53). A tolerancia e whitelist de
COMPATIBILIDADE (individual, nome+SQL exatos); NAO valida o protocolo BL/BS, que e papel de buy_latch.read_inflight."""
import sqlite3

import pytest

from engine.execution.buy_latch import (INFLIGHT_TRIGGERS, INTENT_GUARD_TRIGGERS, LatchUnreadable, install_latch,
                                        read_inflight)
from engine.execution.executor import install_intent_schema, require_intent_schema


def fresh():
    c = sqlite3.connect(":memory:")
    install_intent_schema(c)
    return c


def test_sem_gatilhos_e_com_os_tres_guard_exatos_passam():
    c = fresh(); require_intent_schema(c)
    install_latch(c, "db-abc"); require_intent_schema(c)


@pytest.mark.parametrize("keep", [0, 1, 2])
def test_whitelist_parcial_e_aceita_pelo_executor_mas_rejeitada_pelo_protocolo(keep):
    """Classificacao explicita: o executor aceita QUALQUER subconjunto exato; o protocolo BS exige os 5."""
    c = fresh(); install_latch(c, "db-abc")
    for n in list(INTENT_GUARD_TRIGGERS)[keep:]:
        c.execute(f"DROP TRIGGER {n}")
    require_intent_schema(c)                                  # compatibilidade
    with pytest.raises(LatchUnreadable):
        read_inflight(c)                                      # protocolo incompleto


@pytest.mark.parametrize("name", list(INTENT_GUARD_TRIGGERS))
def test_gatilho_guard_alterado_e_rejeitado(name):
    c = fresh(); install_latch(c, "db-abc")
    c.execute(f"DROP TRIGGER {name}")
    ddl = INTENT_GUARD_TRIGGERS[name].replace("'buy_port_inflight_sending'", "'outra_mensagem'")
    assert ddl != INTENT_GUARD_TRIGGERS[name]
    c.execute(ddl)
    with pytest.raises(RuntimeError):
        require_intent_schema(c)


def test_gatilho_com_nome_guard_e_corpo_diferente_ou_nome_desconhecido_e_rejeitado():
    c = fresh()
    c.execute("CREATE TRIGGER buy_port_guard_intent_del BEFORE DELETE ON order_intents BEGIN SELECT 1; END")
    with pytest.raises(RuntimeError):
        require_intent_schema(c)
    c = fresh()
    c.execute("CREATE TRIGGER outro_gatilho BEFORE DELETE ON order_intents BEGIN SELECT 1; END")
    with pytest.raises(RuntimeError):
        require_intent_schema(c)
    c = fresh(); install_latch(c, "db-abc")
    c.execute("CREATE TRIGGER extra_no_intent AFTER INSERT ON order_intents BEGIN SELECT 1; END")
    with pytest.raises(RuntimeError):
        require_intent_schema(c)


def test_gatilhos_do_inflight_nao_entram_na_whitelist_do_executor_e_ficam_em_outra_tabela():
    assert set(INFLIGHT_TRIGGERS) - set(INTENT_GUARD_TRIGGERS) == {
        "buy_port_guard_inflight_del", "buy_port_guard_inflight_ins", "buy_port_guard_inflight_upd"}
    c = fresh(); install_latch(c, "db-abc")
    require_intent_schema(c)                                  # tbl_name='order_intents' so ve os 3 guard
