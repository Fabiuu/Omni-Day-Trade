import math
import pytest
import sqlite3
import tempfile
from pathlib import Path
from engine.models import Candidate, Decision, Direction, SignalSet
from engine.risk.manager import (
    DayState,
    RiskLimits,
    RiskManager,
    discipline_reminder,
    simulate_worst_streak,
)
from engine.execution.executor import install_intent_schema
from engine.storage.db import connect
from engine.ops.cut_epoch import KEY as CUT_KEY


def decision(stake: float) -> Decision:
    candidate = Candidate(SignalSet("R_100", 1), Direction.CALL, 0.9, 120)
    return Decision(candidate, stake=stake)


def _setup_fixture_db():
    """Cria banco temporário com schema F16 e cut_epoch_signal_id."""
    tmp = tempfile.TemporaryDirectory()
    db_path = Path(tmp.name) / "test.sqlite"
    conn = connect(str(db_path))
    conn.execute("INSERT INTO engine_state(key,value) VALUES('isolated_fixture_db','true')")
    conn.commit()  # commit antes de install_intent_schema
    install_intent_schema(conn)
    # REPRO 3: escrever cut_epoch_signal_id real no engine_state
    conn.execute("INSERT OR REPLACE INTO engine_state(key,value) VALUES(?,?)", (CUT_KEY, "1794182400"))
    conn.commit()
    return tmp, conn


def test_each_risk_limit_returns_its_reason():
    manager = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True)
    cases = [
        (DayState(100, daily_loss=5), decision(0.5), "perda máxima do dia atingida"),
        (DayState(100, consecutive_losses=5), decision(0.5), "sequência de perdas no limite"),
        (DayState(100, trades_today=30), decision(0.5), "máximo de operações do dia"),
        (DayState(100), decision(1.01), "valor da entrada acima do limite"),
        (DayState(100), decision(0), "valor inválido"),
    ]
    for day, item, reason in cases:
        approved, reasons = manager.check(item, day)
        assert not approved
        assert reason in reasons


def test_valid_decision_is_approved_and_stake_is_sized():
    # REPRO 4: size_stake requer min_stake_verified obrigatório
    manager = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True)
    assert manager.check(decision(1), DayState(bankroll=100)) == (True, [])
    # Sem min_stake_verified => fail-closed
    import pytest
    with pytest.raises(RuntimeError, match="min_stake_verified obrigatório"):
        manager.size_stake(100)
    # Com min_stake_verified válido
    assert manager.size_stake(100, min_stake_verified=1.0) == 1.0
    assert manager.size_stake(10, min_stake_verified=0.35) == 0.35


def test_worst_streak_is_deterministic_and_reasonable():
    assert 5 <= simulate_worst_streak(0.56, 300) <= 12
    assert simulate_worst_streak(0.56, 300) == simulate_worst_streak(0.56, 300)


def test_discipline_reminder_only_for_loosened_limits_after_losses():
    old = RiskLimits()
    loosened = RiskLimits(max_stake_pct=0.02)
    assert discipline_reminder(old, loosened, DayState(consecutive_losses=1))
    assert discipline_reminder(old, loosened, DayState(consecutive_losses=0)) is None
    assert discipline_reminder(old, old, DayState(consecutive_losses=1)) is None


def test_risk_limits_validation_rejects_none_and_fractional_integers():
    """REPRO 3: max_stake_pct=None rejeitado NA VALIDAÇÃO; limites inteiros rejeitam fracionários.
    REPRO 3 (expandido): rejeitar bool em TODOS os campos numéricos."""
    import pytest
    # max_stake_pct None
    with pytest.raises(ValueError, match="max_stake_pct não pode ser None"):
        RiskLimits(max_stake_pct=None)
    # max_consecutive_losses fracionário
    with pytest.raises(ValueError, match="max_consecutive_losses deve ser int positivo"):
        RiskLimits(max_consecutive_losses=5.5)
    # max_trades_per_day fracionário
    with pytest.raises(ValueError, match="max_trades_per_day deve ser int positivo"):
        RiskLimits(max_trades_per_day=30.5)
    # news_blackout_min fracionário
    with pytest.raises(ValueError, match="news_blackout_min deve be int não-negativo"):
        RiskLimits(news_blackout_min=15.5)
    # REPRO 3: bool em todos os campos
    with pytest.raises(ValueError, match="max_stake_pct não pode ser bool"):
        RiskLimits(max_stake_pct=True)
    with pytest.raises(ValueError, match="max_daily_loss_pct não pode ser bool"):
        RiskLimits(max_daily_loss_pct=True)
    with pytest.raises(ValueError, match="max_consecutive_losses não pode ser bool"):
        RiskLimits(max_consecutive_losses=True)
    with pytest.raises(ValueError, match="max_trades_per_day não pode ser bool"):
        RiskLimits(max_trades_per_day=True)
    with pytest.raises(ValueError, match="news_blackout_min não pode ser bool"):
        RiskLimits(news_blackout_min=True)
    # Valores válidos passam
    RiskLimits(max_stake_pct=0.01, max_daily_loss_pct=0.05, max_consecutive_losses=5, max_trades_per_day=30, news_blackout_min=15)


def test_daystate_validation_rejects_bool_and_nan_inf():
    """REPRO 3: DayState rejeita bool e NaN/Inf em campos float; bool e negativos em int."""
    import pytest
    # bool em float
    with pytest.raises(ValueError, match="DayState.bankroll não pode ser bool"):
        DayState(bankroll=True)
    with pytest.raises(ValueError, match="DayState.daily_loss não pode ser bool"):
        DayState(daily_loss=True)
    # bool em int
    with pytest.raises(ValueError, match="DayState.consecutive_losses não pode ser bool"):
        DayState(consecutive_losses=True)
    with pytest.raises(ValueError, match="DayState.trades_today não pode ser bool"):
        DayState(trades_today=True)
    # NaN/Inf em float
    with pytest.raises(ValueError, match="DayState.bankroll deve ser float finito"):
        DayState(bankroll=float('nan'))
    with pytest.raises(ValueError, match="DayState.bankroll deve ser float finito"):
        DayState(bankroll=float('inf'))
    with pytest.raises(ValueError, match="DayState.bankroll deve ser float finito"):
        DayState(bankroll=float('-inf'))
    with pytest.raises(ValueError, match="DayState.daily_loss deve ser float finito"):
        DayState(daily_loss=float('nan'))
    # ints negativos
    with pytest.raises(ValueError, match="DayState.consecutive_losses deve ser int não-negativo"):
        DayState(consecutive_losses=-1)
    with pytest.raises(ValueError, match="DayState.trades_today deve ser int não-negativo"):
        DayState(trades_today=-1)
    # Valores válidos passam
    DayState(bankroll=100.0, daily_loss=0.0, consecutive_losses=0, trades_today=0)


def test_check_rejects_nan_inf_in_stake_and_day_floats():
    """REPRO 1: check() rejeita NaN/Inf em decision.stake, day.bankroll, day.daily_loss."""
    import pytest
    manager = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True)
    # NaN em stake
    with pytest.raises(ValueError, match="decision.stake deve ser float finito"):
        manager.check(decision(float('nan')), DayState(bankroll=100))
    # Inf em stake
    with pytest.raises(ValueError, match="decision.stake deve ser float finito"):
        manager.check(decision(float('inf')), DayState(bankroll=100))
    with pytest.raises(ValueError, match="decision.stake deve ser float finito"):
        manager.check(decision(float('-inf')), DayState(bankroll=100))
    # NaN em bankroll (validado no DayState.__post_init__)
    with pytest.raises(ValueError, match="DayState.bankroll deve ser float finito"):
        manager.check(decision(1), DayState(bankroll=float('nan')))
    # Inf em bankroll (validado no DayState.__post_init__)
    with pytest.raises(ValueError, match="DayState.bankroll deve ser float finito"):
        manager.check(decision(1), DayState(bankroll=float('inf')))
    # NaN em daily_loss (validado no DayState.__post_init__)
    with pytest.raises(ValueError, match="DayState.daily_loss deve ser float finito"):
        manager.check(decision(1), DayState(bankroll=100, daily_loss=float('nan')))


def test_size_stake_rejects_nan_inf_bool_in_min_stake_and_bankroll():
    """REPRO 2: size_stake() rejeita NaN/Inf/bool em min_stake_verified e bankroll."""
    import pytest
    manager = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True)
    # NaN em min_stake_verified
    with pytest.raises(ValueError, match="min_stake_verified deve ser float finito"):
        manager.size_stake(100, min_stake_verified=float('nan'))
    # Inf em min_stake_verified
    with pytest.raises(ValueError, match="min_stake_verified deve ser float finito"):
        manager.size_stake(100, min_stake_verified=float('inf'))
    # bool em min_stake_verified (bool é subclass de int!)
    with pytest.raises(ValueError, match="min_stake_verified não pode ser bool"):
        manager.size_stake(100, min_stake_verified=True)
    with pytest.raises(ValueError, match="min_stake_verified não pode ser bool"):
        manager.size_stake(100, min_stake_verified=False)
    # NaN em bankroll
    with pytest.raises(ValueError, match="bankroll deve ser float finito"):
        manager.size_stake(float('nan'), min_stake_verified=1.0)
    # Inf em bankroll
    with pytest.raises(ValueError, match="bankroll deve ser float finito"):
        manager.size_stake(float('inf'), min_stake_verified=1.0)
    # bankroll <= 0
    with pytest.raises(ValueError, match="bankroll deve ser positivo"):
        manager.size_stake(0, min_stake_verified=1.0)
    with pytest.raises(ValueError, match="bankroll deve ser positivo"):
        manager.size_stake(-100, min_stake_verified=1.0)
    # min_stake_verified <= 0
    with pytest.raises(ValueError, match="min_stake_verified deve ser positivo"):
        manager.size_stake(100, min_stake_verified=0)
    with pytest.raises(ValueError, match="min_stake_verified deve ser positivo"):
        manager.size_stake(100, min_stake_verified=-1)


def test_active_intent_blocks_new_buy():
    """REPRO 2: intenção ativa (state fora de settled/resolved_no_buy) bloqueia nova compra."""
    tmp, conn = _setup_fixture_db()
    try:
        # Inserir intenção ativa no escopo
        scope = "demo:testscope123"
        conn.execute(
            "INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state) "
            "VALUES (?, ?, 1, 'p1', 1.0, 0, 'intent')",
            (f"{scope}:decision:1", scope)
        )
        conn.commit()

        manager = RiskManager(RiskLimits(), intent_conn=conn, scope=scope)
        approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
        assert not approved
        assert "intenção ativa no escopo: compra bloqueada" in reasons
    finally:
        conn.close()
        tmp.cleanup()


def test_unknown_state_blocks_fail_closed():
    """REPRO 2: state 'unknown' (válido no CHECK mas ATIVO) bloqueia; state inválido fora do CHECK = fail-closed."""
    tmp, conn = _setup_fixture_db()
    try:
        scope = "demo:testscope456"
        # 'unknown' é state válido no CHECK mas NÃO é terminal => ATIVO => bloqueia
        conn.execute(
            "INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state) "
            "VALUES (?, ?, 1, 'p1', 1.0, 0, 'unknown')",
            (f"{scope}:decision:1", scope)
        )
        conn.commit()

        manager = RiskManager(RiskLimits(), intent_conn=conn, scope=scope)
        approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
        assert not approved
        assert "intenção ativa no escopo: compra bloqueada" in reasons
    finally:
        conn.close()
        tmp.cleanup()


def test_invalid_state_raises_fail_closed():
    """REPRO 6: state fora do CHECK (ex.: 'weird') => fail-closed (ValueError).
    Testa a validação de leitura no RiskManager usando PRAGMA ignore_check_constraints=ON + UPDATE."""
    tmp, conn = _setup_fixture_db()
    try:
        scope = "demo:testscope789"
        # Inserir state válido primeiro
        conn.execute(
            "INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state) "
            "VALUES (?, ?, 1, 'p1', 1.0, 0, 'intent')",
            (f"{scope}:decision:1", scope)
        )
        conn.commit()
        # Bypass CHECK constraint via PRAGMA e UPDATE direto para state inválido
        conn.execute("PRAGMA ignore_check_constraints=ON")
        conn.execute("UPDATE order_intents SET state='weird' WHERE scope=?", (scope,))
        conn.commit()
        conn.execute("PRAGMA ignore_check_constraints=OFF")

        manager = RiskManager(RiskLimits(), intent_conn=conn, scope=scope)
        import pytest
        with pytest.raises(ValueError, match="state inválido na order_intents: weird"):
            manager.check(decision(1.0), DayState(bankroll=100))
    finally:
        conn.close()
        tmp.cleanup()


def test_settled_and_resolved_no_buy_are_terminal_not_blocking():
    """States terminais NÃO bloqueiam nova compra."""
    tmp, conn = _setup_fixture_db()
    try:
        scope = "demo:testscope999"
        # Inserir duas intenções terminais
        for st in ("settled", "resolved_no_buy"):
            conn.execute(
                "INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state) "
                "VALUES (?, ?, 1, 'p1', 1.0, 0, ?)",
                (f"{scope}:decision:{st}", scope, st)
            )
        conn.commit()

        manager = RiskManager(RiskLimits(), intent_conn=conn, scope=scope)
        approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
        assert approved
        assert "intenção ativa no escopo" not in reasons
    finally:
        conn.close()
        tmp.cleanup()


def test_scope_none_with_intent_conn_raises_error():
    """REPRO 4: RiskManager com intent_conn mas scope=None deve levantar erro (não operável).
    Conexão SEM escopo não pode fingir zero intent."""
    tmp, conn = _setup_fixture_db()
    try:
        # Inserir intenção ativa no banco (sem escopo específico, mas a conexão existe)
        conn.execute(
            "INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state) "
            "VALUES (?, 'demo:anotherscope', 1, 'p1', 1.0, 0, 'intent')",
            ("demo:anotherscope:decision:1",)
        )
        conn.commit()

        import pytest
        with pytest.raises(ValueError, match="scope obrigatório e não-vazio quando intent_conn fornecido"):
            RiskManager(RiskLimits(), intent_conn=conn, scope=None)
    finally:
        conn.close()
        tmp.cleanup()


def test_no_intent_conn_returns_zero_active():
    """Sem intent_conn = retorna 0 intenções ativas (fixture explícita rotulada via flag)."""
    manager = RiskManager(RiskLimits(), intent_conn=None, scope="demo:test", allow_fixture_no_intent_conn=True)
    approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
    assert approved
    assert "intenção ativa no escopo" not in reasons


def test_schema_validation_fail_closed_on_missing():
    """REPRO 1: RiskManager falha na init se schema F16 ausente/incompatível."""
    tmp = tempfile.TemporaryDirectory()
    db_path = Path(tmp.name) / "test.sqlite"
    conn = connect(str(db_path))
    conn.execute("INSERT INTO engine_state(key,value) VALUES('isolated_fixture_db','true')")
    conn.commit()
    # NÃO chamar install_intent_schema - schema ausente
    conn.commit()

    try:
        import pytest
        with pytest.raises(RuntimeError, match="schema de order_intents ausente ou incompatível"):
            RiskManager(RiskLimits(), intent_conn=conn)
    finally:
        conn.close()
        tmp.cleanup()


# ============= REPRO 1: DayState mutável bypassa validação =============

def test_check_revalidates_daystate_fields_at_use_mutation_after_construction():
    """REPRO 1: check() revalida TODOS os campos do DayState no momento do uso.
    Mutação pós-construção (ex.: d.consecutive_losses = float('nan')) deve ser bloqueada."""
    import pytest
    manager = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True)

    # Criar DayState válido
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)

    # Mutar consecutive_losses para NaN - deve ser bloqueado no check()
    d.consecutive_losses = float('nan')
    with pytest.raises(ValueError, match="day.consecutive_losses deve ser int não-negativo"):
        manager.check(decision(1.0), d)

    # Mutar trades_today para NaN
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.trades_today = float('nan')
    with pytest.raises(ValueError, match="day.trades_today deve ser int não-negativo"):
        manager.check(decision(1.0), d)

    # Mutar bankroll para NaN
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.bankroll = float('nan')
    with pytest.raises(ValueError, match="day.bankroll deve ser float finito"):
        manager.check(decision(1.0), d)

    # Mutar daily_loss para NaN
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.daily_loss = float('nan')
    with pytest.raises(ValueError, match="day.daily_loss deve ser float finito"):
        manager.check(decision(1.0), d)

    # Mutar bankroll para Inf
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.bankroll = float('inf')
    with pytest.raises(ValueError, match="day.bankroll deve ser float finito"):
        manager.check(decision(1.0), d)

    # Mutar bankroll para -Inf
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.bankroll = float('-inf')
    with pytest.raises(ValueError, match="day.bankroll deve ser float finito"):
        manager.check(decision(1.0), d)

    # Mutar daily_loss para Inf
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.daily_loss = float('inf')
    with pytest.raises(ValueError, match="day.daily_loss deve ser float finito"):
        manager.check(decision(1.0), d)

    # Mutar consecutive_losses para bool
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.consecutive_losses = True
    with pytest.raises(ValueError, match="day.consecutive_losses deve ser int não-negativo"):
        manager.check(decision(1.0), d)

    # Mutar trades_today para bool
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.trades_today = False
    with pytest.raises(ValueError, match="day.trades_today deve ser int não-negativo"):
        manager.check(decision(1.0), d)

    # Mutar bankroll para bool
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.bankroll = True
    with pytest.raises(ValueError, match="day.bankroll não pode ser bool"):
        manager.check(decision(1.0), d)

    # Mutar daily_loss para bool
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.daily_loss = True
    with pytest.raises(ValueError, match="day.daily_loss não pode ser bool"):
        manager.check(decision(1.0), d)

    # Mutar consecutive_losses para fracionário
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.consecutive_losses = 5.5
    with pytest.raises(ValueError, match="day.consecutive_losses deve ser int não-negativo"):
        manager.check(decision(1.0), d)

    # Mutar trades_today para fracionário
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.trades_today = 30.5
    with pytest.raises(ValueError, match="day.trades_today deve ser int não-negativo"):
        manager.check(decision(1.0), d)

    # Mutar bankroll para <= 0
    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.bankroll = 0
    with pytest.raises(ValueError, match="day.bankroll deve ser positivo"):
        manager.check(decision(1.0), d)

    d = DayState(bankroll=100.0, consecutive_losses=5, trades_today=30)
    d.bankroll = -100
    with pytest.raises(ValueError, match="day.bankroll deve ser positivo"):
        manager.check(decision(1.0), d)


def test_check_rejects_negative_daily_loss_semantics_accumulated_loss_not_pnl():
    """REPRO 1: daily_loss = PERDA ACUMULADA DO DIA (não-negativa). Não é PnL.
    Rejeitar daily_loss < 0 no momento do uso."""
    import pytest
    manager = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True)

    # daily_loss negativo = erro (é perda acumulada, não PnL)
    with pytest.raises(ValueError, match="day.daily_loss não pode ser negativo"):
        manager.check(decision(1.0), DayState(bankroll=100, daily_loss=-100))

    with pytest.raises(ValueError, match="day.daily_loss não pode ser negativo"):
        manager.check(decision(1.0), DayState(bankroll=100, daily_loss=-0.01))

    # daily_loss = 0 OK (sem perdas)
    approved, _ = manager.check(decision(1.0), DayState(bankroll=100, daily_loss=0))
    assert approved

    # daily_loss positivo OK (perdas acumuladas)
    approved, _ = manager.check(decision(1.0), DayState(bankroll=100, daily_loss=1.0))
    assert approved


def test_size_stake_revalidates_bankroll_at_use():
    """REPRO 1: size_stake() também revalida bankroll no momento do uso."""
    import pytest
    manager = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True)

    # bankroll NaN
    with pytest.raises(ValueError, match="bankroll deve ser float finito"):
        manager.size_stake(float('nan'), min_stake_verified=1.0)

    # bankroll Inf
    with pytest.raises(ValueError, match="bankroll deve ser float finito"):
        manager.size_stake(float('inf'), min_stake_verified=1.0)

    # bankroll <= 0
    with pytest.raises(ValueError, match="bankroll deve ser positivo"):
        manager.size_stake(0, min_stake_verified=1.0)
    with pytest.raises(ValueError, match="bankroll deve ser positivo"):
        manager.size_stake(-100, min_stake_verified=1.0)


# ============= REPRO 2: Escopo vazio bypassa guard de intent =============

def test_scope_empty_string_with_intent_conn_raises_error():
    """REPRO 2: scope='' (string vazia) com intent_conn => erro fail-closed."""
    import pytest
    tmp, conn = _setup_fixture_db()
    try:
        with pytest.raises(ValueError, match="scope obrigatório e não-vazio"):
            RiskManager(RiskLimits(), intent_conn=conn, scope="")
    finally:
        conn.close()
        tmp.cleanup()


def test_scope_whitespace_only_with_intent_conn_raises_error():
    """REPRO 2: scope='   ' (apenas whitespace) com intent_conn => erro fail-closed."""
    import pytest
    tmp, conn = _setup_fixture_db()
    try:
        with pytest.raises(ValueError, match="scope obrigatório e não-vazio"):
            RiskManager(RiskLimits(), intent_conn=conn, scope="   ")
    finally:
        conn.close()
        tmp.cleanup()


def test_scope_invalid_type_with_intent_conn_raises_error():
    """REPRO 2: scope=123 (tipo inválido) com intent_conn => erro fail-closed."""
    import pytest
    tmp, conn = _setup_fixture_db()
    try:
        with pytest.raises(ValueError, match="scope obrigatório e não-vazio"):
            RiskManager(RiskLimits(), intent_conn=conn, scope=123)  # type: ignore
    finally:
        conn.close()
        tmp.cleanup()


def test_intent_conn_none_without_fixture_flag_raises_error():
    """REPRO 2: intent_conn=None SEM flag allow_fixture_no_intent_conn => erro fail-closed.
    Sem conexão, o guard de intent está NÃO CONECTADO - sem claim de proteção global."""
    import pytest
    with pytest.raises(RuntimeError, match="intent_conn ausente e allow_fixture_no_intent_conn=False"):
        RiskManager(RiskLimits(), intent_conn=None, scope="demo:test")


def test_intent_conn_none_with_fixture_flag_operates_and_labeled():
    """REPRO 2: intent_conn=None COM flag allow_fixture_no_intent_conn=True => opera rotulado como fixture."""
    manager = RiskManager(RiskLimits(), intent_conn=None, scope="demo:test", allow_fixture_no_intent_conn=True)
    approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
    assert approved
    assert "intenção ativa no escopo" not in reasons
    assert manager.allow_fixture_no_intent_conn is True
    assert manager.intent_conn is None


def test_intent_active_in_db_with_empty_scope_raises_error():
    """REPRO 2: intent ativa no DB + scope='' => erro (validado na init)."""
    import pytest
    tmp, conn = _setup_fixture_db()
    try:
        conn.execute(
            "INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state) "
            "VALUES (?, 'demo:testscope', 1, 'p1', 1.0, 0, 'intent')",
            ("demo:testscope:decision:1",)
        )
        conn.commit()

        with pytest.raises(ValueError, match="scope obrigatório e não-vazio"):
            RiskManager(RiskLimits(), intent_conn=conn, scope="")
    finally:
        conn.close()
        tmp.cleanup()

# ============= FLAG allow_fixture_no_intent_conn: parametrized public tests =============
# Para testar validação de tipo da flag, usar F16 conn + scope válido
# (sem conn, falha antes no "intent_conn ausente" para valores falsy 0/None)

@pytest.mark.parametrize("flag_value,expected_match", [
    (1, "allow_fixture_no_intent_conn deve ser bool"),
    ("true", "allow_fixture_no_intent_conn deve ser bool"),
    (object(), "allow_fixture_no_intent_conn deve ser bool"),  # truthy object
], ids=["int_1", "str_true", "truthy_object"])
def test_allow_fixture_flag_rejects_non_exact_bool_with_valid_conn(flag_value, expected_match):
    """Flag fixture DEVE ser EXATAMENTE bool (type(flag) is bool).
    Rejeitar 1, 'true', objetos truthy. Usa F16 conn + scope válido para isolar validação de tipo."""
    import pytest
    tmp, conn = _setup_fixture_db()
    try:
        with pytest.raises(ValueError, match=expected_match):
            RiskManager(RiskLimits(), intent_conn=conn, scope="demo:test", allow_fixture_no_intent_conn=flag_value)
    finally:
        conn.close()
        tmp.cleanup()


@pytest.mark.parametrize("flag_value,expected_match", [
    (0, "intent_conn ausente e allow_fixture_no_intent_conn=False"),
    (None, "intent_conn ausente e allow_fixture_no_intent_conn=False"),
], ids=["int_0", "None"])
def test_allow_fixture_flag_zero_none_triggers_missing_conn_error(flag_value, expected_match):
    """Flag 0/None (falsy) sem intent_conn => erro de conexão ausente (fail-closed).
    Validação de tipo da flag só ocorre COM intent_conn presente."""
    import pytest
    with pytest.raises(RuntimeError, match=expected_match):
        RiskManager(RiskLimits(), intent_conn=None, scope="demo:test", allow_fixture_no_intent_conn=flag_value)


@pytest.mark.parametrize("flag_value", [True], ids=["True_exact"])
def test_allow_fixture_flag_true_fixture_positive(flag_value):
    """Flag True EXATA => modo fixture permitido (opera rotulado como fixture)."""
    manager = RiskManager(RiskLimits(), intent_conn=None, scope="demo:test", allow_fixture_no_intent_conn=flag_value)
    approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
    assert approved
    assert "intenção ativa no escopo" not in reasons
    assert manager.allow_fixture_no_intent_conn is True
    assert manager.intent_conn is None


# ============= SCOPE com conexão F16 real: parametrized public tests =============

@pytest.mark.parametrize("scope_value,expected_match", [
    (" demo:x", "scope não pode ter whitespace nas pontas"),
    ("demo:x ", "scope não pode ter whitespace nas pontas"),
    ("demo:x\n", "scope não pode ter whitespace nas pontas"),  # \n é trailing whitespace -> pega antes de controle
    ("demo:\tx", "scope não pode conter caracteres de controle"),
    ("demo:\x00x", "scope não pode conter caracteres de controle"),
    (123, "scope obrigatório e não-vazio quando intent_conn fornecido"),
    (None, "scope obrigatório e não-vazio quando intent_conn fornecido"),
    ("", "scope obrigatório e não-vazio quando intent_conn fornecido"),
    (" ", "scope obrigatório e não-vazio quando intent_conn fornecido"),  # apenas whitespace = vazio após strip
], ids=["leading_space", "trailing_space", "newline", "tab", "null_byte", "int_type", "None", "empty_str", "whitespace_only"])
def test_scope_with_real_f16_conn_rejects_invalid(scope_value, expected_match):
    """Scope canônico com conexão F16 real rejeita:
    - whitespace nas pontas (leading/trailing) sem strip silencioso
    - caracteres de controle (\t, \x00, etc.) - \n pega no whitespace check primeiro
    - tipo errado (int, None) -> pega na primeira validação
    - vazio ou apenas whitespace -> pega na primeira validação"""
    tmp, conn = _setup_fixture_db()
    try:
        with pytest.raises(ValueError, match=expected_match):
            RiskManager(RiskLimits(), intent_conn=conn, scope=scope_value)
    finally:
        conn.close()
        tmp.cleanup()


def test_scope_demo_x_positive_not_claiming_auth():
    """Scope 'demo:x' válido positivo - NÃO alega autenticação, apenas formato canônico.
    Binding conectado continua necessário separadamente."""
    tmp, conn = _setup_fixture_db()
    try:
        # Scope válido passa na validação de formato
        manager = RiskManager(RiskLimits(), intent_conn=conn, scope="demo:x")
        # Verificar que NÃO autenticou conta/sessão - apenas validou formato
        assert manager.scope == "demo:x"
        assert manager.intent_conn is conn
        # Operação permitida (sem intent ativa no escopo)
        approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
        assert approved
        assert "intenção ativa no escopo" not in reasons
    finally:
        conn.close()
        tmp.cleanup()


# ============= BINDING PROTECTION: activeintent regression tests =============
# 5 public real SQLite F16 tests: scope empty, other wellformed scope,
# intent_conn None, other connection, flag False->True
# Each must reject by original-binding protection or preserve original veto
# Positive: connected unmutated activeintent veto, explicit fixture approve
# Canary: temporarily disable _validate_binding_unchanged to prove negatives fail without protection

def _make_manager_with_active_intent(scope: str = "demo:bindtest") -> tuple:
    """Helper: cria manager com intent_conn F16 real e intenção ATIVA no escopo."""
    tmp, conn = _setup_fixture_db()
    conn.execute(
        "INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state) "
        "VALUES (?, ?, 1, 'p1', 1.0, 0, 'intent')",
        (f"{scope}:decision:1", scope)
    )
    conn.commit()
    manager = RiskManager(RiskLimits(), intent_conn=conn, scope=scope)
    return tmp, conn, manager


def _mutate_manager_binding(manager: RiskManager, **mutations) -> None:
    """Mutar binding do manager diretamente (simula ataque/pós-construção).
    Usado APENAS em testes para verificar proteção _validate_binding_unchanged."""
    for attr, value in mutations.items():
        setattr(manager, attr, value)


def test_activeintent_binding_scope_empty_rejected():
    """Binding protection: mutar scope para '' (vazio) deve ser rejeitado por _validate_binding_unchanged.
    Sem proteção, scope mutado faria query no DB com scope='' (sem intent ativa) => aprova.
    O veto original NÃO é preservado pois a query usa o scope mutado."""
    tmp, conn, manager = _make_manager_with_active_intent()
    try:
        # Canary: sem proteção, mutação de scope faz query no scope errado => aprova
        original_validate = manager._validate_binding_unchanged
        manager._validate_binding_unchanged = lambda: None
        try:
            _mutate_manager_binding(manager, scope="")
            approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
            assert approved  # SEM proteção, passa (query scope='' retorna 0)
            assert "intenção ativa no escopo" not in reasons
        finally:
            manager._validate_binding_unchanged = original_validate

        # COM proteção: mutação deve falhar no check()
        _mutate_manager_binding(manager, scope="")
        import pytest
        with pytest.raises(RuntimeError, match="binding mutado: scope alterado após construção"):
            manager.check(decision(1.0), DayState(bankroll=100))
    finally:
        conn.close()
        tmp.cleanup()


def test_activeintent_binding_other_wellformed_scope_rejected():
    """Binding protection: mutar scope para outro well-formed ('demo:other') deve ser rejeitado.
    Sem proteção, query no scope errado => aprova. Veto original NÃO preservado."""
    tmp, conn, manager = _make_manager_with_active_intent()
    try:
        # Canary: sem proteção
        original_validate = manager._validate_binding_unchanged
        manager._validate_binding_unchanged = lambda: None
        try:
            _mutate_manager_binding(manager, scope="demo:other")
            approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
            assert approved  # SEM proteção, passa (query scope='demo:other' retorna 0)
            assert "intenção ativa no escopo" not in reasons
        finally:
            manager._validate_binding_unchanged = original_validate

        # COM proteção: mutação deve falhar
        _mutate_manager_binding(manager, scope="demo:other")
        import pytest
        with pytest.raises(RuntimeError, match="binding mutado: scope alterado após construção"):
            manager.check(decision(1.0), DayState(bankroll=100))
    finally:
        conn.close()
        tmp.cleanup()


def test_activeintent_binding_intent_conn_none_rejected():
    """Binding protection: mutar intent_conn para None deve ser rejeitado.
    Sem proteção, _get_active_intent_count retorna 0 cedo (intent_conn is None) => aprova."""
    tmp, conn, manager = _make_manager_with_active_intent()
    try:
        # Canary: sem proteção
        original_validate = manager._validate_binding_unchanged
        manager._validate_binding_unchanged = lambda: None
        try:
            _mutate_manager_binding(manager, intent_conn=None)
            approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
            assert approved  # SEM proteção, passa (retorna 0 cedo)
            assert "intenção ativa no escopo" not in reasons
        finally:
            manager._validate_binding_unchanged = original_validate

        # COM proteção: mutação deve falhar
        _mutate_manager_binding(manager, intent_conn=None)
        import pytest
        with pytest.raises(RuntimeError, match="binding mutado: intent_conn alterado após construção"):
            manager.check(decision(1.0), DayState(bankroll=100))
    finally:
        conn.close()
        tmp.cleanup()


def test_activeintent_binding_other_connection_rejected():
    """Binding protection: mutar intent_conn para OUTRA conexão F16 real deve ser rejeitado.
    Sem proteção, query na outra conexão (sem intent ativa no scope) => aprova."""
    tmp, conn, manager = _make_manager_with_active_intent()
    try:
        # Criar segunda conexão F16 real
        tmp2, conn2 = _setup_fixture_db()
        try:
            # Canary: sem proteção
            original_validate = manager._validate_binding_unchanged
            manager._validate_binding_unchanged = lambda: None
            try:
                _mutate_manager_binding(manager, intent_conn=conn2)
                approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
                assert approved  # SEM proteção, passa (outra conexão sem intent ativa)
                assert "intenção ativa no escopo" not in reasons
            finally:
                manager._validate_binding_unchanged = original_validate

            # COM proteção: mutação deve falhar
            _mutate_manager_binding(manager, intent_conn=conn2)
            import pytest
            with pytest.raises(RuntimeError, match="binding mutado: intent_conn alterado após construção"):
                manager.check(decision(1.0), DayState(bankroll=100))
        finally:
            conn2.close()
            tmp2.cleanup()
    finally:
        conn.close()
        tmp.cleanup()


def test_activeintent_binding_flag_false_to_true_rejected():
    """Binding protection: mutar allow_fixture_no_intent_conn False->True deve ser rejeitado.
    NOTA: flag NÃO afeta _get_active_intent_count quando intent_conn não é None.
    Sem proteção, veto original É preservado (flag não muda comportamento).
    Mas binding protection AINDA deve detectar a mutação da flag."""
    tmp, conn, manager = _make_manager_with_active_intent()
    try:
        # Canary: sem proteção, veto original É preservado (flag não afeta query com conn)
        original_validate = manager._validate_binding_unchanged
        manager._validate_binding_unchanged = lambda: None
        try:
            _mutate_manager_binding(manager, allow_fixture_no_intent_conn=True)
            approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
            assert not approved  # Veto preservado (flag não muda _get_active_intent_count com conn)
            assert "intenção ativa no escopo: compra bloqueada" in reasons
        finally:
            manager._validate_binding_unchanged = original_validate

        # COM proteção: mutação da flag deve falhar (binding protection detecta)
        _mutate_manager_binding(manager, allow_fixture_no_intent_conn=True)
        import pytest
        with pytest.raises(RuntimeError, match="binding mutado: allow_fixture_no_intent_conn alterado após construção"):
            manager.check(decision(1.0), DayState(bankroll=100))
    finally:
        conn.close()
        tmp.cleanup()


def test_activeintent_connected_unmutated_veto_preserved():
    """Positive: manager conectado, binding NÃO mutado, intent ATIVA => veto preservado."""
    tmp, conn, manager = _make_manager_with_active_intent()
    try:
        # Binding intacto, intent ativa no escopo
        approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
        assert not approved
        assert "intenção ativa no escopo: compra bloqueada" in reasons
    finally:
        conn.close()
        tmp.cleanup()


def test_activeintent_explicit_fixture_approve():
    """Positive: allow_fixture_no_intent_conn=True EXPLÍCITO, sem intent_conn => aprova (rotulado fixture)."""
    manager = RiskManager(
        RiskLimits(),
        intent_conn=None,
        scope="demo:fixture",
        allow_fixture_no_intent_conn=True
    )
    approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
    assert approved
    assert "intenção ativa no escopo" not in reasons
    assert manager.allow_fixture_no_intent_conn is True
    assert manager.intent_conn is None


# ============= CANARY: prove negative cases fail WITHOUT protection =============
# Estes testes demonstram que SEM _validate_binding_unchanged, as mutações passariam
# (o veto original de intent ativa NÃO protege contra binding mutation, EXCETO flag)

def test_canary_without_protection_scope_empty_passes_check():
    """CANARY: sem _validate_binding_unchanged, scope='' passa no check (veto intent não protege binding)."""
    tmp, conn, manager = _make_manager_with_active_intent()
    try:
        original_validate = manager._validate_binding_unchanged
        manager._validate_binding_unchanged = lambda: None
        try:
            _mutate_manager_binding(manager, scope="")
            # Sem proteção de binding, check() executa _get_active_intent_count com scope=""
            # Como scope="" não tem intent ativa no DB, retorna 0 => APROVA
            # Isso demonstra que o veto de intent ativa NÃO protege contra binding mutation
            approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
            assert approved  # SEM proteção, passa!
            assert "intenção ativa no escopo" not in reasons
        finally:
            manager._validate_binding_unchanged = original_validate
    finally:
        conn.close()
        tmp.cleanup()


def test_canary_without_protection_other_scope_passes_check():
    """CANARY: sem _validate_binding_unchanged, scope='demo:other' passa no check."""
    tmp, conn, manager = _make_manager_with_active_intent()
    try:
        original_validate = manager._validate_binding_unchanged
        manager._validate_binding_unchanged = lambda: None
        try:
            _mutate_manager_binding(manager, scope="demo:other")
            approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
            assert approved  # SEM proteção, passa!
            assert "intenção ativa no escopo" not in reasons
        finally:
            manager._validate_binding_unchanged = original_validate
    finally:
        conn.close()
        tmp.cleanup()


def test_canary_without_protection_intent_conn_none_passes_check():
    """CANARY: sem _validate_binding_unchanged, intent_conn=None passa no check."""
    tmp, conn, manager = _make_manager_with_active_intent()
    try:
        original_validate = manager._validate_binding_unchanged
        manager._validate_binding_unchanged = lambda: None
        try:
            _mutate_manager_binding(manager, intent_conn=None)
            approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
            assert approved  # SEM proteção, passa!
            assert "intenção ativa no escopo" not in reasons
        finally:
            manager._validate_binding_unchanged = original_validate
    finally:
        conn.close()
        tmp.cleanup()


def test_canary_without_protection_other_connection_passes_check():
    """CANARY: sem _validate_binding_unchanged, outra conexão passa no check."""
    tmp, conn, manager = _make_manager_with_active_intent()
    try:
        tmp2, conn2 = _setup_fixture_db()
        try:
            original_validate = manager._validate_binding_unchanged
            manager._validate_binding_unchanged = lambda: None
            try:
                _mutate_manager_binding(manager, intent_conn=conn2)
                approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
                assert approved  # SEM proteção, passa!
                assert "intenção ativa no escopo" not in reasons
            finally:
                manager._validate_binding_unchanged = original_validate
        finally:
            conn2.close()
            tmp2.cleanup()
    finally:
        conn.close()
        tmp.cleanup()


def test_canary_without_protection_flag_false_true_veto_preserved():
    """CANARY: sem _validate_binding_unchanged, flag False->True NÃO passa (veto preservado).
    Diferente das outras mutações, a flag NÃO afeta _get_active_intent_count quando intent_conn não é None.
    Isso demonstra que a flag sozinha não é vetor de bypass - mas binding protection AINDA a detecta."""
    tmp, conn, manager = _make_manager_with_active_intent()
    try:
        original_validate = manager._validate_binding_unchanged
        manager._validate_binding_unchanged = lambda: None
        try:
            _mutate_manager_binding(manager, allow_fixture_no_intent_conn=True)
            approved, reasons = manager.check(decision(1.0), DayState(bankroll=100))
            assert not approved  # Veto preservado! Flag não muda comportamento com conn.
            assert "intenção ativa no escopo: compra bloqueada" in reasons
        finally:
            manager._validate_binding_unchanged = original_validate
    finally:
        conn.close()
        tmp.cleanup()
